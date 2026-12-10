"""HTTP API for inquiries, plus the static web UI in web/.

Each inquiry runs `python -m helios_orchestrator inquiry --json` in a child process: the same code path as the CLI,
so the API adds no research logic of its own. It only turns the CLI's JSON into a smaller summary for the UI.
Runs are queued and executed one at a time. Their status lives in memory and, once a run has finished, also in a
small JSON file per run (Settings.runs_dir), so a run link still works after a restart. The ledger and world store
keep the permanent record as usual.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import threading
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from helios_climate import PowerClient
from helios_core import new_id
from helios_core.mcp_server import ToolError
from helios_geo import Gazetteer
from helios_l10n import available_locales

__version__ = "0.6.0"
DEFAULT_WEB_DIR = Path(os.environ.get("HELIOS_WEB_DIR") or Path(__file__).resolve().parents[4] / "web")
DebateMode = Literal["off", "material", "all"]
RUN_ID = re.compile(r"run_[0-9A-HJKMNP-TV-Z]{26}")


@dataclass(frozen=True)
class Settings:
    """Where runs read data from and write to. None means the CLI's own default (its env vars, then .helios/)."""

    climate_fixtures: str | None = None
    scholarly_fixtures: str | None = None
    stats_fixtures: str | None = None
    db: str | None = None
    payloads: str | None = None
    web_dir: Path | None = DEFAULT_WEB_DIR
    runs_dir: Path | None = None  # where finished runs are saved as <run_id>.json; None keeps them in memory only
    timeout_s: float = 300.0
    max_pending: int = 20
    max_kept: int = 200


class InquiryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=5, max_length=1000)
    debate: bool | DebateMode = False
    locale: str | None = None

    @field_validator("locale")
    @classmethod
    def _known_locale(cls, value: str | None) -> str | None:
        if value in (None, "", "en"):
            return None
        if value not in available_locales():
            raise ValueError(f"unknown locale {value!r}; available: {', '.join(available_locales())}")
        return value

    def debate_mode(self) -> DebateMode:
        if isinstance(self.debate, bool):
            return "material" if self.debate else "off"
        return self.debate


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Job:
    run_id: str
    question: str
    debate: DebateMode
    locale: str | None
    submitted_at: str = field(default_factory=_now)
    status: Literal["queued", "running", "completed", "failed"] = "queued"
    started_at: str | None = None
    finished_at: str | None = None
    exit_code: int | None = None
    result: dict[str, Any] | None = None
    error: str | None = None

    def view(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id, "status": self.status, "question": self.question,
            "options": {"debate": self.debate, "locale": self.locale},
            "submitted_at": self.submitted_at, "started_at": self.started_at, "finished_at": self.finished_at,
            "exit_code": self.exit_code, "error": self.error, "result": self.result,
        }


def command(settings: Settings, job: Job) -> list[str]:
    """The CLI call for one job. Options are passed explicitly so the form, not HELIOS_DEBATE/HELIOS_LOCALE, decides."""
    cmd = [sys.executable, "-m", "helios_orchestrator", "inquiry", "--json", "--run-id", job.run_id,
           f"--debate={job.debate}", f"--locale={job.locale or 'en'}"]
    for flag, value in (("--climate-fixtures", settings.climate_fixtures),
                        ("--scholarly-fixtures", settings.scholarly_fixtures),
                        ("--stats-fixtures", settings.stats_fixtures),
                        ("--db", settings.db), ("--payloads", settings.payloads)):
        if value:
            cmd += [flag, value]
    return [*cmd, "--", job.question]


def _stores(settings: Settings) -> tuple[str, str, str]:
    """Ledger URL, world-store URL and payload directory the CLI used for this API process.

    These match `helios_orchestrator`'s own defaults: an explicit API setting wins, otherwise the
    same environment variables, otherwise `.helios/`. The world store follows `HELIOS_WORLD_DB_URL`
    when that is set, and otherwise the ledger URL, which is what `--world-db` does.
    """
    db = settings.db or os.environ.get("HELIOS_DATABASE_URL", "sqlite:///.helios/ledger.sqlite")
    payloads = settings.payloads or os.environ.get("HELIOS_PAYLOAD_DIR", ".helios/payloads")
    world_db = os.environ.get("HELIOS_WORLD_DB_URL") or db
    return db, world_db, payloads


