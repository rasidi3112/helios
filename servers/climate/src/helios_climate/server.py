from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

from helios_core.mcp import HELIOS_SEMANTICS
from helios_core.mcp_server import McpServer, Tool, ToolError
from helios_climate.power import ATTRIBUTION, PowerClient

SERVER_NAME = "io.github.helios-collective/climate"
SERVER_VERSION = "0.1.0"
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
MEAN_DAYS = [31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
SOURCE = "NASA POWER climatology (MERRA-2)"
NOTE = "Values for the given point, not an areal average."
METHOD = ("Monthly mean precipitation (mm/day) times the mean number of days in each month gives a monthly "
          "total; a month is wet when its total exceeds the threshold; the wet season is the longest run of "
          "consecutive wet months, wrapping across the year end.")

POINT_INPUT = {
    "type": "object", "additionalProperties": False, "required": ["lat", "lon"],
    "properties": {"lat": {"type": "number", "minimum": -90, "maximum": 90},
                   "lon": {"type": "number", "minimum": -180, "maximum": 180}},
}
POINT_OUTPUT = {"type": "object", "required": ["lat", "lon"],
                "properties": {"lat": {"type": "number"}, "lon": {"type": "number"},
                               "elevation_m": {"type": ["number", "null"]}}}
MONTH = {"enum": MONTHS}
COMMON_OUTPUT = {
    "point": POINT_OUTPUT, "source": {"type": "string"}, "period": {"type": "string"},
    "api_version": {"type": ["string", "null"]}, "origin": {"enum": ["fixture", "cache", "live"]},
    "attribution": {"type": "string"}, "note": {"type": "string"},
}
READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True}
COVERAGE = {"spatial": "global", "temporal": "climatology over the period NASA POWER reports (2001-2025 at the time of writing)",
            "resolution": "0.5 x 0.625 degrees (MERRA-2)"}


def parse_climatology(data: dict[str, Any], origin: str) -> dict[str, Any]:
    try:
        params = data["properties"]["parameter"]
        precip, temp = params["PRECTOTCORR"], params["T2M"]
        lon, lat, *rest = data["geometry"]["coordinates"]
        header = data.get("header") or {}
    except (KeyError, TypeError, ValueError) as exc:
        raise ToolError(f"unexpected NASA POWER response: {exc}") from exc
    fill = header.get("fill_value", -999.0)
    for key in [*MONTHS, "ANN"]:
        if precip.get(key) is None or temp.get(key) is None or fill in (precip[key], temp[key]):
            raise ToolError("NASA POWER has no complete climatology for this point")
    period_match = re.search(r"\(([^)]+)\)", header.get("range", ""))
    return {
        "point": {"lat": lat, "lon": lon, "elevation_m": rest[0] if rest else None},
        "months": [{"month": m, "precip_mm_day": precip[m], "precip_mm": round(precip[m] * d, 1), "t2m_c": temp[m]}
                   for m, d in zip(MONTHS, MEAN_DAYS)],
        "annual": {"precip_mm_day": precip["ANN"], "precip_mm": round(precip["ANN"] * 365.25, 1), "t2m_c": temp["ANN"]},
        "source": SOURCE,
        "period": period_match.group(1) if period_match else header.get("range", "unknown"),
        "api_version": (header.get("api") or {}).get("version"),
        "origin": origin,
        "attribution": ATTRIBUTION,
        "note": NOTE,
    }


def seasonality(monthly_mm: list[float], threshold: float) -> dict[str, Any]:
    wet = [v > threshold for v in monthly_mm]
    wettest = max(range(12), key=lambda i: monthly_mm[i])
    driest = min(range(12), key=lambda i: monthly_mm[i])
    total = sum(monthly_mm)
    season: dict[str, Any] | None
    if all(wet):
        season = {"start": "JAN", "end": "DEC", "months": 12, "share_of_annual": 1.0}
    elif not any(wet):
        season = None
    else:
        best_len, best_start = 0, 0
        for start in range(12):
            if wet[start] and not wet[start - 1]:
                length = 0
                while length < 12 and wet[(start + length) % 12]:
                    length += 1
                if length > best_len:
                    best_len, best_start = length, start
        share = sum(monthly_mm[(best_start + k) % 12] for k in range(best_len)) / total if total else 0.0
        season = {"start": MONTHS[best_start], "end": MONTHS[(best_start + best_len - 1) % 12],
                  "months": best_len, "share_of_annual": round(share, 3)}
    return {
        "wettest": {"month": MONTHS[wettest], "precip_mm": monthly_mm[wettest]},
        "driest": {"month": MONTHS[driest], "precip_mm": monthly_mm[driest]},
        "wet_months": [MONTHS[i] for i in range(12) if wet[i]],
        "wet_season": season,
    }


