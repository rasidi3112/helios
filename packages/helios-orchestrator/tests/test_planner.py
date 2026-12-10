import pytest
from pydantic import ValidationError

from helios_orchestrator.inquiry import InquirySpec, ResolvedPlace
from helios_orchestrator.planner import detect_gaps, detect_topics, plan_inquiry, search_terms

KHON_KAEN = ResolvedPlace(query="Khon Kaen", admin_area_id="iso3166-2:TH-40", name="Khon Kaen", country="THA",
                          point={"lat": 16.4419, "lon": 102.836}, match="exact")
VIENTIANE = ResolvedPlace(query="Vientiane", admin_area_id="iso3166-2:LA-VT", name="Vientiane", country="LAO",
                          point={"lat": 17.9757, "lon": 102.6331}, match="exact")


def spec(question, **kw):
    return InquirySpec(question=question, **kw)


def test_seasonality_question_gets_three_questions():
    plan = plan_inquiry(spec("When is the rainy season in Khon Kaen?"), [KHON_KAEN])
    assert [q.kind for q in plan.questions] == ["location", "climate_normals", "rainfall_seasonality"]
    assert plan.questions[2].steps[0].tool == "rainfall_seasonality"
    assert plan.questions[2].steps[0].arguments == {"lat": 16.4419, "lon": 102.836}
    assert all(q.depends_on == ["RQ1"] for q in plan.questions[1:])


def test_a_general_question_still_gets_a_climate_baseline():
    plan = plan_inquiry(spec("Give me an overview of Khon Kaen for a project proposal."), [KHON_KAEN])
    assert [q.kind for q in plan.questions] == ["location", "climate_normals"]
    assert plan.questions[1].rationale.startswith("default")


def test_two_places_add_a_comparison():
    plan = plan_inquiry(spec("Compare rainfall seasons in Khon Kaen and Vientiane."), [KHON_KAEN, VIENTIANE])
    assert [q.kind for q in plan.questions] == ["location", "climate_normals", "rainfall_seasonality", "comparison"]
    assert len(plan.questions[1].steps) == 2 and plan.questions[3].depends_on == ["RQ2", "RQ3"]


def test_topics_and_gaps_are_multilingual():
    assert "rainfall" in detect_topics("ฝนตกช่วงไหนที่ขอนแก่น")
    assert "seasonality" in detect_topics("Musim hujan di Yogyakarta kapan?")
    assert [g.topic for g in detect_gaps("How often does flooding hurt rice yields in Can Tho?")] == ["flooding", "crop_yields"]
    assert detect_topics("Is it dryer than last year?") == []


def test_plans_are_deterministic_and_validated():
    a = plan_inquiry(spec("When is the rainy season in Khon Kaen?", inquiry_id="inq_x"), [KHON_KAEN])
    b = plan_inquiry(spec("When is the rainy season in Khon Kaen?", inquiry_id="inq_x"), [KHON_KAEN])
    assert a.model_dump(exclude={"plan_id", "created_at"}) == b.model_dump(exclude={"plan_id", "created_at"})
    with pytest.raises(ValueError):
        plan_inquiry(spec("When is the rainy season?"), [])
    with pytest.raises(ValidationError):
        InquirySpec(question="Rain?", deliverables=["context_brief", "claims_table", "context_brief"])


def test_research_questions_get_an_openalex_search_per_place():
    plan = plan_inquiry(spec("What does research say about drought adaptation by rice farmers in Khon Kaen and Vientiane?"),
                        [KHON_KAEN, VIENTIANE])
    assert plan.planner == "rules-v2" and "literature" in plan.topics
    assert [q.kind for q in plan.questions] == ["location", "climate_normals", "rainfall_seasonality", "comparison",
                                                "literature"]
    steps = plan.questions[4].steps
    assert all(s.server == "scholarly" and s.tool == "search_works" and s.min_results == 3 for s in steps)
    assert [s.arguments for s in steps] == [{"query": "drought adaptation rice farmers Khon Kaen", "limit": 5},
                                            {"query": "drought adaptation rice farmers Vientiane", "limit": 5}]
    assert [s.fallback_arguments["query"] for s in steps] == ["drought adaptation rice farmers Thailand",
                                                              "drought adaptation rice farmers Laos"]