def audit_commands(data: dict[str, Any], settings: Settings) -> list[str]:
    """Shell commands that audit this run, the same ones the CLI prints, with the stores it wrote to."""
    run_id = data.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        return []
    db, world_db, payloads = _stores(settings)
    commands = ["python -m helios_prov verify "
                + " ".join((shlex.quote(run_id), "--db", shlex.quote(db), "--payloads", shlex.quote(payloads)))]
    world, branch, head = data.get("world"), data.get("branch"), data.get("head_commit")
    if isinstance(world, str) and world and isinstance(branch, str) and branch:
        commands.append("python -m helios_world --db " + shlex.quote(world_db)
                        + f" verify {shlex.quote(world)} --ref {shlex.quote(branch)}")
    if isinstance(world, str) and world and isinstance(head, str) and head:
        hex12 = head.split(":", 1)[-1][:12]
        commands.append("python -m helios_world --db " + shlex.quote(world_db)
                        + f" show {shlex.quote(world)} --ref {shlex.quote(hex12)}")
    return commands


def summarize(data: dict[str, Any], settings: Settings | None = None) -> dict[str, Any]:
    """The parts of the CLI's InquiryResult JSON that the UI shows."""
    deliverables = data.get("deliverables") or {}
    locale = data.get("locale")
    localized = deliverables.get(f"context_brief@{locale}") if locale else None
    claims = data.get("claims") or []
    questions = data.get("questions") or []
    answered = sum(1 for q in questions if q.get("status") == "answered")
    chain_ok, world_ok = bool(data.get("chain_ok")), bool(data.get("world_ok"))
    return {
        "outcome": data.get("status"),
        "ok": data.get("status") == "completed" and chain_ok and world_ok,
        # ok says the run finished and its records verify; complete also needs every research question answered.
        "complete": data.get("status") == "completed" and bool(questions) and answered == len(questions),
        "questions": {
            "total": len(questions), "answered": answered,
            "items": [{k: q.get(k) for k in ("id", "kind", "question", "status", "notes")} for q in questions],
        },
        "inquiry_id": data.get("inquiry_id"),
        "brief": deliverables.get("context_brief"),
        "localized_brief": {"locale": locale, "text": localized,
                            "status": (data.get("localization") or {}).get("status")} if localized else None,
        "places": [{k: p.get(k) for k in ("name", "local_name", "country", "admin_area_id")}
                   for p in data.get("places") or []],
        "unresolved": data.get("unresolved") or [],
        "claims": {
            "total": len(claims),
            "verification": data.get("verification") or {},
            "items": [{k: c.get(k) for k in ("id", "rq_id", "statement", "status", "verification", "debate")}
                      for c in claims],
        },
        "debate": {"mode": data.get("debate_mode"), "verdicts": data.get("debate") or {}},
        "provenance": {
            "verified": chain_ok and world_ok, "chain_ok": chain_ok, "world_ok": world_ok,
            "events": data.get("events"), "head_hash": data.get("head_hash"),
            "world": data.get("world"), "branch": data.get("branch"), "head_commit": data.get("head_commit"),
        },
        "cost": {k: data.get(k) for k in ("tool_calls", "model_calls", "total_usd", "budget_usd")},
        "planner": data.get("planner"),
        "gaps": data.get("gaps") or [],
        "errors": data.get("errors") or [],
        # Commands a person can paste to check this run. Empty when the CLI returned no run id.
        "audit": audit_commands(data, settings or Settings()),
    }


FIELD_HINTS = {
    "string_too_short": "The question is too short: write at least {min_length} characters.",
    "string_too_long": "The question is too long: write at most {max_length} characters.",
    "missing": "A question is required.",
}


def plain_errors(errors: list[dict[str, Any]]) -> str:
    """One readable sentence per invalid field, instead of Pydantic's raw messages."""
    messages: dict[str, str] = {}
    for err in errors:
        loc = list(err.get("loc") or ["body"])
        field_name = str(loc[1] if loc[0] == "body" and len(loc) > 1 else loc[-1])  # ("body", "debate", "bool") -> debate
        kind, ctx = err.get("type", ""), err.get("ctx") or {}
        if field_name in messages:
            continue
        if kind == "json_invalid":
            text = "The request body is not valid JSON."
        elif field_name == "body":
            text = 'The request body must be a JSON object such as {"question": "..."}.'
        elif kind == "extra_forbidden":
            text = f"Unknown field {field_name!r}: send only question, debate and locale."
        elif field_name == "debate":
            text = 'debate must be true, false, "off", "material" or "all".'
        elif field_name == "locale":
            text = str(err.get("msg", "")).removeprefix("Value error, ")
            text = text[:1].upper() + text[1:] + ("" if text.endswith(".") else ".")
        elif field_name == "question" and kind in FIELD_HINTS:
            text = FIELD_HINTS[kind].format(**ctx)
        elif field_name == "question" and kind == "string_type":
            text = "The question must be text."
        else:
            text = f"{field_name}: {err.get('msg', 'invalid value')}."
        messages[field_name] = text
    return " ".join(messages.values()) or "The request is not valid."


