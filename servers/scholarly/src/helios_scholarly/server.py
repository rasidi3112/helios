from __future__ import annotations

import html
import os
import re
import sys
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

from helios_core.mcp import HELIOS_COST, HELIOS_SEMANTICS
from helios_core.mcp_server import McpServer, Tool, ToolError, ToolInputError, ToolReturn
from helios_scholarly.openalex import ATTRIBUTION, LICENSE, Fetched, OpenAlexClient, UpstreamError

SERVER_NAME = "io.github.helios-collective/scholarly"
SERVER_VERSION = "0.1.0"
SOURCE = "OpenAlex"
MAX_AUTHORS = 10
ABSTRACT_CHARS = 1500
SEARCH_NOTE = ("total is the number of works OpenAlex matches for the search (titles, abstracts and, where "
               "available, full text); works are the first results in the requested order. Matching a search "
               "does not mean a work is about the topic.")
ABSTRACT_NOTE = "Abstracts are the publisher's text: they are not part of OpenAlex's CC0 release."
SEARCH_USD = Decimal("0.001")
TAG = re.compile(r"<[^>]+>")
W_ID = re.compile(r"(?:https?://openalex\.org/)?(W\d+)", re.IGNORECASE)
DOI_ONLY = re.compile(r"10\.\d{4,9}/\S+")

READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True}
COVERAGE = {"scope": "scholarly works indexed by OpenAlex: articles, books, preprints, datasets and more, all years",
            "languages": "all indexed languages; search works best with English terms"}
NULLABLE_STR = {"type": ["string", "null"]}
WORK = {
    "type": "object",
    "required": ["id", "url", "doi", "title", "year", "type", "venue", "authors", "author_count", "cited_by_count",
                 "open_access"],
    "properties": {
        "id": {"type": "string", "pattern": "^W\\d+$"}, "url": {"type": "string"}, "doi": NULLABLE_STR,
        "title": NULLABLE_STR, "year": {"type": ["integer", "null"]}, "type": NULLABLE_STR, "venue": NULLABLE_STR,
        "authors": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_AUTHORS},
        "author_count": {"type": "integer", "minimum": 0}, "cited_by_count": {"type": "integer", "minimum": 0},
        "open_access": {"type": "object", "required": ["is_oa", "url"],
                        "properties": {"is_oa": {"type": "boolean"}, "url": NULLABLE_STR}},
        "language": NULLABLE_STR, "topics": {"type": "array", "items": {"type": "string"}},
        "landing_page_url": NULLABLE_STR, "abstract": NULLABLE_STR, "abstract_truncated": {"type": "boolean"},
    },
}
PROVENANCE = {
    "source": {"const": SOURCE}, "request": {"type": "string"}, "origin": {"enum": ["fixture", "cache", "live"]},
    "license": {"const": LICENSE}, "attribution": {"type": "string"},
}
YEAR = {"type": "integer", "minimum": 1500, "maximum": 2100}


def clean(text: str | None) -> str | None:
    if not text:
        return None
    return " ".join(html.unescape(TAG.sub("", text)).split()) or None


def short_id(url: str | None) -> str | None:
    return url.rstrip("/").rsplit("/", 1)[-1] if url else None


def bare_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", "", doi.strip(), flags=re.IGNORECASE) or None


def abstract_text(index: dict[str, list[int]] | None) -> str | None:
    if not index:
        return None
    words = sorted((pos, word) for word, positions in index.items() for pos in positions)
    return " ".join(word for _, word in words) or None


def normalize_work(w: dict[str, Any], *, abstract: bool = False) -> dict[str, Any]:
    location = w.get("primary_location") or {}
    authors = [name for a in w.get("authorships") or [] if (name := clean((a.get("author") or {}).get("display_name")))]
    oa = w.get("open_access") or {}
    work: dict[str, Any] = {
        "id": short_id(w.get("id")),
        "url": w.get("id"),
        "doi": bare_doi(w.get("doi")),
        "title": clean(w.get("display_name") or w.get("title")),
        "year": w.get("publication_year"),
        "type": w.get("type"),
        "venue": clean((location.get("source") or {}).get("display_name")),
        "authors": authors[:MAX_AUTHORS],
        "author_count": len(authors),
        "cited_by_count": int(w.get("cited_by_count") or 0),
        "open_access": {"is_oa": bool(oa.get("is_oa")), "url": oa.get("oa_url")},
        "language": w.get("language"),
        "topics": [t["display_name"] for t in (w.get("topics") or [])[:3] if t.get("display_name")],
        "landing_page_url": location.get("landing_page_url"),
    }
    if abstract:
        text = abstract_text(w.get("abstract_inverted_index"))
        work["abstract"] = text[:ABSTRACT_CHARS].rstrip() if text else None
        work["abstract_truncated"] = bool(text and len(text) > ABSTRACT_CHARS)
    return work


