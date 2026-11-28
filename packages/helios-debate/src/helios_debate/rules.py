from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from helios_climate import seasonality
from helios_debate.config import DEFAULT_CONFIG, DebateConfig
from helios_world import Claim, VerificationRecord, WorldState

VERSION = "rules-v2"
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
MONTH_NAMES = dict(zip(MONTHS, ["January", "February", "March", "April", "May", "June", "July", "August",
                                "September", "October", "November", "December"]))
DEMONYMS = {"Thailand": ("Thai",), "Laos": ("Lao",), "Vietnam": ("Vietnamese", "Viet Nam"),
            "Cambodia": ("Cambodian", "Khmer"), "Myanmar": ("Burmese",), "Indonesia": ("Indonesian",),
            "Philippines": ("Filipino", "Philippine"), "Malaysia": ("Malaysian",), "Kenya": ("Kenyan",),
            "Peru": ("Peruvian",)}


@dataclass(frozen=True)
class Place:
    name: str
    local_name: str | None = None
    country: str | None = None


@dataclass
class Draft:
    kind: Literal["support", "attack"]
    statement: str
    evidence_refs: list[str]
    rule: str | None
    attack_type: str | None = None
    response: Literal["rebuttal", "concession"] | None = None
    derived: tuple[float, ...] = ()


@dataclass
class ClaimView:
    claim: Claim
    state: WorldState
    verification: VerificationRecord | None
    load: Callable[[str], Any]
    places: dict[str, Place] = field(default_factory=dict)
    config: DebateConfig = DEFAULT_CONFIG

    def source(self, evidence_id: str | None) -> Any:
        return self.load(evidence_id) if evidence_id and evidence_id in self.state.evidence else None

    def place_name(self, area: str) -> str:
        return self.places[area].name if area in self.places else area

    def tool(self, evidence_id: str) -> str:
        ref = self.state.evidence[evidence_id].source.tool_ref or ""
        return ref.rsplit("#", 1)[-1] if "#" in ref else ""

    def cited_from(self, tool: str) -> list[str]:
        return [e for e in self.claim.evidence if e in self.state.evidence and self.tool(e) == tool]

    def evidence_for(self, area: str, tool: str) -> str | None:
        for ev in self.state.evidence.values():
            if (ev.source.tool_ref or "").endswith(f"#{tool}") and ev.context.areas == [area]:
                return ev.id
        return None

    @property
    def kind(self) -> str:
        return claim_kind(self.claim)


def claim_kind(claim: Claim) -> str:
    tags, many = set(claim.subject), len(claim.scope.areas) > 1
    if "helios:rainy_season" in tags:
        return "season_comparison" if many else "seasonality"
    if "cf:precipitation_flux" in tags:
        return "rain_comparison" if many else "rain_normal"
    if "cf:air_temperature" in tags:
        return "temperature_comparison" if many else "temperature_normal"
    if "bib:search" in tags:
        return "search_count"
    if any(t.startswith("openalex:") for t in tags):
        return "work_record"
    if tags and claim.scope.areas and tags <= set(claim.scope.areas):
        return "location"
    return "other"


def _season(monthly: list[float], threshold: float) -> dict[str, Any] | None:
    return seasonality(monthly, threshold)["wet_season"]


def _same(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    return (a is None and b is None) or (a is not None and b is not None and
                                         (a["start"], a["end"], a["months"]) == (b["start"], b["end"], b["months"]))


def _span(season: dict[str, Any] | None) -> str:
    return f"{MONTH_NAMES[season['start']]} to {MONTH_NAMES[season['end']]}" if season else "no month at all"


def _monthly(v: ClaimView, area: str) -> tuple[list[float], str] | None:
    ev = v.evidence_for(area, "monthly_climatology")
    s = v.source(ev)
    if not s or len(s.get("months") or []) != 12:
        return None
    return [m["precip_mm"] for m in s["months"]], ev  # type: ignore[return-value]


def _top_two(v: ClaimView, field_name: str) -> tuple[str, float, str, float, list[str]] | None:
    rows = []
    for ev_id in v.claim.evidence:
        s, areas = v.source(ev_id), v.state.evidence[ev_id].context.areas
        if s and areas and isinstance(s.get("annual"), dict):
            rows.append((v.place_name(areas[0]), float(s["annual"][field_name]), ev_id))
    if len(rows) < 2:
        return None
    rows.sort(key=lambda r: -r[1])
    return rows[0][0], rows[0][1], rows[1][0], rows[1][1], [r[2] for r in rows]


def _names(text: str, names: list[str | None]) -> str | None:
    for name in names:
        if name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE):
            return name
    return None