def known_places(settings: Settings) -> tuple[list[str], list[str] | None]:
    """Names in the gazetteer, and in offline mode the ones the climate fixtures hold a recorded response for."""
    try:
        areas = Gazetteer.load().areas
    except Exception:  # noqa: BLE001 - /health must answer even if the gazetteer cannot be read
        return [], None
    names = [a["name"] for a in areas]
    if not settings.climate_fixtures:
        return names, None
    power, recorded = PowerClient(fixtures_dir=settings.climate_fixtures), []
    for area in areas:
        try:
            power.climatology(area["point"]["lat"], area["point"]["lon"])  # reads a fixture file; never the network
        except (ToolError, KeyError, ValueError):
            continue
        recorded.append(area["name"])
    return names, recorded


class Runner:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="helios-inquiry")

    def submit(self, request: InquiryRequest) -> Job:
        job = Job(run_id=new_id("run"), question=request.question, debate=request.debate_mode(),
                  locale=request.locale)
        with self.lock:
            pending = sum(1 for j in self.jobs.values() if j.status in ("queued", "running"))
            if pending >= self.settings.max_pending:
                raise HTTPException(status_code=429, detail=f"{pending} inquiries are waiting; try again later")
            self.jobs[job.run_id] = job
            done = [k for k, j in self.jobs.items() if j.status in ("completed", "failed")]
            for key in done[: max(0, len(self.jobs) - self.settings.max_kept)]:
                del self.jobs[key]
        self.pool.submit(self._run, job)
        return job

    def get(self, run_id: str) -> dict[str, Any] | None:
        """The run's current view: from memory, else from its saved file (a run finished before a restart)."""
        with self.lock:
            job = self.jobs.get(run_id)
        if job is not None:
            return job.view()
        path = self._path(run_id)
        if path is None or not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _path(self, run_id: str) -> Path | None:
        if self.settings.runs_dir is None or not RUN_ID.fullmatch(run_id):
            return None
        return Path(self.settings.runs_dir) / f"{run_id}.json"

    def _save(self, job: Job) -> None:
        path = self._path(job.run_id)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.tmp")
            tmp.write_text(json.dumps(job.view(), ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass  # the run stays readable from memory until the next restart

    def _run(self, job: Job) -> None:
        job.status, job.started_at = "running", _now()
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        try:
            proc = subprocess.run(command(self.settings, job), capture_output=True, text=True, encoding="utf-8",
                                  env=env, timeout=self.settings.timeout_s)
        except subprocess.TimeoutExpired:
            job.error = f"the inquiry did not finish within {self.settings.timeout_s:.0f} s"
        except OSError as exc:
            job.error = f"could not start the orchestrator: {exc}"
        else:
            job.exit_code = proc.returncode
            try:
                job.result = summarize(json.loads(proc.stdout), self.settings)
            except (ValueError, AttributeError):
                tail = (proc.stderr or proc.stdout).strip().splitlines()[-5:]
                job.error = "\n".join(tail) or f"the orchestrator exited with code {proc.returncode} and no output"
        job.status, job.finished_at = ("completed" if job.result is not None else "failed"), _now()
        self._save(job)

    def close(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    runner = Runner(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        runner.close()

    app = FastAPI(title="Helios Collective API", version=__version__, lifespan=lifespan)
    app.state.runner = runner
    places, climate_places = known_places(settings)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": plain_errors(list(exc.errors()))})

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "helios-api", "version": __version__,
                "offline_fixtures": {"climate": bool(settings.climate_fixtures),
                                     "scholarly": bool(settings.scholarly_fixtures),
                                     "stats": bool(settings.stats_fixtures)},
                "locales": [code for code in available_locales() if code != "en"],
                # Places the gazetteer can resolve, and (offline only) those with recorded climate data.
                "places": places, "offline_climate_places": climate_places}

    @app.post("/inquiry", status_code=202)
    def post_inquiry(request: InquiryRequest) -> dict[str, Any]:
        return runner.submit(request).view()

    @app.get("/inquiry/{run_id}")
    def get_inquiry(run_id: str) -> dict[str, Any]:
        view = runner.get(run_id)
        if view is None:
            raise HTTPException(status_code=404, detail=f"No inquiry {run_id} was found on this server.")
        return view

    if settings.web_dir is not None and settings.web_dir.is_dir():
        app.mount("/", StaticFiles(directory=settings.web_dir, html=True), name="web")
    return app
