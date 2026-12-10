from __future__ import annotations

import re

from helios_orchestrator.inquiry import (
    CapabilityGapNote,
    InquirySpec,
    PlanStep,
    ResearchPlan,
    ResearchQuestion,
    ResolvedPlace,
)

PLANNER = "rules-v2"

TOPICS: dict[str, set[str]] = {
    "rainfall": {"rain", "rainfall", "rainy", "precipitation", "monsoon", "drought", "dry", "wet", "dry spell",
                 "ฝน", "ຝົນ", "mưa", "hujan", "lluvia"},
    "temperature": {"temperature", "heat", "hot", "warm", "cold", "อุณหภูมิ", "nhiệt độ", "suhu", "temperatura"},
    "seasonality": {"season", "seasons", "seasonal", "seasonality", "monsoon", "planting", "sowing", "calendar",
                    "month", "months", "when", "ฤดู", "ລະດູ", "mùa", "musim", "temporada"},
    "climate": {"climate", "weather", "climatology", "ภูมิอากาศ", "ດິນຟ້າອາກາດ", "khí hậu", "iklim", "clima"},
    "literature": {"research", "study", "studies", "studied", "literature", "evidence", "paper", "papers",
                   "publications", "published", "scholarly", "academic", "adaptation", "adapt", "adapting",
                   "strategy", "strategies", "practice", "practices", "resilience", "coping",
                   "งานวิจัย", "การศึกษา", "nghiên cứu", "penelitian", "investigación"},
    "population": {"population", "populations", "inhabitants", "habitantes", "ประชากร", "ປະຊາກອນ",
                   "dân số", "populasi", "penduduk", "población"},
    "cereal_yield": {"yield", "yields", "ผลผลิตต่อไร่", "năng suất", "produktivitas", "hasil per hektar",
                     "rendimiento"},
}
GAP_TOPICS: dict[str, tuple[set[str], str]] = {
    "flooding": ({"flood", "floods", "flooding", "น้ำท่วม", "ນ້ຳຖ້ວມ", "lũ", "banjir", "inundación"},
                 "no flood-hazard data source is registered yet"),
    "crop_yields": ({"yield", "yields", "harvest", "production"}, "no agricultural statistics source is registered yet"),
    "markets": ({"price", "prices", "market", "markets"}, "no market data source is registered yet"),
    "soils": ({"soil", "soils"}, "no soil data source is registered yet (SoilGrids is planned)"),
}
COUNTRY_NAMES = {"THA": "Thailand", "LAO": "Laos", "KHM": "Cambodia", "VNM": "Vietnam", "MMR": "Myanmar",
                 "IDN": "Indonesia", "PHL": "Philippines", "MYS": "Malaysia", "KEN": "Kenya", "PER": "Peru"}
SEARCH_STOPWORDS = frozenset("""
a about across after against all also among an and any are as at be been being between both but by can could
did do does doing done during each either for from had has have having how i if in into is it its just may might
more most much must my no nor not of on or other our out over own same should so some such than that the their
them then there these they this those through to too under until up very was we were what when where which while
who whom why will with within would you your tell show give find found know known say says said list summarize
summarise explain describe please recent latest current compare compared comparison versus vs
research researchers study studies studied literature evidence paper papers publication publications published
scholarly academic review reviews use used uses using like get make help
""".split())
MIN_RESULTS = 3
MAX_TERMS = 6


def _terms_in(text: str, terms: set[str]) -> bool:
    folded = text.casefold()
    words = set(re.findall(r"\w+", folded))
    return any((t in words) if re.fullmatch(r"[a-z]+", t) else (t.casefold() in folded) for t in terms)


def detect_topics(question: str) -> list[str]:
    return [topic for topic, terms in TOPICS.items() if _terms_in(question, terms)]


def detect_gaps(question: str) -> list[CapabilityGapNote]:
    return [CapabilityGapNote(topic=topic, detail=detail)
            for topic, (terms, detail) in GAP_TOPICS.items() if _terms_in(question, terms)]