def _work(v: ClaimView) -> tuple[dict[str, Any], str] | None:
    work_id = next((t.split(":", 1)[1] for t in v.claim.subject if t.startswith("openalex:")), None)
    for ev in v.claim.evidence:
        for w in (v.source(ev) or {}).get("works") or []:
            if w.get("id") == work_id:
                return w, ev
    return None


def _thresholds(t: float, band: float) -> tuple[float, float]:
    return round(t * (1 - band), 6), round(t * (1 + band), 6)


def supports(v: ClaimView) -> list[Draft]:
    out = []
    if v.verification is not None and v.verification.verdict == "verified":
        out.append(Draft("support", "Every checkable fact in the statement appears in the evidence it cites "
                         "(checked by helios-verifier/rules-v1).", list(v.claim.evidence), "citations_check_out"))
    specific = SUPPORTS.get(v.kind)
    if specific is not None and (d := specific(v)) is not None:
        out.append(d)
    return out[:v.config.max_supports]


def _long_record(v: ClaimView) -> Draft | None:
    cited = v.cited_from("monthly_climatology")
    ev = cited[0] if cited else v.claim.evidence[0]
    period = (v.source(ev) or {}).get("period")
    if not period:
        return None
    return Draft("support", f"It is the mean of the whole record ({period}), so no single year dominates it.",
                 [ev], "long_record")


def _sharp_season(v: ClaimView) -> Draft | None:
    cited = v.cited_from("rainfall_seasonality")
    if not cited:
        return None
    ev = cited[0]
    season = (v.source(ev) or {}).get("wet_season")
    if not season:
        return None
    return Draft("support", f"The rainy season brings about {season['share_of_annual']:.0%} of the year's rain, so wet "
                 "and dry months are clearly apart.", [ev], "sharp_season")


def _clear_rain_gap(v: ClaimView) -> Draft | None:
    top = _top_two(v, "precip_mm")
    if top is None or top[3] <= 0 or (top[1] - top[3]) / top[3] < v.config.rain_gap:
        return None
    a_name, a, b_name, b, refs = top
    return Draft("support", f"The gap is wide: {a_name} has about {a:,.0f} mm a year and {b_name} about {b:,.0f} mm, "
                 f"{(a - b) / b:.0%} more.", refs, "clear_gap", derived=(100 * (a - b) / b,))


def _clear_temperature_gap(v: ClaimView) -> Draft | None:
    top = _top_two(v, "t2m_c")
    if top is None or top[1] - top[3] < v.config.temperature_gap_c:
        return None
    a_name, a, b_name, b, refs = top
    return Draft("support", f"The gap is clear: {a_name} averages {a:.1f} °C and {b_name} {b:.1f} °C, "
                 f"{a - b:.1f} °C apart.", refs, "clear_gap", derived=(a - b,))


def _robust_comparison(v: ClaimView) -> Draft | None:
    rows = _season_rows(v)
    if rows is None or _comparison_changes(rows, v.config.season_band) is not None:
        return None
    low, high = _thresholds(rows[0][2], v.config.season_band)
    return Draft("support", f"The comparison holds for any wet-month threshold from {low:g} to {high:g} mm.",
                 [r[3] for r in rows] + [r[4] for r in rows], "robust_seasons", derived=(low, high))


def _exact_query(v: ClaimView) -> Draft | None:
    cited = v.cited_from("search_works")
    if not cited:
        return None
    ev = cited[0]
    query = (v.source(ev) or {}).get("query")
    if not query:
        return None
    return Draft("support", f"The number is what OpenAlex itself reports for the query “{query}”.", [ev], "exact_query")


def _title_names_place(v: ClaimView) -> Draft | None:
    found, place = _work(v), v.places.get(v.claim.scope.areas[0]) if v.claim.scope.areas else None
    if found is None or place is None or not found[0].get("title"):
        return None
    named = _names(found[0]["title"], [place.name, place.local_name])
    return Draft("support", f"The record's title names “{named}”.", [found[1]], "title_names_place") if named else None