def work_ref(value: str) -> str:
    v = value.strip()
    if m := W_ID.fullmatch(v):
        return m.group(1).upper()
    doi = bare_doi(v)
    if doi and DOI_ONLY.fullmatch(doi):
        return f"doi:{doi.lower()}"
    raise ToolInputError("work_id must be an OpenAlex work id such as W2166433327 or a DOI such as 10.1016/j.agwat.2005.07.015")


def cost_meta(cost: Decimal | None, basis: str) -> dict[str, Any] | None:
    return None if cost is None else {HELIOS_COST: {"usd": str(cost), "basis": basis}}


def _provenance(fetched: Fetched) -> dict[str, Any]:
    return {"source": SOURCE, "request": fetched.request, "origin": fetched.origin, "license": LICENSE,
            "attribution": ATTRIBUTION}


def build_server(client: OpenAlexClient | None = None, *, legacy_only: bool = False) -> McpServer:
    openalex = client or OpenAlexClient.from_env()

    def priced(run: Callable[[dict[str, Any]], tuple[dict[str, Any], Fetched]]) -> Callable[[dict[str, Any]], Any]:
        def handler(args: dict[str, Any]) -> ToolReturn:
            try:
                out, fetched = run(args)
            except UpstreamError as exc:
                raise ToolError(str(exc), meta=cost_meta(exc.cost_usd, "live" if exc.sent else "not_sent")) from None
            except ToolError as exc:
                raise ToolError(str(exc), meta=cost_meta(Decimal(0), "not_sent")) from None
            return ToolReturn(out, cost_meta(fetched.cost_usd, fetched.origin))
        return handler

    def search_works(args: dict[str, Any]) -> tuple[dict[str, Any], Fetched]:
        frm, to = args.get("from_year"), args.get("to_year")
        if frm and to and frm > to:
            raise ToolInputError("from_year is after to_year")
        limit, sort = args.get("limit", 5), args.get("sort", "relevance")
        fetched = openalex.search_works(args["query"], limit=limit, from_year=frm, to_year=to, sort=sort)
        try:
            total = int(fetched.data["meta"]["count"])
            results = list(fetched.data["results"])
        except (KeyError, TypeError, ValueError) as exc:
            raise UpstreamError(f"unexpected OpenAlex response (missing {exc})", cost_usd=fetched.cost_usd,
                                sent=fetched.origin == "live") from None
        works = [normalize_work(w) for w in results if isinstance(w, dict) and w.get("id")][:limit]
        return {"query": args["query"], "filters": {"from_year": frm, "to_year": to}, "sort": sort, "total": total,
                "works": works, "note": SEARCH_NOTE, **_provenance(fetched)}, fetched

    def get_work(args: dict[str, Any]) -> tuple[dict[str, Any], Fetched]:
        fetched = openalex.get_work(work_ref(args["work_id"]))
        if not fetched.data.get("id"):
            raise UpstreamError("unexpected OpenAlex response (no work id)", cost_usd=fetched.cost_usd,
                                sent=fetched.origin == "live")
        return {"work": normalize_work(fetched.data, abstract=True), "note": ABSTRACT_NOTE, **_provenance(fetched)}, fetched

    common = {"coverage": COVERAGE, "data_license": LICENSE}
    tools = [
        Tool(
            name="search_works",
            title="Search scholarly works",
            description=("Search OpenAlex for scholarly works (articles, books, preprints, reports) matching free "
                         "text; returns the total number of matches and basic metadata for the top results: title, "
                         "year, venue, authors, DOI, citation count and open-access status."),
            input_schema={
                "type": "object", "additionalProperties": False, "required": ["query"],
                "properties": {
                    "query": {"type": "string", "minLength": 2, "maxLength": 300,
                              "description": "free text, matched against titles, abstracts and full text"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 5},
                    "from_year": YEAR, "to_year": YEAR,
                    "sort": {"enum": ["relevance", "cited_by_count", "newest"], "default": "relevance"},
                },
            },
            output_schema={
                "type": "object", "required": ["query", "filters", "sort", "total", "works", *PROVENANCE],
                "properties": {
                    "query": {"type": "string"}, "sort": {"type": "string"}, "note": {"type": "string"},
                    "filters": {"type": "object", "properties": {"from_year": {"type": ["integer", "null"]},
                                                                 "to_year": {"type": ["integer", "null"]}}},
                    "total": {"type": "integer", "minimum": 0},
                    "works": {"type": "array", "maxItems": 25, "items": {"$ref": "#/$defs/work"}},
                    **PROVENANCE,
                },
                "$defs": {"work": WORK},
            },
            handler=priced(search_works),
            annotations={"title": "Search works", **READ_ONLY},
            meta={HELIOS_SEMANTICS: {
                "inputs": [{"param": "/properties/query", "type": "text:Text"}],
                "outputs": [{"param": "/properties/works", "type": "bib:WorkRecord"},
                            {"param": "/properties/total", "type": "stat:Count[bib:Work]"}],
                "cost": {"usd_per_call": float(SEARCH_USD), "latency_p95_ms": 5000, "metered_by": "OpenAlex",
                         "note": "OpenAlex's list-request price; recorded and cached responses cost nothing"},
                **common,
            }},
        ),
        Tool(
            name="get_work",
            title="Get one scholarly work",
            description=("Metadata for one work in OpenAlex, by OpenAlex work id (W…) or DOI: title, year, venue, "
                         "authors, citation count, open-access status, topics and the start of the abstract."),
            input_schema={
                "type": "object", "additionalProperties": False, "required": ["work_id"],
                "properties": {"work_id": {"type": "string", "minLength": 2, "maxLength": 300,
                                           "description": "an OpenAlex work id such as W2166433327, or a DOI"}},
            },
            output_schema={
                "type": "object", "required": ["work", *PROVENANCE],
                "properties": {"work": {"$ref": "#/$defs/work"}, "note": {"type": "string"}, **PROVENANCE},
                "$defs": {"work": WORK},
            },
            handler=priced(get_work),
            annotations={"title": "Get work", **READ_ONLY},
            meta={HELIOS_SEMANTICS: {
                "inputs": [{"param": "/properties/work_id", "type": "bib:WorkId"}],
                "outputs": [{"param": "/properties/work", "type": "bib:WorkRecord"}],
                "cost": {"usd_per_call": 0, "latency_p95_ms": 3000, "metered_by": "OpenAlex",
                         "note": "OpenAlex does not charge for fetching one work by id"},
                **common,
            }},
        ),
    ]
    return McpServer(SERVER_NAME, SERVER_VERSION, tools, title="Helios scholarly", legacy_only=legacy_only)


PASSED_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT", "SSL_CERT_FILE", "SSL_CERT_DIR",
              "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy",
              "OPENALEX_API_KEY", "HELIOS_SCHOLARLY_FIXTURES", "HELIOS_SCHOLARLY_CACHE")


def stdio_command(*, fixtures_dir: str | Path | None = None,
                  cache_dir: str | Path | None = None) -> tuple[list[str], dict[str, str]]:
    import helios_core

    src_dirs = [str(Path(helios_core.__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[1])]
    env = {k: v for k, v in os.environ.items() if k in PASSED_ENV}
    env["PYTHONPATH"] = os.pathsep.join([*src_dirs, *filter(None, [os.environ.get("PYTHONPATH")])])
    if fixtures_dir is not None:
        env["HELIOS_SCHOLARLY_FIXTURES"] = str(fixtures_dir)
    if cache_dir is not None:
        env["HELIOS_SCHOLARLY_CACHE"] = str(cache_dir)
    return [sys.executable, "-m", "helios_scholarly", "--transport", "stdio"], env
