from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from helios_core import new_id
from helios_gateway import ToolResult
from helios_orchestrator.inquiry import ResolvedPlace
from helios_orchestrator.planner import COUNTRY_NAMES
from helios_world import Claim, EvidenceItem, Scope, SourceRef

MONTH_NAMES = {"JAN": "January", "FEB": "February", "MAR": "March", "APR": "April", "MAY": "May", "JUN": "June",
               "JUL": "July", "AUG": "August", "SEP": "September", "OCT": "October", "NOV": "November", "DEC": "December"}
NASA = "NASA LaRC POWER Project"
SOURCE = "NASA POWER/MERRA-2"
OPENALEX = "OpenAlex"
WORLD_BANK = "World Bank"
MAX_WORK_CLAIMS = 3
QUOTE_MARKS = re.compile(r"[\"“”]")


@dataclass
class Finding:
    evidence: list[EvidenceItem] = field(default_factory=list)
    claims: list[Claim] = field(default_factory=list)


def _source(result: ToolResult, title: str, publisher: str) -> SourceRef:
    return SourceRef(kind="tool_result", uri=f"payload:{result.result_ref}", title=title, publisher=publisher,
                     tool_ref=result.tool_ref, prov_event_id=result.event_id)


def _point(place: ResolvedPlace) -> dict[str, float]:
    return {"lat": place.point["lat"], "lon": place.point["lon"]}


def location_finding(place: ResolvedPlace, result: ToolResult, *, rq_id: str, author: str) -> Finding:
    s = result.structured
    b = s["bbox"]
    ev = EvidenceItem(
        id=new_id("ev"), source=_source(result, f"Bounding box of {place.name}", s["source"]),
        excerpt=(f"{s['admin_area_id']}: lon {b['min_lon']} to {b['max_lon']}, lat {b['min_lat']} to {b['max_lat']} "
                 f"({s['crs']}). {s.get('note', '')}").strip(),
        design="reference_data", context=Scope(areas=[place.admin_area_id]), license="CC0-1.0", extracted_by=author,
    )
    claim = Claim(
        id=new_id("clm"), kind="descriptive", rq_id=rq_id, created_by=author, evidence=[ev.id],
        subject=[place.admin_area_id], scope=Scope(areas=[place.admin_area_id], notes="approximate fixture boundaries"),
        statement=(f"{place.name} ({place.admin_area_id}, {place.country}) is a first-level administrative area whose "
                   f"approximate bounding box spans longitude {b['min_lon']} to {b['max_lon']} and latitude "
                   f"{b['min_lat']} to {b['max_lat']} (WGS 84)."),
    )
    return Finding([ev], [claim])


def climate_finding(place: ResolvedPlace, result: ToolResult, *, rq_id: str, author: str) -> Finding:
    s = result.structured
    annual, months, period = s["annual"], s["months"], s["period"]
    warmest = max(months, key=lambda m: m["t2m_c"])
    coolest = min(months, key=lambda m: m["t2m_c"])
    scope = Scope(areas=[place.admin_area_id], point=_point(place), period=period, notes=s.get("note"))
    ev = EvidenceItem(
        id=new_id("ev"), source=_source(result, f"NASA POWER monthly climatology at {place.name}", NASA),
        excerpt=(f"Annual mean precipitation {annual['precip_mm_day']} mm/day ({annual['precip_mm']} mm a year) and "
                 f"annual mean 2 m temperature {annual['t2m_c']} °C at ({s['point']['lat']}, {s['point']['lon']}), "
                 f"{period}; source {s['source']}."),
        design="model_output", context=scope, license="LicenseRef-NASA-POWER-open-data", extracted_by=author,
    )
    rain = Claim(
        id=new_id("clm"), kind="descriptive", rq_id=rq_id, created_by=author, evidence=[ev.id], scope=scope,
        subject=[place.admin_area_id, "cf:precipitation_flux"],
        statement=(f"Long-term mean annual precipitation at the representative point of {place.name} is about "
                   f"{annual['precip_mm']:,.0f} mm ({period}, {SOURCE})."),
    )
    temp = Claim(
        id=new_id("clm"), kind="descriptive", rq_id=rq_id, created_by=author, evidence=[ev.id], scope=scope,
        subject=[place.admin_area_id, "cf:air_temperature"],
        statement=(f"Mean 2 m air temperature at the representative point of {place.name} is about "
                   f"{annual['t2m_c']:.1f} °C over the year, from {coolest['t2m_c']:.1f} °C in "
                   f"{MONTH_NAMES[coolest['month']]} to {warmest['t2m_c']:.1f} °C in {MONTH_NAMES[warmest['month']]} "
                   f"({period}, {SOURCE})."),
    )
    return Finding([ev], [rain, temp])