SUPPORTS: dict[str, Callable[[ClaimView], Draft | None]] = {
    "rain_normal": _long_record, "temperature_normal": _long_record, "seasonality": _sharp_season,
    "rain_comparison": _clear_rain_gap, "temperature_comparison": _clear_temperature_gap,
    "season_comparison": _robust_comparison, "search_count": _exact_query, "work_record": _title_names_place,
}


def attacks(v: ClaimView) -> list[Draft]:
    out = []
    if v.verification is None or v.verification.verdict != "verified":
        out.append(Draft("attack", "The citation verifier did not find the statement's facts in the evidence it cites, "
                         "so that evidence may not say this.", list(v.claim.evidence), "citations_do_not_check_out",
                         attack_type="citation_mismatch"))
    for challenge in CHALLENGES.get(v.kind, []):
        if len(out) >= v.config.max_attacks:
            break
        if (d := challenge(v)) is not None:
            out.append(d)
    return out


@dataclass
class _SeasonCheck:
    t: float
    low: float
    high: float
    base: dict[str, Any]
    at_low: dict[str, Any] | None
    at_high: dict[str, Any] | None
    values: list[float]
    season_ev: str
    climatology_ev: str

    @property
    def changes(self) -> list[tuple[float, dict[str, Any] | None]]:
        return [(th, season) for th, season in ((self.high, self.at_high), (self.low, self.at_low))
                if not _same(season, self.base)]

    def near(self) -> list[str]:
        start, end = MONTHS.index(self.base["start"]), MONTHS.index(self.base["end"])
        near: list[str] = []
        for i in (end, start, (start - 1) % 12, (end + 1) % 12):
            if self.low <= self.values[i] < self.high and MONTHS[i] not in near:
                near.append(MONTHS[i])
        return near


def _season_check(v: ClaimView) -> _SeasonCheck | None:
    cited, areas = v.cited_from("rainfall_seasonality"), v.claim.scope.areas
    s = v.source(cited[0]) if cited else None
    monthly = _monthly(v, areas[0]) if s and s.get("wet_season") and len(areas) == 1 else None
    if monthly is None:
        return None
    t = float(s["threshold_mm"])
    base = _season(monthly[0], t)
    if base is None or not _same(base, s["wet_season"]):
        return None
    low, high = _thresholds(t, v.config.season_band)
    return _SeasonCheck(t, low, high, base, _season(monthly[0], low), _season(monthly[0], high), monthly[0],
                        cited[0], monthly[1])


def _season_edges(v: ClaimView) -> Draft | None:
    c = _season_check(v)
    if c is None or not c.changes:
        return None
    changes = []
    for th, season in c.changes:
        if season is None:
            changes.append(f"with {th:g} mm no month would qualify")
        else:
            changes.append(f"with {th:g} mm" + (" it would run " if not changes else ", ") + _span(season))
    near_text = " and ".join(f"{MONTH_NAMES[m]} has {c.values[MONTHS.index(m)]:.1f} mm" for m in c.near())
    what_changes = "; ".join(changes)
    statement = (f"Where the season starts and ends depends on the {c.t:g} mm cut-off"
                 + (f": {near_text}. " if near_text else ". ") + what_changes[0].upper() + what_changes[1:] + ".")
    return Draft("attack", statement, [c.season_ev, c.climatology_ev], "season_edges_near_threshold",
                 attack_type="evidence_quality", derived=(c.low, c.high))


def _season_rows(v: ClaimView) -> list[tuple[str, list[float], float, str, str]] | None:
    rows = []
    for ev_id in v.cited_from("rainfall_seasonality"):
        s, areas = v.source(ev_id), v.state.evidence[ev_id].context.areas
        monthly = _monthly(v, areas[0]) if s and areas and "threshold_mm" in s else None
        if monthly is None:
            return None
        rows.append((v.place_name(areas[0]), monthly[0], float(s["threshold_mm"]), ev_id, monthly[1]))
    return rows if len(rows) >= 2 else None


