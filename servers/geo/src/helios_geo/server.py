from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from helios_core.mcp import HELIOS_SEMANTICS
from helios_core.mcp_server import McpServer, Tool, ToolInputError
from helios_geo.gazetteer import Gazetteer

SERVER_NAME = "io.github.helios-collective/geo"
SERVER_VERSION = "0.0.1"

ADMIN_ID = {"type": "string", "pattern": "^iso3166-2:[A-Z]{2}-[A-Z0-9]{1,3}$",
            "description": "First-level admin area, e.g. iso3166-2:TH-40"}
POINT = {"type": "object", "required": ["lat", "lon"], "additionalProperties": False,
         "properties": {"lat": {"type": "number", "minimum": -90, "maximum": 90},
                        "lon": {"type": "number", "minimum": -180, "maximum": 180}}}
READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}


def build_server(*, legacy_only: bool = False) -> McpServer:
    gaz = Gazetteer.load()
    coverage = {"spatial": f"{len(gaz.areas)} first-level admin areas in THA, LAO, KHM, VNM, IDN, KEN, PER (fixture)",
                "languages": ["en", "th", "lo", "km", "vi", "id", "qu"]}

    def resolve_place(args: dict[str, Any]) -> dict[str, Any]:
        matches = gaz.search(args["name"], args.get("country"), args.get("limit", 5))
        return {
            "query": args["name"],
            "candidates": [{
                "admin_area_id": m.area["id"], "name": m.area["name"], "local_name": m.area.get("local_name"),
                "country": m.area["country"], "admin_level": m.area["admin_level"], "point": m.area["point"],
                "match": m.kind, "score": m.score,
            } for m in matches],
            "source": gaz.source,
            "note": gaz.note,
        }

    def find_places(args: dict[str, Any]) -> dict[str, Any]:
        hits = gaz.find_in_text(args["text"], args.get("limit", 3))
        return {
            "matches": [{
                "admin_area_id": a["id"], "name": a["name"], "local_name": a.get("local_name"), "country": a["country"],
                "admin_level": a["admin_level"], "point": a["point"], "matched_text": variant, "match": kind,
            } for a, variant, kind in hits],
            "source": gaz.source,
            "note": gaz.note,
        }

    def admin_to_bbox(args: dict[str, Any]) -> dict[str, Any]:
        area = gaz.get(args["admin_area_id"])
        if area is None:
            raise ToolInputError(f"unknown admin_area_id {args['admin_area_id']!r}; call resolve_place first")
        return {"admin_area_id": area["id"], "name": area["name"], "bbox": area["bbox"], "crs": "EPSG:4326",
                "source": gaz.source, "note": gaz.note}

    tools = [
        Tool(
            name="find_places",
            title="Find admin areas named in text",
            description=("List the first-level administrative areas whose names (English, local script or common "
                         "aliases) appear in a piece of text, in order of appearance. Use it to scope a question."),
            input_schema={
                "type": "object", "additionalProperties": False, "required": ["text"],
                "properties": {"text": {"type": "string", "minLength": 1, "maxLength": 2000},
                               "limit": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3}},
            },
            output_schema={
                "type": "object", "required": ["matches", "source"],
                "properties": {
                    "matches": {"type": "array", "items": {
                        "type": "object",
                        "required": ["admin_area_id", "name", "country", "admin_level", "point", "matched_text", "match"],
                        "properties": {
                            "admin_area_id": ADMIN_ID, "name": {"type": "string"},
                            "local_name": {"type": ["string", "null"]},
                            "country": {"type": "string", "pattern": "^[A-Z]{3}$"},
                            "admin_level": {"type": "integer", "minimum": 0},
                            "point": {"$ref": "#/$defs/point"},
                            "matched_text": {"type": "string"},
                            "match": {"enum": ["exact", "alias"]},
                        },
                    }},
                    "source": {"type": "string"},
                    "note": {"type": "string"},
                },
                "$defs": {"point": POINT},
            },
            handler=find_places,
            annotations={"title": "Find places in text", **READ_ONLY},
            meta={HELIOS_SEMANTICS: {
                "inputs": [{"param": "/properties/text", "type": "text:Text[*]"}],
                "outputs": [{"param": "/properties/matches/items/properties/admin_area_id", "type": "geo:AdminArea[*;1]"},
                            {"param": "/properties/matches/items/properties/point", "type": "geo:Point"}],
                "coverage": coverage,
                "cost": {"usd_per_call": 0, "latency_p95_ms": 50},
                "data_license": gaz.license,
            }},
        ),
        Tool(
            name="resolve_place",
            title="Resolve a place name to admin areas",
            description=("Find first-level administrative areas matching a place name. Accepts English names, "
                         "local-script names and common aliases, optionally followed by ', <country>'. "
                         "Returns ranked candidates with a representative point."),
            input_schema={
                "type": "object", "additionalProperties": False, "required": ["name"],
                "properties": {
                    "name": {"type": "string", "minLength": 1, "maxLength": 200},
                    "country": {"type": "string", "description": "ISO 3166-1 alpha-2/alpha-3 code or English name"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
                },
            },
            output_schema={
                "type": "object", "required": ["query", "candidates", "source"],
                "properties": {
                    "query": {"type": "string"},
                    "candidates": {"type": "array", "items": {
                        "type": "object",
                        "required": ["admin_area_id", "name", "country", "admin_level", "point", "match", "score"],
                        "properties": {
                            "admin_area_id": ADMIN_ID, "name": {"type": "string"},
                            "local_name": {"type": ["string", "null"]},
                            "country": {"type": "string", "pattern": "^[A-Z]{3}$"},
                            "admin_level": {"type": "integer", "minimum": 0},
                            "point": {"$ref": "#/$defs/point"},
                            "match": {"enum": ["exact", "alias", "accent_insensitive", "prefix"]},
                            "score": {"type": "number", "minimum": 0, "maximum": 1},
                        },
                    }},
                    "source": {"type": "string"},
                    "note": {"type": "string"},
                },
                "$defs": {"point": POINT},
            },
            handler=resolve_place,
            annotations={"title": "Resolve place", **READ_ONLY},
            meta={HELIOS_SEMANTICS: {
                "inputs": [{"param": "/properties/name", "type": "geo:PlaceName"},
                           {"param": "/properties/country", "type": "geo:Country", "required": False}],
                "outputs": [{"param": "/properties/candidates/items/properties/admin_area_id", "type": "geo:AdminArea[*;1]"},
                            {"param": "/properties/candidates/items/properties/point", "type": "geo:Point"}],
                "coverage": coverage,
                "cost": {"usd_per_call": 0, "latency_p95_ms": 50},
                "data_license": gaz.license,
            }},
        ),
        Tool(
            name="admin_to_bbox",
            title="Bounding box of an admin area",
            description="Return the WGS 84 bounding box of a first-level admin area returned by resolve_place.",
            input_schema={"type": "object", "additionalProperties": False, "required": ["admin_area_id"],
                          "properties": {"admin_area_id": ADMIN_ID}},
            output_schema={
                "type": "object", "required": ["admin_area_id", "name", "bbox", "crs", "source"],
                "properties": {
                    "admin_area_id": ADMIN_ID, "name": {"type": "string"},
                    "bbox": {"type": "object", "required": ["min_lon", "min_lat", "max_lon", "max_lat"],
                             "properties": {k: {"type": "number", "minimum": -180 if "lon" in k else -90,
                                                "maximum": 180 if "lon" in k else 90}
                                            for k in ("min_lon", "min_lat", "max_lon", "max_lat")}},
                    "crs": {"const": "EPSG:4326"}, "source": {"type": "string"}, "note": {"type": "string"},
                },
            },
            handler=admin_to_bbox,
            annotations={"title": "Admin area bounding box", **READ_ONLY},
            meta={HELIOS_SEMANTICS: {
                "inputs": [{"param": "/properties/admin_area_id", "type": "geo:AdminArea[*;1]"}],
                "outputs": [{"param": "/properties/bbox", "type": "geo:BBox"}],
                "coverage": coverage,
                "cost": {"usd_per_call": 0, "latency_p95_ms": 50},
                "data_license": gaz.license,
            }},
        ),
    ]
    return McpServer(SERVER_NAME, SERVER_VERSION, tools, title="Helios geo", legacy_only=legacy_only)


def stdio_command(*, legacy_only: bool = False) -> tuple[list[str], dict[str, str]]:
    import helios_core

    src_dirs = [str(Path(helios_core.__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[1])]
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([*src_dirs, *filter(None, [env.get("PYTHONPATH")])])
    cmd = [sys.executable, "-m", "helios_geo", "--transport", "stdio"] + (["--legacy-only"] if legacy_only else [])
    return cmd, env