def _point_args(place: ResolvedPlace) -> dict[str, float]:
    return {"lat": place.point["lat"], "lon": place.point["lon"]}


def search_terms(question: str, places: list[ResolvedPlace]) -> str:
    place_words = {w.casefold() for p in places for text in (p.query, p.name, p.local_name or "")
                   for w in re.findall(r"\w+", text)}
    terms: list[str] = []
    for raw in re.findall(r"[A-Za-z][A-Za-z'’-]*", question):
        word = re.sub(r"['’]s?$", "", raw.casefold()).strip("-")
        if len(word) >= 3 and word not in SEARCH_STOPWORDS and word not in place_words and word not in terms:
            terms.append(word)
    return " ".join(terms[:MAX_TERMS])


def _cereal_step(i: int, place: ResolvedPlace, rq_id: str) -> PlanStep:
    return PlanStep(id=f"{rq_id}.s{i}", server="stats", tool="get_indicator",
                    arguments={"country": place.country, "indicator": "AG.YLD.CREL.KG"}, place=place.admin_area_id,
                    produces=["stat:Indicator[cereal_yield;unit=kg/ha]"])


def _population_step(i: int, place: ResolvedPlace, rq_id: str) -> PlanStep:
    return PlanStep(id=f"{rq_id}.s{i}", server="stats", tool="get_indicator",
                    arguments={"country": place.country, "indicator": "SP.POP.TOTL"}, place=place.admin_area_id,
                    produces=["stat:Indicator[population;unit=1]"])


def _literature_step(i: int, place: ResolvedPlace, terms: str, rq_id: str) -> PlanStep:
    country = COUNTRY_NAMES.get(place.country)
    wider = {"query": f"{terms} {country}", "limit": 5} if terms and country else None
    return PlanStep(id=f"{rq_id}.s{i}", server="scholarly", tool="search_works",
                    arguments={"query": f"{terms} {place.name}".strip(), "limit": 5}, place=place.admin_area_id,
                    produces=["bib:WorkRecord"], fallback_arguments=wider, min_results=MIN_RESULTS if wider else None)