def _comparison_changes(rows: list[tuple[str, list[float], float, str, str]],
                        band: float) -> list[tuple[float, list]] | None:
    t = rows[0][2]
    low, high = _thresholds(t, band)
    base = [_season(r[1], t) for r in rows]
    changed = []
    for th in (high, low):
        seasons = [_season(r[1], th) for r in rows]
        if not all(_same(a, b) for a, b in zip(seasons, base)):
            changed.append((th, seasons))
    return changed or None


def _comparison_edges(v: ClaimView) -> Draft | None:
    rows = _season_rows(v)
    changed = _comparison_changes(rows, v.config.season_band) if rows else None
    if rows is None or changed is None:
        return None
    sentences, derived = [], list(_thresholds(rows[0][2], v.config.season_band))
    for th, seasons in changed:
        parts = [f"{r[0]} {_span(s)}" + (f" ({s['months']} months)" if s else "") for r, s in zip(rows, seasons)]
        sentences.append(f"With {th:g} mm: {'; '.join(parts)}.")
        derived += [s["months"] for s in seasons if s]
    return Draft("attack", f"The comparison depends on the {rows[0][2]:g} mm cut-off. " + " ".join(sentences),
                 [r[3] for r in rows] + [r[4] for r in rows], "season_edges_near_threshold",
                 attack_type="evidence_quality", derived=tuple(derived))


def _small_rain_gap(v: ClaimView) -> Draft | None:
    top = _top_two(v, "precip_mm")
    if top is None or top[3] <= 0 or (top[1] - top[3]) / top[3] >= v.config.rain_gap:
        return None
    a_name, a, b_name, b, refs = top
    return Draft("attack", f"{a_name} (about {a:,.0f} mm a year) and {b_name} (about {b:,.0f} mm) differ by about "
                 f"{a - b:,.0f} mm, {(a - b) / b:.0%} of the smaller; for model estimates at single points, a gap this "
                 "small may not hold for area averages or another data set.", refs, "small_gap",
                 attack_type="evidence_quality", derived=(a - b, 100 * (a - b) / b))


def _small_temperature_gap(v: ClaimView) -> Draft | None:
    top = _top_two(v, "t2m_c")
    if top is None or top[1] - top[3] >= v.config.temperature_gap_c:
        return None
    a_name, a, b_name, b, refs = top
    return Draft("attack", f"The annual means differ by only {a - b:.1f} °C ({a_name} {a:.1f} °C, {b_name} {b:.1f} °C); "
                 "for model estimates at single points, a difference this small may not hold for area averages or "
                 "another data set.", refs, "small_gap", attack_type="evidence_quality", derived=(a - b,))


def _model_estimates(v: ClaimView) -> Draft | None:
    model_outputs = [e for e in v.claim.evidence if v.state.evidence[e].design == "model_output"]
    source = next(((v.source(e) or {}).get("source") for e in model_outputs if (v.source(e) or {}).get("source")), None)
    if not model_outputs or not source:
        return None
    return Draft("attack", f"These figures are model estimates ({source}), not measurements from rain gauges or weather "
                 "stations, so local records may differ.", model_outputs, "model_estimates_not_measurements",
                 attack_type="evidence_quality")


def _one_point(v: ClaimView) -> Draft | None:
    areas = v.claim.scope.areas
    if not v.claim.scope.point or len(areas) != 1:
        return None
    point = next((s["point"] for e in v.claim.evidence if isinstance(s := v.source(e), dict) and s.get("point")),
                 v.claim.scope.point)
    return Draft("attack", f"The figures are for one point ({point['lat']}, {point['lon']}), not an average over "
                 f"{v.place_name(areas[0])}.", list(v.claim.evidence), "one_point_not_area", attack_type="external_validity")


def _place_not_named(v: ClaimView) -> Draft | None:
    found, place = _work(v), v.places.get(v.claim.scope.areas[0]) if v.claim.scope.areas else None
    if found is None or place is None or not found[0].get("title"):
        return None
    title = found[0]["title"]
    if _names(title, [place.name, place.local_name]):
        return None
    country = _names(title, [place.country, *DEMONYMS.get(place.country or "", ())]) if place.country else None
    note = f"; it names “{country}”, not the place itself" if country else ""
    return Draft("attack", f"The record's title does not name {place.name}{note}, so the work may not be about "
                 f"{place.name}.", [found[1]], "place_not_named", attack_type="external_validity")


