from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from helios_core.mcp import HELIOS_SEMANTICS
from helios_core.mcp_server import McpServer, Tool, ToolError, ToolInputError
from helios_stats.worldbank import ATTRIBUTION, CEREAL_YIELD, INDICATOR, WorldBankClient

SERVER_NAME = "io.github.helios-collective/stats"
SERVER_VERSION = "0.1.0"
SOURCE = "World Bank World Development Indicators"
NOTE = "This is the total population of the country, not of a province or other administrative area."
YIELD_NOTE = ("This is the cereal yield of the whole country, in kilograms per hectare. "
              "It is not the yield of one crop, and not the yield of a province or other administrative area.")
# The only series this server will call. search_indicators lists them; get_indicator refuses anything else,
# so a plan cannot turn the server into an open proxy for the World Bank API.
CATALOG = (
    {
        "id": INDICATOR,
        "name": "Population, total",
        "unit": "people",
        "source": SOURCE,
        "description": "Total population of a country. Not the population of a province or other administrative area.",
        "note": NOTE,
    },
    {
        "id": CEREAL_YIELD,
        "name": "Cereal yield",
        "unit": "kg per hectare",
        "source": SOURCE,
        "description": "Cereal yield of a country, in kilograms per hectare. Not the yield of one crop in a province.",
        "note": YIELD_NOTE,
    },
)
READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True}
LOCAL = {**READ_ONLY, "openWorldHint": False}
COVERAGE = {"spatial": "countries with a World Bank series (this server asks by ISO 3166-1 alpha-3)",
            "temporal": "the most recent non-empty year the API returns",
            "resolution": "one value per country"}


def parse_indicator(data: Any, origin: str) -> dict[str, Any]:
    try:
        meta, rows = data
        row = rows[0]
        indicator, country = row["indicator"], row["country"]
        value, year, iso3 = row["value"], int(row["date"]), row["countryiso3code"]
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise ToolError(f"unexpected World Bank response: {exc}") from exc
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ToolError(f"World Bank has no numeric value for {indicator.get('id')} in {iso3} ({year})")
    return {
        "indicator": {"id": indicator["id"], "name": indicator["value"]},
        "country": {"id": iso3, "name": country["value"]},
        "year": year,
        "value": value,
        "unit": "people",
        "source": SOURCE,
        "updated": (meta or {}).get("lastupdated") if isinstance(meta, dict) else None,
        "origin": origin,
        "license": "CC-BY-4.0",
        "attribution": ATTRIBUTION,
        "note": NOTE,
    }