def seasonality_finding(place: ResolvedPlace, result: ToolResult, *, rq_id: str, author: str) -> Finding:
    s = result.structured
    season, wettest, driest = s["wet_season"], s["wettest"], s["driest"]
    scope = Scope(areas=[place.admin_area_id], point=_point(place), period=s["period"], notes=s.get("note"))
    ev = EvidenceItem(
        id=new_id("ev"), source=_source(result, f"Rainfall seasonality at {place.name}", NASA),
        excerpt=(f"Wet months (over {s['threshold_mm']} mm): {', '.join(s['wet_months']) or 'none'}; wettest "
                 f"{wettest['month']} {wettest['precip_mm']} mm; driest {driest['month']} {driest['precip_mm']} mm; "
                 f"{s['period']}. Method: {s['method']}"),
        design="model_output", context=scope, license="LicenseRef-NASA-POWER-open-data", extracted_by=author,
    )
    tail = (f"{MONTH_NAMES[wettest['month']]} is the wettest month (about {wettest['precip_mm']:,.0f} mm) and "
            f"{MONTH_NAMES[driest['month']]} the driest (about {driest['precip_mm']:,.0f} mm)")
    if season is None:
        statement = (f"At the representative point of {place.name}, no month averages more than {s['threshold_mm']:g} mm "
                     f"of rain; {tail} ({s['period']}, {SOURCE}).")
    else:
        statement = (f"At the representative point of {place.name}, the rainy season runs from "
                     f"{MONTH_NAMES[season['start']]} to {MONTH_NAMES[season['end']]} ({season['months']} months with "
                     f"more than {s['threshold_mm']:g} mm each) and brings about {season['share_of_annual']:.0%} of the "
                     f"year's rain; {tail} ({s['period']}, {SOURCE}).")
    claim = Claim(id=new_id("clm"), kind="descriptive", rq_id=rq_id, created_by=author, evidence=[ev.id], scope=scope,
                  subject=[place.admin_area_id, "helios:rainy_season"], statement=statement)
    return Finding([ev], [claim])


def population_finding(place: ResolvedPlace, result: ToolResult, *, rq_id: str, author: str) -> Finding:
    s = result.structured
    people = s["value"]
    whole = isinstance(people, int) or (isinstance(people, float) and people.is_integer())
    if isinstance(people, bool) or not whole:
        raise ValueError(f"population value is not a whole number: {people!r}")
    people = int(people)
    year = int(s["year"])
    country = COUNTRY_NAMES.get(place.country) or s["country"]["name"]
    indicator = s["indicator"]["id"]
    scope = Scope(areas=[place.admin_area_id], period=str(year), notes=s.get("note"))
    ev = EvidenceItem(
        id=new_id("ev"), source=_source(result, f"World Bank {indicator} for {country}", WORLD_BANK),
        excerpt=(f"{indicator} {country} ({s['country']['id']}): {people} people in {year}. {s.get('note', '')}").strip(),
        design="official_statistics", context=scope, license=s.get("license") or "CC-BY-4.0", extracted_by=author,
    )
    claim = Claim(
        id=new_id("clm"), kind="descriptive", rq_id=rq_id, created_by=author, evidence=[ev.id], scope=scope,
        subject=[place.admin_area_id, f"wb:{indicator}"],
        statement=(f"The recorded population of {country}, the country of {place.name}, was {people:,} in {year} "
                   f"(World Bank indicator {indicator})."),
    )
    return Finding([ev], [claim])