def plan_inquiry(spec: InquirySpec, places: list[ResolvedPlace], *, servers: set[str] | None = None) -> ResearchPlan:
    if not places:
        raise ValueError("planning needs at least one resolved place")
    places = places[:3]
    names = " and ".join(p.name for p in places)
    ids = [p.admin_area_id for p in places]
    topics = detect_topics(spec.question)
    wants_climate = bool({"rainfall", "temperature", "climate", "seasonality"} & set(topics))
    wants_seasonality = bool({"seasonality", "rainfall"} & set(topics))

    questions = [ResearchQuestion(
        id="RQ1", kind="location", question=f"Where exactly {'are' if len(places) > 1 else 'is'} {names}?",
        rationale="always: every claim is scoped to resolved admin areas",
        places=ids, materiality="low",
        steps=[PlanStep(id=f"RQ1.s{i}", server="geo", tool="admin_to_bbox", arguments={"admin_area_id": p.admin_area_id},
                        place=p.admin_area_id, produces=["geo:BBox"]) for i, p in enumerate(places, 1)],
    )]
    questions.append(ResearchQuestion(
        id="RQ2", kind="climate_normals",
        question=f"What are the long-term monthly rainfall and temperature normals for {names}?",
        rationale=("climate terms in the question: " + ", ".join(t for t in topics if t != "seasonality")) if wants_climate
                  else "default: an area profile needs a climate baseline",
        places=ids, depends_on=["RQ1"], materiality="high" if wants_climate else "medium",
        steps=[PlanStep(id=f"RQ2.s{i}", server="climate", tool="monthly_climatology", arguments=_point_args(p),
                        place=p.admin_area_id, produces=["ts:MonthlyClimatology[precipitation_flux;unit=mm/d]",
                                                         "ts:MonthlyClimatology[air_temperature;unit=Cel]"])
               for i, p in enumerate(places, 1)],
    ))
    if wants_seasonality:
        questions.append(ResearchQuestion(
            id="RQ3", kind="rainfall_seasonality",
            question=f"When is the rainy season in {names}, and which months are driest?",
            rationale="seasonality or rainfall terms in the question",
            places=ids, depends_on=["RQ1"], materiality="high",
            steps=[PlanStep(id=f"RQ3.s{i}", server="climate", tool="rainfall_seasonality", arguments=_point_args(p),
                            place=p.admin_area_id, produces=["stat:RainfallSeasonality"])
                   for i, p in enumerate(places, 1)],
        ))
    if len(places) > 1:
        questions.append(ResearchQuestion(
            id=f"RQ{len(questions) + 1}", kind="comparison",
            question=f"How do {names} compare on rainfall and temperature?",
            rationale="more than one place in the inquiry",
            places=ids, depends_on=[q.id for q in questions if q.kind in ("climate_normals", "rainfall_seasonality")],
            materiality="high",
        ))
    gaps = detect_gaps(spec.question)
    if "literature" in topics:
        if servers is not None and "scholarly" not in servers:
            gaps.append(CapabilityGapNote(topic="literature", detail="the scholarly search server is not available"))
        else:
            terms = search_terms(spec.question, places)
            rq_id = f"RQ{len(questions) + 1}"
            questions.append(ResearchQuestion(
                id=rq_id, kind="literature",
                question=(f"What has been published on “{terms}” for {names}?" if terms
                          else f"What has been published about {names}?"),
                rationale="research or adaptation terms in the question; searched as: " + (terms or "(place names only)"),
                places=ids, depends_on=["RQ1"], materiality="high",
                steps=[_literature_step(i, p, terms, rq_id) for i, p in enumerate(places, 1)],
            ))
    if "population" in topics:
        if servers is not None and "stats" not in servers:
            gaps.append(CapabilityGapNote(topic="population", detail="the statistics server is not available"))
        else:
            countries = list(dict.fromkeys(COUNTRY_NAMES.get(p.country, p.country) for p in places))
            country_text = " and ".join(countries)
            if len(countries) == 1:
                asked = f"What is the recorded total population of {country_text}, the country of {names}?"
            else:
                asked = f"What are the recorded total populations of {country_text}, the countries of {names}?"
            rq_id = f"RQ{len(questions) + 1}"
            questions.append(ResearchQuestion(
                id=rq_id, kind="population", question=asked,
                rationale="population terms in the question; the figure is the country total, not the administrative area",
                places=ids, depends_on=["RQ1"], materiality="high",
                steps=[_population_step(i, p, rq_id) for i, p in enumerate(places, 1)],
            ))
    if "cereal_yield" in topics:
        if servers is None or "stats" in servers:
            if _terms_in(spec.question, {"harvest", "production"}):
                detail = ("harvest and production quantities are not served; cereal yield is only kilograms "
                          "per hectare for the whole country")
                gaps = [CapabilityGapNote(topic="crop_yields", detail=detail) if g.topic == "crop_yields" else g
                        for g in gaps]
            else:
                gaps = [g for g in gaps if g.topic != "crop_yields"]
            countries = list(dict.fromkeys(COUNTRY_NAMES.get(p.country, p.country) for p in places))
            country_text = " and ".join(countries)
            if len(countries) == 1:
                asked = f"What is the recorded cereal yield of {country_text}, the country of {names}?"
            else:
                asked = f"What are the recorded cereal yields of {country_text}, the countries of {names}?"
            rq_id = f"RQ{len(questions) + 1}"
            questions.append(ResearchQuestion(
                id=rq_id, kind="cereal_yield", question=asked,
                rationale=("yield terms in the question; the figure is cereal yield for the whole country, "
                           "not one crop in the administrative area"),
                places=ids, depends_on=["RQ1"], materiality="high",
                steps=[_cereal_step(i, p, rq_id) for i, p in enumerate(places, 1)],
            ))
    return ResearchPlan(inquiry_id=spec.inquiry_id, planner=PLANNER, questions=questions, gaps=gaps, topics=topics)