def build_server(client: WorldBankClient | None = None) -> McpServer:
    bank = client or WorldBankClient.from_env()
    known = {row["id"]: row for row in CATALOG}

    def search_indicators(args: dict[str, Any]) -> dict[str, Any]:
        query = (args.get("query") or "").casefold()
        rows = [row for row in CATALOG if not query or query in row["id"].casefold() or query in row["name"].casefold()
                or query in row["description"].casefold()]
        return {"query": args.get("query") or "", "indicators": [dict(row) for row in rows], "count": len(rows),
                "note": "This server serves only the indicators listed here."}

    def get_indicator(args: dict[str, Any]) -> dict[str, Any]:
        indicator = args["indicator"].upper()
        if indicator not in known:
            raise ToolInputError(f"this server does not serve {args['indicator']}; search_indicators lists what it does")
        data, origin = bank.indicator(args["country"], indicator)
        parsed = parse_indicator(data, origin)
        if parsed["indicator"]["id"] != indicator:
            raise ToolError(f"World Bank returned {parsed['indicator']['id']}, not {indicator}")
        parsed["unit"] = known[indicator]["unit"]
        parsed["note"] = known[indicator]["note"]
        return parsed

    semantics = {"coverage": COVERAGE, "cost": {"usd_per_call": 0, "latency_p95_ms": 5000}, "data_license": "CC-BY-4.0"}
    tools = [
        Tool(
            name="search_indicators",
            title="List the indicators this server serves",
            description=("Indicators this statistics server can retrieve. It does not search the whole World Bank "
                         "catalog: only the series listed here can be passed to get_indicator."),
            input_schema={
                "type": "object", "additionalProperties": False,
                "properties": {"query": {"type": "string", "maxLength": 200}},
            },
            output_schema={
                "type": "object", "required": ["query", "indicators", "count"],
                "properties": {
                    "query": {"type": "string"},
                    "count": {"type": "integer", "minimum": 0},
                    "note": {"type": "string"},
                    "indicators": {"type": "array", "items": {
                        "type": "object", "required": ["id", "name", "source", "description"],
                        "properties": {"id": {"type": "string"}, "name": {"type": "string"},
                                       "source": {"type": "string"}, "description": {"type": "string"}}}},
                },
            },
            handler=search_indicators,
            annotations={"title": "Search indicators", **LOCAL},
            meta={HELIOS_SEMANTICS: {
                "inputs": [{"param": "/properties/query", "type": "xsd:string"}],
                "outputs": [{"param": "/properties/indicators", "type": "stat:Indicator"}],
                **semantics,
            }},
        ),
        Tool(
            name="get_indicator",
            title="Latest country value of one indicator",
            description=("The most recent non-empty value of one indicator for a country, from the World Bank "
                         "World Development Indicators API. The indicators served are SP.POP.TOTL (total "
                         "population of the country) and AG.YLD.CREL.KG (cereal yield of the country, in "
                         "kilograms per hectare). Neither is a figure for a province."),
            input_schema={
                "type": "object", "additionalProperties": False, "required": ["country", "indicator"],
                "properties": {
                    "country": {"type": "string", "pattern": "^[A-Za-z]{3}$",
                                "description": "ISO 3166-1 alpha-3 country code"},
                    "indicator": {"type": "string", "pattern": "^[A-Za-z0-9._]+$",
                                  "description": "World Bank indicator id: SP.POP.TOTL or AG.YLD.CREL.KG"},
                },
            },
            output_schema={
                "type": "object",
                "required": ["indicator", "country", "year", "value", "unit", "source", "origin", "license",
                             "attribution", "note"],
                "properties": {
                    "indicator": {"type": "object", "required": ["id", "name"],
                                  "properties": {"id": {"type": "string"}, "name": {"type": "string"}}},
                    "country": {"type": "object", "required": ["id", "name"],
                                "properties": {"id": {"type": "string"}, "name": {"type": "string"}}},
                    "year": {"type": "integer", "minimum": 1960, "maximum": 2100},
                    "value": {"type": "number"},
                    "unit": {"enum": ["people", "kg per hectare"]},
                    "source": {"type": "string"},
                    "updated": {"type": ["string", "null"]},
                    "origin": {"enum": ["fixture", "cache", "live"]},
                    "license": {"const": "CC-BY-4.0"},
                    "attribution": {"type": "string"},
                    "note": {"type": "string"},
                },
            },
            handler=get_indicator,
            annotations={"title": "Get indicator", **READ_ONLY},
            meta={HELIOS_SEMANTICS: {
                "inputs": [{"param": "/properties/country", "type": "geo:Country"},
                           {"param": "/properties/indicator", "type": "stat:Indicator"}],
                "outputs": [{"param": "", "type": "stat:Indicator"}],
                **semantics,
            }},
        ),
    ]
    return McpServer(SERVER_NAME, SERVER_VERSION, tools, title="Helios statistics")


def stdio_command(*, fixtures_dir: str | Path | None = None) -> tuple[list[str], dict[str, str]]:
    import helios_core

    src_dirs = [str(Path(helios_core.__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[1])]
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([*src_dirs, *filter(None, [env.get("PYTHONPATH")])])
    if fixtures_dir is not None:
        env["HELIOS_STATS_FIXTURES"] = str(fixtures_dir)
    return [sys.executable, "-m", "helios_stats", "--transport", "stdio"], env