def _record_not_findings(v: ClaimView) -> Draft | None:
    return Draft("attack", "The record shows that the work exists and how often it is cited, not what it found.",
                 list(v.claim.evidence), "record_not_findings", attack_type="scope_overreach")


def _matches_not_studies(v: ClaimView) -> Draft | None:
    return Draft("attack", "A match count is not a count of relevant studies: OpenAlex matches the words anywhere in "
                 "titles, abstracts and full text.", list(v.claim.evidence), "matches_not_studies",
                 attack_type="scope_overreach")


def _approximate_boundary(v: ClaimView) -> Draft | None:
    if "approximate" not in (v.claim.scope.notes or "") + " ".join(v.state.evidence[e].excerpt for e in v.claim.evidence):
        return None
    return Draft("attack", "The bounding box comes from a hand-entered gazetteer of approximate boundaries, not a "
                 "survey-grade boundary data set.", list(v.claim.evidence), "approximate_boundary",
                 attack_type="evidence_quality")


CHALLENGES: dict[str, list[Callable[[ClaimView], Draft | None]]] = {
    "rain_normal": [_model_estimates, _one_point],
    "temperature_normal": [_model_estimates, _one_point],
    "seasonality": [_season_edges, _model_estimates, _one_point],
    "rain_comparison": [_small_rain_gap, _model_estimates],
    "temperature_comparison": [_small_temperature_gap, _model_estimates],
    "season_comparison": [_comparison_edges, _model_estimates],
    "search_count": [_matches_not_studies],
    "work_record": [_place_not_named, _record_not_findings],
    "location": [_approximate_boundary],
}


def _concede_if(pattern: str, statement: str) -> Callable[[ClaimView, Draft], Draft | None]:
    def answer(v: ClaimView, attack: Draft) -> Draft | None:
        if not re.search(pattern, v.claim.statement):
            return None
        return Draft("support", statement, list(attack.evidence_refs), f"answer:{attack.rule}", response="concession")
    return answer


ANSWERS: dict[str, Callable[[ClaimView, Draft], Draft | None]] = {
    "model_estimates_not_measurements": _concede_if(
        r"MERRA-2|reanalysis", "The statement names its source (NASA POWER/MERRA-2), so it does not present model "
        "estimates as measurements."),
    "one_point_not_area": _concede_if(
        r"representative point", "The statement already limits itself to the representative point."),
    "record_not_findings": _concede_if(
        r"according to OpenAlex", "The statement reports only the bibliographic record and makes no claim about the "
        "work's findings."),
    "matches_not_studies": _concede_if(
        r"\bmatched\b", "The statement says only how many works the search matched, not how many are relevant."),
    "approximate_boundary": _concede_if(
        r"\bapproximate\b", "The statement already calls the bounding box approximate."),
    "season_edges_near_threshold": _concede_if(
        r"depends? on the [\d.]+ mm threshold", "The statement already says how the result changes with the threshold."),
    "small_gap": _concede_if(
        r"may not hold for area averages", "The statement already says the gap is small and may not hold."),
    "place_not_named": _concede_if(
        r"not a study known to be about", "The statement already says the work is a search match, not a study known "
        "to be about the place."),
}


@dataclass
class Refinement:
    condition: str
    evidence: list[str] = field(default_factory=list)
    computation: dict[str, Any] | None = None
    title: str | None = None