def _one_decimal_or_whole(value: int | float) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"not a number: {value!r}")
    if isinstance(value, float) and not value.is_integer():
        rounded = round(value, 1)
        if abs(rounded - value) > 1e-6:
            raise ValueError(f"value {value!r} is not a whole number or one decimal place")
        whole, frac = f"{rounded:.1f}".split(".")
        return f"{int(whole):,}.{frac}"
    return f"{int(value):,}"


def cereal_yield_finding(place: ResolvedPlace, result: ToolResult, *, rq_id: str, author: str) -> Finding:
    s = result.structured
    amount = _one_decimal_or_whole(s["value"])
    year = int(s["year"])
    country = COUNTRY_NAMES.get(place.country) or s["country"]["name"]
    indicator = s["indicator"]["id"]
    scope = Scope(areas=[place.admin_area_id], period=str(year), notes=s.get("note"))
    ev = EvidenceItem(
        id=new_id("ev"), source=_source(result, f"World Bank {indicator} for {country}", WORLD_BANK),
        excerpt=(f"{indicator} {country} ({s['country']['id']}): {s['value']} kg per hectare in {year}. "
                 f"{s.get('note', '')}").strip(),
        design="official_statistics", context=scope, license=s.get("license") or "CC-BY-4.0", extracted_by=author,
    )
    claim = Claim(
        id=new_id("clm"), kind="descriptive", rq_id=rq_id, created_by=author, evidence=[ev.id], scope=scope,
        subject=[place.admin_area_id, f"wb:{indicator}"],
        statement=(f"The recorded cereal yield of {country}, the country of {place.name}, was {amount} kg per hectare "
                   f"in {year} (World Bank indicator {indicator}), for the whole country and not for one crop in the "
                   f"administrative area."),
    )
    return Finding([ev], [claim])


def comparison_finding(places: list[ResolvedPlace], normals: dict[str, tuple[str, dict[str, Any]]],
                       seasons: dict[str, tuple[str, dict[str, Any]]], *, rq_id: str, author: str) -> Finding:
    claims: list[Claim] = []
    areas = [p.admin_area_id for p in places]
    with_normals = [p for p in places if p.admin_area_id in normals]
    if len(with_normals) >= 2:
        evidence = [normals[p.admin_area_id][0] for p in with_normals]
        period = normals[with_normals[0].admin_area_id][1]["period"]
        rain = sorted(with_normals, key=lambda p: -normals[p.admin_area_id][1]["annual"]["precip_mm"])
        values = ", ".join(f"{p.name} about {normals[p.admin_area_id][1]['annual']['precip_mm']:,.0f} mm"
                           for p in rain)
        claims.append(Claim(
            id=new_id("clm"), kind="descriptive", rq_id=rq_id, created_by=author, evidence=evidence,
            scope=Scope(areas=areas, period=period), subject=[*areas, "cf:precipitation_flux"],
            statement=(f"{rain[0].name} receives the most rain on average of the places compared ({values} a year at "
                       f"each area's representative point, {period}, {SOURCE})."),
        ))
        warm = sorted(with_normals, key=lambda p: -normals[p.admin_area_id][1]["annual"]["t2m_c"])
        values = ", ".join(f"{p.name} {normals[p.admin_area_id][1]['annual']['t2m_c']:.1f} °C" for p in warm)
        claims.append(Claim(
            id=new_id("clm"), kind="descriptive", rq_id=rq_id, created_by=author, evidence=evidence,
            scope=Scope(areas=areas, period=period), subject=[*areas, "cf:air_temperature"],
            statement=f"Annual mean 2 m air temperatures compared: {values} ({period}, {SOURCE}).",
        ))
    with_seasons = [p for p in places if p.admin_area_id in seasons and seasons[p.admin_area_id][1]["wet_season"]]
    if len(with_seasons) >= 2:
        parts = []
        for p in with_seasons:
            w = seasons[p.admin_area_id][1]["wet_season"]
            parts.append(f"{p.name} {MONTH_NAMES[w['start']]} to {MONTH_NAMES[w['end']]} ({w['months']} months)")
        claims.append(Claim(
            id=new_id("clm"), kind="descriptive", rq_id=rq_id, created_by=author,
            evidence=[seasons[p.admin_area_id][0] for p in with_seasons],
            scope=Scope(areas=areas, period=seasons[with_seasons[0].admin_area_id][1]["period"]),
            subject=[*areas, "helios:rainy_season"],
            statement=("Rainy seasons compared: " + "; ".join(parts)
                       + f" ({seasons[with_seasons[0].admin_area_id][1]['period']}, {SOURCE})."),
        ))
    return Finding([], claims)


