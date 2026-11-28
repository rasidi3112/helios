from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import httpx

from helios_core.mcp_server import ToolError

API = "https://api.openalex.org"
USER_AGENT = "helios-collective/0.1 (MCP scholarly server)"
LICENSE = "CC0-1.0"
ATTRIBUTION = "Bibliographic metadata from OpenAlex (https://openalex.org), released under CC0 1.0."
WORK_FIELDS = ("id,doi,display_name,publication_year,type,cited_by_count,primary_location,authorships,"
               "open_access,topics,language")
SORTS = {"relevance": None, "cited_by_count": "cited_by_count:desc", "newest": "publication_date:desc"}


class UpstreamError(ToolError):
    def __init__(self, message: str, *, cost_usd: Decimal | None = Decimal(0), sent: bool = False) -> None:
        super().__init__(message)
        self.cost_usd = cost_usd
        self.sent = sent


@dataclass(frozen=True)
class Fetched:
    data: dict[str, Any]
    origin: str
    cost_usd: Decimal | None
    request: str


def fixture_name(path: str, params: dict[str, str]) -> str:
    digest = hashlib.sha256(json.dumps({"path": path, "params": params}, sort_keys=True).encode()).hexdigest()[:12]
    label = params.get("search") or path.removeprefix("/works").strip("/")
    slug = re.sub(r"[^a-z0-9]+", "-", label.casefold())[:48].strip("-") or "request"
    return f"{'search' if 'search' in params else 'work'}_{slug}_{digest}.json"


def _cost(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        cost = Decimal(str(value))
    except InvalidOperation:
        return None
    return cost if cost >= 0 else None


def _without_notices(data: dict[str, Any]) -> dict[str, Any]:
    meta = data.get("meta")
    if isinstance(meta, dict) and "notice" in meta:
        return {**data, "meta": {k: v for k, v in meta.items() if k != "notice"}}
    return data


def _read(path: Path) -> dict[str, Any]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return doc["response"] if isinstance(doc, dict) and "request" in doc and "response" in doc else doc


class OpenAlexClient:
    def __init__(self, *, fixtures_dir: str | Path | None = None, cache_dir: str | Path | None = None,
                 api_key: str | None = None, client: httpx.Client | None = None, timeout_s: float = 30.0) -> None:
        self.fixtures_dir = Path(fixtures_dir) if fixtures_dir else None
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self._api_key = api_key or None
        self._client = client or httpx.Client(timeout=timeout_s, headers={"User-Agent": USER_AGENT})

    @classmethod
    def from_env(cls) -> OpenAlexClient:
        env = os.environ
        return cls(fixtures_dir=env.get("HELIOS_SCHOLARLY_FIXTURES") or None,
                   cache_dir=env.get("HELIOS_SCHOLARLY_CACHE", ".helios/cache/openalex"),
                   api_key=env.get("OPENALEX_API_KEY") or None)

    @property
    def mode(self) -> str:
        if self.fixtures_dir is not None:
            return "fixtures (offline)"
        return ("live" + (" with API key" if self._api_key else ", shared allowance (no API key)")
                + (" + cache" if self.cache_dir is not None else ""))

    def search_works(self, query: str, *, limit: int = 5, from_year: int | None = None, to_year: int | None = None,
                     sort: str = "relevance") -> Fetched:
        params = {"search": query, "per-page": str(limit), "select": WORK_FIELDS}
        dates = ([f"from_publication_date:{from_year}-01-01"] if from_year else []) + \
                ([f"to_publication_date:{to_year}-12-31"] if to_year else [])
        if dates:
            params["filter"] = ",".join(dates)
        if SORTS[sort]:
            params["sort"] = SORTS[sort]  # type: ignore[assignment]
        return self._get("/works", params)

    def get_work(self, ref: str) -> Fetched:
        return self._get(f"/works/{ref}", {"select": WORK_FIELDS + ",abstract_inverted_index"})

    def _get(self, path: str, params: dict[str, str]) -> Fetched:
        name = fixture_name(path, params)
        public = str(httpx.URL(API + path, params=params))
        if self.fixtures_dir is not None:
            file = self.fixtures_dir / name
            if not file.exists():
                raise UpstreamError(f"offline mode: no recorded OpenAlex response for {public}")
            return Fetched(_read(file), "fixture", Decimal(0), public)
        if self.cache_dir is not None and (cached := self.cache_dir / name).exists():
            return Fetched(_read(cached), "cache", Decimal(0), public)

        sent = {**params, "api_key": self._api_key} if self._api_key else params
        try:
            resp = self._client.get(API + path, params=sent, headers={"User-Agent": USER_AGENT})
        except httpx.HTTPError as exc:
            raise UpstreamError(f"OpenAlex request failed: {self._redact(str(exc)) or type(exc).__name__}",
                                cost_usd=None, sent=True) from None
        cost = _cost(resp.headers.get("x-ratelimit-cost-usd"))
        if resp.status_code >= 400:
            raise UpstreamError(self._status_message(resp.status_code, public, resp.headers.get("retry-after")),
                                cost_usd=cost, sent=True)
        try:
            data = resp.json()
        except ValueError:
            raise UpstreamError("OpenAlex returned a response that is not JSON", cost_usd=cost, sent=True) from None
        if not isinstance(data, dict):
            raise UpstreamError("OpenAlex returned an unexpected response", cost_usd=cost, sent=True)
        if cost is None:
            cost = _cost((data.get("meta") or {}).get("cost_usd"))
        data = _without_notices(data)
        if self.cache_dir is not None:
            self._store(name, {"request": {"path": path, "params": params},
                               "recorded_at": datetime.now(UTC).strftime("%Y-%m-%d"),
                               "cost_usd": str(cost) if cost is not None else None, "response": data})
        return Fetched(data, "live", cost, public)

    def _status_message(self, status: int, public: str, retry_after: str | None = None) -> str:
        if status == 404:
            return f"OpenAlex has no record at {public}"
        if status == 429:
            wait = f"; retry after {retry_after} s" if retry_after and retry_after.isdigit() else ""
            return (f"OpenAlex refused the request (HTTP 429): rate limited or the daily allowance is used up{wait}. "
                    "A free API key of your own (OPENALEX_API_KEY) has a separate allowance.")
        if status in (401, 403) and self._api_key:
            return f"OpenAlex rejected the API key (HTTP {status})"
        return f"OpenAlex request failed with HTTP {status} for {public}"

    def _store(self, name: str, record: dict[str, Any]) -> None:
        assert self.cache_dir is not None
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_dir / f".{name}.tmp"
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, self.cache_dir / name)

    def _redact(self, text: str) -> str:
        return text.replace(self._api_key, "[redacted]") if self._api_key else text