def build_server(client: PowerClient | None = None, *, legacy_only: bool = False) -> McpServer:
    power = client or PowerClient.from_env()

    def monthly_climatology(args: dict[str, Any]) -> dict[str, Any]:
        data, origin = power.climatology(args["lat"], args["lon"])
        return parse_climatology(data, origin)

    def rainfall_seasonality(args: dict[str, Any]) -> dict[str, Any]:
        data, origin = power.climatology(args["lat"], args["lon"])
        clim = parse_climatology(data, origin)
        threshold = args.get("wet_month_threshold_mm", 100)
        return {
            "point": clim["point"], "threshold_mm": threshold,
            **seasonality([m["precip_mm"] for m in clim["months"]], threshold),
            "annual_precip_mm": clim["annual"]["precip_mm"],
            "method": METHOD,
            **{k: clim[k] for k in ("source", "period", "api_version", "origin", "attribution", "note")},
        }

    semantics = {"coverage": COVERAGE, "cost": {"usd_per_call": 0, "latency_p95_ms": 5000},
                 "data_license": "LicenseRef-NASA-POWER-open-data"}
    tools = [
        Tool(
            name="monthly_climatology",
            title="Monthly climate normals at a point",
            description=("Long-term monthly mean precipitation (mm/day and monthly totals in mm) and 2 m air "
                         "temperature (degrees C) at a point, from NASA POWER (MERRA-2)."),
            input_schema=POINT_INPUT,
            output_schema={
                "type": "object", "required": ["point", "months", "annual", "source", "period", "attribution"],
                "properties": {
                    **COMMON_OUTPUT,
                    "months": {"type": "array", "minItems": 12, "maxItems": 12, "items": {
                        "type": "object", "required": ["month", "precip_mm_day", "precip_mm", "t2m_c"],
                        "properties": {"month": MONTH, "precip_mm_day": {"type": "number", "minimum": 0},
                                       "precip_mm": {"type": "number", "minimum": 0},
                                       "t2m_c": {"type": "number", "minimum": -90, "maximum": 60}}}},
                    "annual": {"type": "object", "required": ["precip_mm_day", "precip_mm", "t2m_c"],
                               "properties": {"precip_mm_day": {"type": "number", "minimum": 0},
                                              "precip_mm": {"type": "number", "minimum": 0},
                                              "t2m_c": {"type": "number"}}},
                },
            },
            handler=monthly_climatology,
            annotations={"title": "Monthly climatology", **READ_ONLY},
            meta={HELIOS_SEMANTICS: {
                "inputs": [{"param": "", "type": "geo:Point"}],
                "outputs": [{"param": "/properties/months", "type": "ts:MonthlyClimatology[precipitation_flux;unit=mm/d]"},
                            {"param": "/properties/months", "type": "ts:MonthlyClimatology[air_temperature;unit=Cel]"}],
                **semantics,
            }},
        ),
        Tool(
            name="rainfall_seasonality",
            title="Rainy season at a point",
            description=("Wettest and driest months, wet months (monthly total above a threshold, default 100 mm) "
                         "and the main wet season at a point, from the NASA POWER monthly climatology."),
            input_schema={**POINT_INPUT, "properties": {
                **POINT_INPUT["properties"],
                "wet_month_threshold_mm": {"type": "number", "minimum": 0, "maximum": 1000, "default": 100}}},
            output_schema={
                "type": "object",
                "required": ["point", "threshold_mm", "wettest", "driest", "wet_months", "wet_season",
                             "annual_precip_mm", "source", "period", "method"],
                "properties": {
                    **COMMON_OUTPUT,
                    "threshold_mm": {"type": "number"},
                    "wettest": {"$ref": "#/$defs/month_total"},
                    "driest": {"$ref": "#/$defs/month_total"},
                    "wet_months": {"type": "array", "items": MONTH},
                    "wet_season": {"anyOf": [{"type": "null"}, {
                        "type": "object", "required": ["start", "end", "months", "share_of_annual"],
                        "properties": {"start": MONTH, "end": MONTH, "months": {"type": "integer", "minimum": 1, "maximum": 12},
                                       "share_of_annual": {"type": "number", "minimum": 0, "maximum": 1}}}]},
                    "annual_precip_mm": {"type": "number", "minimum": 0},
                    "method": {"type": "string"},
                },
                "$defs": {"month_total": {"type": "object", "required": ["month", "precip_mm"],
                                          "properties": {"month": MONTH, "precip_mm": {"type": "number", "minimum": 0}}}},
            },
            handler=rainfall_seasonality,
            annotations={"title": "Rainfall seasonality", **READ_ONLY},
            meta={HELIOS_SEMANTICS: {
                "inputs": [{"param": "", "type": "geo:Point"}],
                "outputs": [{"param": "", "type": "stat:RainfallSeasonality"}],
                **semantics,
            }},
        ),
    ]
    return McpServer(SERVER_NAME, SERVER_VERSION, tools, title="Helios climate", legacy_only=legacy_only)


def stdio_command(*, fixtures_dir: str | Path | None = None) -> tuple[list[str], dict[str, str]]:
    import helios_core

    src_dirs = [str(Path(helios_core.__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[1])]
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([*src_dirs, *filter(None, [env.get("PYTHONPATH")])])
    if fixtures_dir is not None:
        env["HELIOS_CLIMATE_FIXTURES"] = str(fixtures_dir)
    return [sys.executable, "-m", "helios_climate", "--transport", "stdio"], env