def _refine_season_edges(v: ClaimView) -> Refinement | None:
    if v.kind == "seasonality":
        c = _season_check(v)
        if c is None or not c.changes:
            return None
        parts = []
        for th, season in c.changes:
            parts.append(f"with {th:g} mm no month would qualify" if season is None else
                         f"with {th:g} mm " + ("the season would run " if not parts else "") + _span(season))
        computation = {"method": "longest run of months above a wet-month threshold (helios_climate.seasonality)",
                       "thresholds_mm": [c.low, c.t, c.high],
                       "seasons": {f"{c.low:g}": c.at_low, f"{c.t:g}": c.base, f"{c.high:g}": c.at_high},
                       "monthly_precip_mm": dict(zip(MONTHS, c.values))}
        return Refinement(f"Its start and end depend on the {c.t:g} mm threshold: " + ", and ".join(parts) + ".",
                          [c.climatology_ev], computation,
                          f"Rainy season at wet-month thresholds of {c.low:g}, {c.t:g} and {c.high:g} mm")
    rows = _season_rows(v) if v.kind == "season_comparison" else None
    changed = _comparison_changes(rows, v.config.season_band) if rows else None
    if rows is None or changed is None:
        return None
    t = rows[0][2]
    low, high = _thresholds(t, v.config.season_band)
    parts = []
    for th, seasons in changed:
        if all(_same(seasons[0], s) for s in seasons[1:]):
            parts.append(f"with {th:g} mm {'both' if len(rows) == 2 else 'all'} run {_span(seasons[0])}")
        else:
            parts.append(f"with {th:g} mm " + " and ".join(
                f"{r[0]}'s runs {_span(s)}" + (f" ({s['months']} months)" if s else "") for r, s in zip(rows, seasons)))
    computation = {"method": "longest run of months above a wet-month threshold (helios_climate.seasonality)",
                   "thresholds_mm": [low, t, high],
                   "seasons": {r[0]: {f"{th:g}": _season(r[1], th) for th in (low, t, high)} for r in rows}}
    return Refinement(f"The comparison depends on the {t:g} mm threshold: " + "; ".join(parts) + ".",
                      [r[4] for r in rows], computation,
                      f"Rainy seasons at wet-month thresholds of {low:g}, {t:g} and {high:g} mm")


def _refine_small_gap(v: ClaimView) -> Refinement | None:
    field_name = {"rain_comparison": "precip_mm", "temperature_comparison": "t2m_c"}.get(v.kind)
    top = _top_two(v, field_name) if field_name else None
    if top is None:
        return None
    a_name, a, b_name, b, _ = top
    tail = "is small for model estimates at single points and may not hold for area averages or another data set."
    if field_name == "precip_mm":
        return Refinement(f"The gap, about {a - b:,.0f} mm ({(a - b) / b:.0%} of the smaller value), {tail}", [],
                          {"method": "difference of annual totals", "annual_precip_mm": {a_name: a, b_name: b},
                           "gap_mm": round(a - b, 1), "gap_share_of_smaller": round((a - b) / b, 4)},
                          f"Gap between the annual rainfall totals of {a_name} and {b_name}")
    return Refinement(f"A difference of {a - b:.1f} °C {tail}", [],
                      {"method": "difference of annual means", "annual_t2m_c": {a_name: a, b_name: b},
                       "difference_c": round(a - b, 2)},
                      f"Difference between the annual mean temperatures of {a_name} and {b_name}")


def _refine_place_not_named(v: ClaimView) -> Refinement | None:
    place = v.places.get(v.claim.scope.areas[0]) if v.claim.scope.areas else None
    if place is None:
        return None
    return Refinement(f"Its title does not name {place.name}, so it is a search match, not a study known to be about "
                      f"{place.name}.")


def _refine_model_estimates(v: ClaimView) -> Refinement | None:
    source = next((s["source"] for e in v.claim.evidence if isinstance(s := v.source(e), dict) and s.get("source")
                   and v.state.evidence[e].design == "model_output"), None)
    return Refinement(f"These are model estimates ({source}), not measurements.") if source else None


def _refine_one_point(v: ClaimView) -> Refinement | None:
    point = next((s["point"] for e in v.claim.evidence if isinstance(s := v.source(e), dict) and s.get("point")), None)
    areas = v.claim.scope.areas
    if point is None or len(areas) != 1:
        return None
    return Refinement(f"The figures are for the representative point ({point['lat']}, {point['lon']}), not an average "
                      f"over {v.place_name(areas[0])}.")


REFINEMENTS: dict[str, Callable[[ClaimView], Refinement | None]] = {
    "season_edges_near_threshold": _refine_season_edges,
    "small_gap": _refine_small_gap,
    "place_not_named": _refine_place_not_named,
    "model_estimates_not_measurements": _refine_model_estimates,
    "one_point_not_area": _refine_one_point,
    "record_not_findings": lambda v: Refinement("That is what the record says according to OpenAlex, not what the "
                                                "work found."),
    "matches_not_studies": lambda v: Refinement("That is how many works the search matched, not how many are relevant."),
    "approximate_boundary": lambda v: Refinement("The boundary is approximate."),
}