def test_search_terms_drop_question_words_and_place_names():
    assert search_terms("What do studies show on farmers' coping strategies in Khon Kaen?", [KHON_KAEN]) == \
        "farmers coping strategies"
    assert search_terms("What adaptation strategies do farmers in Khon Kaen use?", [KHON_KAEN]) == \
        "adaptation strategies farmers"
    assert search_terms("งานวิจัยเกี่ยวกับขอนแก่น", [KHON_KAEN]) == ""


def test_a_population_question_asks_for_the_country_total():
    plan = plan_inquiry(spec("What is the population of Khon Kaen?"), [KHON_KAEN])
    assert "population" in plan.topics
    assert [q.kind for q in plan.questions] == ["location", "climate_normals", "population"]
    step = plan.questions[2].steps[0]
    assert (step.server, step.tool, step.arguments) == ("stats", "get_indicator",
                                                        {"country": "THA", "indicator": "SP.POP.TOTL"})
    assert plan.questions[2].materiality == "high"
    assert "country total" in plan.questions[2].rationale
    assert "population" in detect_topics("ประชากรของขอนแก่น")
    assert "population" in detect_topics("dân số của Cần Thơ là bao nhiêu?")
    assert "population" in detect_topics("berapa populasi Yogyakarta?")
    assert "population" in detect_topics("¿Cuál es la población de Cusco?")
    assert "population" not in detect_topics("What does research say about drought adaptation by rice farmers in Khon Kaen?")


def test_a_yield_question_asks_for_the_country_cereal_yield():
    plan = plan_inquiry(spec("What are rice yields in Khon Kaen?"), [KHON_KAEN])
    assert "cereal_yield" in plan.topics
    question = next(q for q in plan.questions if q.kind == "cereal_yield")
    assert question.materiality == "high" and "whole country" in question.rationale
    assert question.steps[0].arguments == {"country": "THA", "indicator": "AG.YLD.CREL.KG"}
    assert "crop_yields" not in [g.topic for g in plan.gaps]
    both = plan_inquiry(spec("Compare rice yields in Khon Kaen and Vientiane."), [KHON_KAEN, VIENTIANE])
    steps = next(q for q in both.questions if q.kind == "cereal_yield").steps
    assert [s.arguments["country"] for s in steps] == ["THA", "LAO"]
    flooded = plan_inquiry(spec("How often does flooding hurt rice yields in Khon Kaen?"), [KHON_KAEN])
    assert [g.topic for g in flooded.gaps] == ["flooding"]
    mixed = plan_inquiry(spec("Compare rice yields and production in Khon Kaen."), [KHON_KAEN])
    assert any(q.kind == "cereal_yield" for q in mixed.questions)
    assert [g.detail for g in mixed.gaps if g.topic == "crop_yields"] == [
        "harvest and production quantities are not served; cereal yield is only kilograms per hectare for the whole country"]
    assert "cereal_yield" in detect_topics("năng suất lúa ở Cần Thơ")
    assert "cereal_yield" not in detect_topics("What is rice production in Khon Kaen?")


def test_production_stays_a_gap_when_the_question_is_not_about_yield():
    plan = plan_inquiry(spec("What is rice production in Khon Kaen?"), [KHON_KAEN])
    assert "cereal_yield" not in [q.kind for q in plan.questions]
    assert [g.topic for g in plan.gaps] == ["crop_yields"]
    missing = plan_inquiry(spec("What are rice yields in Khon Kaen?"), [KHON_KAEN], servers={"geo", "climate"})
    assert "cereal_yield" not in [q.kind for q in missing.questions]
    assert [g.topic for g in missing.gaps] == ["crop_yields"]


def test_population_is_a_gap_without_the_stats_server():
    plan = plan_inquiry(spec("What is the population of Khon Kaen?"), [KHON_KAEN], servers={"geo", "climate"})
    assert "population" not in [q.kind for q in plan.questions]
    assert [g.topic for g in plan.gaps] == ["population"]


def test_literature_is_a_gap_when_no_scholarly_server_is_up():
    plan = plan_inquiry(spec("What adaptation strategies do farmers in Khon Kaen use?"), [KHON_KAEN],
                        servers={"geo", "climate", "world"})
    assert "literature" not in [q.kind for q in plan.questions]
    assert [g.topic for g in plan.gaps] == ["literature"]