def _work_name(w: dict[str, Any]) -> str:
    title = w.get("title")
    if not title or QUOTE_MARKS.search(title):
        return f"OpenAlex work {w['id']}"
    return f"“{title[:200]}”" + ("…" if len(title) > 200 else "")


def work_statement(w: dict[str, Any]) -> str:
    authors = w.get("authors") or []
    by = f" by {authors[0]}{' and others' if w.get('author_count', len(authors)) > 1 else ''}" if authors else ""
    year = f" ({w['year']})" if w.get("year") else ""
    venue = f", published in {w['venue']}," if w.get("venue") else ""
    n = int(w.get("cited_by_count") or 0)
    doi = f" (doi:{w['doi']})" if w.get("doi") else ""
    return f"{_work_name(w)}{by}{year}{venue} has been cited {n:,} time{'s' if n != 1 else ''} according to OpenAlex{doi}."


def literature_finding(place: ResolvedPlace, result: ToolResult, *, rq_id: str, author: str,
                       max_works: int = MAX_WORK_CLAIMS, exclude: frozenset[str] = frozenset(),
                       widened_from: str | None = None) -> Finding:
    s = result.structured
    works = [w for w in s["works"] if w["id"] not in exclude][:max(0, max_works)]
    notes = "OpenAlex matches the search text, not the study area: a matching work may not be about this place"
    if widened_from:
        notes += f"; widened from “{widened_from}”, which matched too few works"
    scope = Scope(areas=[place.admin_area_id], notes=notes)
    listed = "; ".join(f"{w['id']} {w.get('title') or '(untitled)'} ({w.get('year') or 'n.d.'})" for w in works)
    ev = EvidenceItem(
        id=new_id("ev"), source=_source(result, f"OpenAlex search “{s['query']}”", OPENALEX),
        excerpt=f"OpenAlex lists {s['total']:,} works matching “{s['query']}”" + (f"; top results: {listed}" if listed else "") + ".",
        design="reference_data", context=scope, license="CC0-1.0", extracted_by=author,
    )
    total = s["total"]
    claims = [Claim(
        id=new_id("clm"), kind="descriptive", rq_id=rq_id, created_by=author, evidence=[ev.id], scope=scope,
        subject=[place.admin_area_id, "bib:search"],
        statement=f"A search of OpenAlex for “{s['query']}” matched {total:,} work{'s' if total != 1 else ''}.",
    )]
    claims += [Claim(id=new_id("clm"), kind="descriptive", rq_id=rq_id, created_by=author, evidence=[ev.id],
                     scope=scope, subject=[place.admin_area_id, f"openalex:{w['id']}"], statement=work_statement(w))
               for w in works]
    return Finding([ev], claims)
