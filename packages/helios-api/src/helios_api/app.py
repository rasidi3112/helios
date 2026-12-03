"""HTTP API for inquiries, plus the static web UI in web/.

Each inquiry runs `python -m helios_orchestrator inquiry --json` in a child process: the same code path as the CLI,
so the API adds no research logic of its own. It only turns the CLI's JSON into a smaller summary for the UI.
Runs are queued and executed one at a time; their status lives in memory, while the ledger and world store keep
the permanent record as usual.
"""

from __future__ import annotations

import json
import os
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

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from helios_core import new_id
from helios_l10n import available_locales

__version__ = "0.1.0"
DEFAULT_WEB_DIR = Path(os.environ.get("HELIOS_WEB_DIR") or Path(__file__).resolve().parents[4] / "web")
DebateMode = Literal["off", "material", "all"]


@dataclass(frozen=True)
class Settings:
    """Where runs read data from and write to. None means the CLI's own default (its env vars, then .helios/)."""

    climate_fixtures: str | None = None
    scholarly_fixtures: str | None = None
    db: str | None = None
    payloads: str | None = None
    web_dir: Path | None = DEFAULT_WEB_DIR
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
                        ("--db", settings.db), ("--payloads", settings.payloads)):
        if value:
            cmd += [flag, value]
    return [*cmd, "--", job.question]


def summarize(data: dict[str, Any]) -> dict[str, Any]:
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
    }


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

    def get(self, run_id: str) -> Job | None:
        with self.lock:
            return self.jobs.get(run_id)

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
                job.result = summarize(json.loads(proc.stdout))
            except (ValueError, AttributeError):
                tail = (proc.stderr or proc.stdout).strip().splitlines()[-5:]
                job.error = "\n".join(tail) or f"the orchestrator exited with code {proc.returncode} and no output"
        job.status, job.finished_at = ("completed" if job.result is not None else "failed"), _now()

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

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "helios-api", "version": __version__,
                "offline_fixtures": {"climate": bool(settings.climate_fixtures),
                                     "scholarly": bool(settings.scholarly_fixtures)},
                "locales": [code for code in available_locales() if code != "en"]}

    @app.post("/inquiry", status_code=202)
    def post_inquiry(request: InquiryRequest) -> dict[str, Any]:
        return runner.submit(request).view()

    @app.get("/inquiry/{run_id}")
    def get_inquiry(run_id: str) -> dict[str, Any]:
        job = runner.get(run_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"no inquiry {run_id!r} on this server (status is kept in "
                                                        "memory until the server restarts)")
        return job.view()

    if settings.web_dir is not None and settings.web_dir.is_dir():
        app.mount("/", StaticFiles(directory=settings.web_dir, html=True), name="web")
    return app
