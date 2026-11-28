import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from helios_climate import PowerClient
from helios_climate import build_server as build_climate_server
from helios_core import new_id
from helios_core.mcp import META_PROTOCOL_VERSION, request
from helios_debate import DebateConfig, DebateRunner, Place, assess, claim_kind, decide
from helios_models import PRICES, BudgetLedger, ModelBinding, ModelResponse, ModelRouter, TokenUsage
from helios_prov import ActorRef, InMemoryLedger, InMemoryPayloadStore, put_json
from helios_scholarly import OpenAlexClient
from helios_scholarly import build_server as build_scholarly_server
from helios_verifier import CitationVerifier
from helios_world import (
    AddClaim,
    AddEvidence,
    Argument,
    Claim,
    EvidenceItem,
    Patch,
    Scope,
    SourceRef,
    VerificationRecord,
    WorldMeta,
    WorldStore,
)

REPO = Path(__file__).resolve().parents[3]
CLIMATE = build_climate_server(PowerClient(fixtures_dir=REPO / "servers/climate/tests/fixtures"))
SCHOLARLY = build_scholarly_server(OpenAlexClient(fixtures_dir=REPO / "servers/scholarly/tests/fixtures"))
META = {"_meta": {META_PROTOCOL_VERSION: "2026-07-28"}}
KK, VT = "iso3166-2:TH-40", "iso3166-2:LA-VT"
POINTS = {KK: {"lat": 16.4419, "lon": 102.836}, VT: {"lat": 17.9757, "lon": 102.6331}}
PLACES = {KK: Place("Khon Kaen", "ขอนแก่น", "Thailand"), VT: Place("Vientiane", "ວຽງຈັນ", "Laos")}
AUTHOR = ActorRef(kind="system", id="test-orchestrator")
W, B, RUN = "debate-test", "runs/run_debate", "run_debate"
SOURCE = "(January 2001 - December 2025, NASA POWER/MERRA-2)"


class World:
    def __init__(self):
        self.ledger, self.payloads = InMemoryLedger(), InMemoryPayloadStore()
        self.store = WorldStore.sqlite(":memory:", ledger=self.ledger, payloads=self.payloads)
        self.store.create_world(WorldMeta(world=W, title="Debate test"), author=AUTHOR, run_id=RUN)
        self.store.fork(W, "main", B, actor=AUTHOR, run_id=RUN)
        self.ops, self.structured = [], {}

    def evidence(self, server, name, tool, args, area, design, *, edit=None):
        result = server.handle(request(1, "tools/call", {**META, "name": tool, "arguments": args}))["result"]
        if edit:
            edit(result["structuredContent"])
        ev = EvidenceItem(id=new_id("ev"), source=SourceRef(kind="tool_result", uri=f"payload:{put_json(self.payloads, result)}",
                                                            tool_ref=f"{name}@0.1.0#{tool}", publisher=name),
                          excerpt=f"{tool} for {area}", design=design, context=Scope(areas=[area]), extracted_by="test")
        self.ops.append(AddEvidence(evidence=ev))
        self.structured[ev.id] = result["structuredContent"]
        return ev.id

    def normals(self, area, **kw):
        return self.evidence(CLIMATE, "climate", "monthly_climatology", POINTS[area], area, "model_output", **kw)

    def season(self, area):
        return self.evidence(CLIMATE, "climate", "rainfall_seasonality", POINTS[area], area, "model_output")

    def search(self, area, query):
        return self.evidence(SCHOLARLY, "OpenAlex", "search_works", {"query": query, "limit": 5}, area, "reference_data")

    def claim(self, statement, evidence, subject, areas, point=None):
        c = Claim(id=new_id("clm"), statement=statement, kind="descriptive", subject=subject, evidence=evidence,
                  scope=Scope(areas=areas, point=point), created_by="test")
        self.ops.append(AddClaim(claim=c))
        return c.id

    def checked(self):
        head = self.store.resolve(W, B)
        self.store.apply(W, B, Patch(base_commit=head, ops=self.ops, author=AUTHOR, run_id=RUN, message="claims"))
        self.ops = []
        CitationVerifier(self.payloads, ledger=self.ledger).verify_branch(self.store, W, B, run_id=RUN, author=AUTHOR)
        return self.store.state(W, B)

    def runner(self, **kw):
        return DebateRunner(self.payloads, ledger=self.ledger, places=PLACES, **kw)


def by_rule(record):
    return {a.rule: a for a in record.arguments}


def assert_grounded(record):
    assert all(a.citation in ("verified", "unverifiable") and not a.dismissed for a in record.arguments)


def test_the_khon_kaen_season_is_contested_because_october_sits_on_the_threshold():
    w = World()
    w.normals(KK)
    claim = w.claim("At the representative point of Khon Kaen, the rainy season runs from May to October (6 months with "
                    "more than 100 mm each) and brings about 88% of the year's rain; August is the wettest month (about "
                    f"264 mm) and December the driest (about 4 mm) {SOURCE}.", [w.season(KK)],
                    [KK, "helios:rainy_season"], [KK], POINTS[KK])
    state = w.checked()
    assert claim_kind(state.claims[claim]) == "seasonality"
    record = w.runner().debate(state, claim, run_id=RUN)
    assert record.verdict == "contested" and record.citation_verdict == "verified" and record.rounds == 2
    rules = by_rule(record)
    edges = rules["season_edges_near_threshold"]
    assert edges.statement == ("Where the season starts and ends depends on the 100 mm cut-off: October has 102.3 mm "
                               "and April has 81.0 mm. With 120 mm it would run May to September; with 80 mm, April to "
                               "October.")
    assert edges.citation == "verified" and len(edges.evidence_refs) == 2
    assert rules["answer:model_estimates_not_measurements"].responds_to == rules["model_estimates_not_measurements"].id
    assert record.open_attacks == [edges.id]
    assert "88%" in rules["sharp_season"].statement and rules["citations_check_out"].kind == "support"
    assert_grounded(record)


def test_vientiane_season_hinges_on_its_october():
    w = World()
    w.normals(VT)
    claim = w.claim("At the representative point of Vientiane, the rainy season runs from May to September (5 months "
                    f"with more than 100 mm each) {SOURCE}.", [w.season(VT)], [VT, "helios:rainy_season"], [VT], POINTS[VT])
    record = w.runner().debate(w.checked(), claim)
    assert record.verdict == "contested"
    assert by_rule(record)["season_edges_near_threshold"].statement == (
        "Where the season starts and ends depends on the 100 mm cut-off: October has 84.9 mm. With 80 mm it would run "
        "May to October.")


def test_qualified_normals_are_accepted_and_unqualified_ones_contested():
    w = World()
    ev = w.normals(KK)
    qualified = w.claim(f"Long-term mean annual precipitation at the representative point of Khon Kaen is about 1,366 mm "
                        f"{SOURCE}.", [ev], [KK, "cf:precipitation_flux"], [KK], POINTS[KK])
    bare = w.claim("Khon Kaen gets about 1,366 mm of rain a year.", [ev], [KK, "cf:precipitation_flux"], [KK], POINTS[KK])
    state = w.checked()
    runner = w.runner()
    accepted = runner.debate(state, qualified)
    assert accepted.verdict == "accepted" and accepted.open_attacks == []
    assert {a.response for a in accepted.arguments if a.responds_to} == {"concession"}
    assert by_rule(accepted)["one_point_not_area"].statement == "The figures are for one point (16.442, 102.836), not an average over Khon Kaen."
    assert "January 2001 - December 2025" in by_rule(accepted)["long_record"].statement
    contested = runner.debate(state, bare)
    assert contested.verdict == "contested" and len(contested.open_attacks) == 2
    assert_grounded(accepted)
    assert_grounded(contested)


def test_comparisons_with_small_gaps_are_contested_and_wide_gaps_supported():
    w = World()
    kk, vt = w.normals(KK), w.normals(VT)
    dry = w.normals(VT, edit=lambda s: s["annual"].update(precip_mm=900.0))
    rain = w.claim("Khon Kaen receives the most rain on average of the places compared (Khon Kaen about 1,366 mm, "
                   "Vientiane about 1,216 mm a year at each area's representative point, January 2001 - December 2025, "
                   "NASA POWER/MERRA-2).", [kk, vt], [KK, VT, "cf:precipitation_flux"], [KK, VT])
    temperature = w.claim(f"Annual mean 2 m air temperatures compared: Khon Kaen 26.6 °C, Vientiane 25.9 °C {SOURCE}.",
                          [kk, vt], [KK, VT, "cf:air_temperature"], [KK, VT])
    wide = w.claim("Khon Kaen receives the most rain on average of the places compared (Khon Kaen about 1,366 mm, "
                   "Vientiane about 900 mm a year at each area's representative point, NASA POWER/MERRA-2).", [kk, dry],
                   [KK, VT, "cf:precipitation_flux"], [KK, VT])
    seasons = w.claim(f"Rainy seasons compared: Khon Kaen May to October (6 months); Vientiane May to September "
                      f"(5 months) {SOURCE}.", [w.season(KK), w.season(VT)], [KK, VT, "helios:rainy_season"], [KK, VT])
    state, runner = w.checked(), w.runner()

    gap = by_rule(runner.debate(state, rain))["small_gap"]
    assert "differ by about 150 mm, 12% of the smaller" in gap.statement and gap.citation == "verified"
    assert "differ by only 0.6 °C" in by_rule(runner.debate(state, temperature))["small_gap"].statement
    wide_record = runner.debate(state, wide)
    assert wide_record.verdict == "accepted" and "52% more" in by_rule(wide_record)["clear_gap"].statement
    season_record = runner.debate(state, seasons)
    assert season_record.verdict == "contested"
    assert by_rule(season_record)["season_edges_near_threshold"].statement == (
        "The comparison depends on the 100 mm cut-off. With 120 mm: Khon Kaen May to September (5 months); Vientiane "
        "May to September (5 months). With 80 mm: Khon Kaen April to October (7 months); Vientiane May to October "
        "(6 months).")
    for cid in (rain, temperature, wide, seasons):
        assert_grounded(runner.debate(state, cid))


def test_literature_records_that_name_the_place_are_accepted_and_others_contested():
    w = World()
    kk_ev = w.search(KK, "drought adaptation rice farmers Khon Kaen")
    vt_ev = w.search(VT, "drought adaptation rice farmers Vientiane")
    claims = {}
    for area, ev in ((KK, kk_ev), (VT, vt_ev)):
        work = w.structured[ev]["works"][0]
        claims[area] = w.claim(f"“{work['title']}” by {work['authors'][0]} and others ({work['year']}) has been cited "
                               f"{work['cited_by_count']} times according to OpenAlex.", [ev],
                               [area, f"openalex:{work['id']}"], [area])
    count = w.claim("A search of OpenAlex for “drought adaptation rice farmers Khon Kaen” matched 531 works.", [kk_ev],
                    [KK, "bib:search"], [KK])
    state, runner = w.checked(), w.runner()

    named = runner.debate(state, claims[KK])
    assert named.verdict == "accepted" and by_rule(named)["title_names_place"].statement == "The record's title names “Khon Kaen”."
    unnamed = runner.debate(state, claims[VT])
    assert unnamed.verdict == "contested"
    assert by_rule(unnamed)["place_not_named"].statement == (
        "The record's title does not name Vientiane; it names “Lao”, not the place itself, so the work may not be "
        "about Vientiane.")
    counted = runner.debate(state, count)
    assert counted.verdict == "accepted" and [a.attack_type for a in counted.arguments if a.kind == "attack"] == ["scope_overreach"]
    for record in (named, unnamed, counted):
        assert_grounded(record)


def test_a_claim_whose_citations_fail_needs_review():
    w = World()
    claim = w.claim(f"Long-term mean annual precipitation at the representative point of Khon Kaen is about 1,500 mm "
                    f"{SOURCE}.", [w.normals(KK)], [KK, "cf:precipitation_flux"], [KK], POINTS[KK])
    record = w.runner().debate(w.checked(), claim)
    assert record.verdict == "needs_review" and record.citation_verdict == "partial"
    assert [a.attack_type for a in record.arguments if a.kind == "attack"][0] == "citation_mismatch"
    assert "citations_check_out" not in by_rule(record)


class ScriptedDebater:
    provider = "fake"

    def __init__(self, *answers):
        self.answers = list(answers)

    def complete(self, binding, request):
        text = json.dumps(self.answers.pop(0))
        return ModelResponse(text=text, model=binding.model, stop_reason="end_turn",
                             usage=TokenUsage(input_tokens=1500, output_tokens=200), raw={"text": text})


def test_model_arguments_are_citation_checked_and_weighed_before_they_count():
    w = World()
    w.normals(KK)
    season = w.season(KK)
    claim = w.claim(f"At the representative point of Khon Kaen, the rainy season runs from May to October {SOURCE}.",
                    [season], [KK, "helios:rainy_season"], [KK], POINTS[KK])
    state = w.checked()
    adapter = ScriptedDebater(
        {"arguments": [
            {"kind": "support", "attack_type": "none", "statement": "August is the wettest month, with about 264 mm.",
             "evidence": [season]},
            {"kind": "attack", "attack_type": "contrary_evidence", "statement": "Gauge records show October averages 60 mm.",
             "evidence": [season]},
            {"kind": "attack", "attack_type": "external_validity", "statement": "The west of the province is drier.",
             "evidence": ["ev_not_in_this_claim"]},
        ]},
        {"arguments": [{"kind": "attack", "attack_type": "contrary_evidence",
                        "statement": "Farmers in the province report the rains arriving later than the record shows.",
                        "evidence": [season]}]},
        {"arguments": [{"kind": "attack", "attack_type": "contrary_evidence",
                        "statement": "October counts as wet only under the source's 100 mm rule, which contradicts "
                                     "calling October part of the rainy season.",
                        "evidence": [season]}]},
    )
    budget = BudgetLedger(w.ledger)
    root = budget.allocate(None, "run", "1.00", run_id=RUN)
    router = ModelRouter(ledger=w.ledger, payloads=w.payloads, budget=budget, adapters={"fake": adapter},
                         prices={"fake-opus": PRICES["claude-opus-5-5"]})
    runner = w.runner(router=router, model=ModelBinding("fake", "fake-opus"))

    first = runner.debate(state, claim, run_id=RUN, budget_node=root)
    assert first.method == "rules+model" and first.model == "fake-opus"
    written = [a for a in first.arguments if a.rule is None]
    assert [(a.kind, a.citation, a.dismissed) for a in written] == [
        ("support", "verified", False), ("attack", "partial", True), ("attack", "unverifiable", True)]
    assert first.verdict == "contested" and "2 arguments were dismissed" in first.notes[0]
    weak = runner.debate(state, claim, run_id=RUN, budget_node=root)
    model_attack = next(a for a in weak.arguments if a.rule is None)
    assert model_attack.strength == "weak" and weak.verdict == "contested"
    assert any(n.startswith("1 weak challenge did not count") for n in weak.notes)
    strong = runner.debate(state, claim, run_id=RUN, budget_node=root)
    assert strong.verdict == "needs_review" and "evidence-backed challenge disputes the claim itself" in strong.reason
    calls = [e for e in w.ledger.events(RUN) if e.type == "model.call"]
    assert len(calls) == 3 and budget.remaining(root) == Decimal("1.00") - 3 * Decimal("0.010000")


def test_debate_branch_commits_the_records_and_logs_every_step():
    w = World()
    ev = w.normals(KK)
    claims = [w.claim(f"Long-term mean annual precipitation at the representative point of Khon Kaen is about 1,366 mm "
                      f"{SOURCE}.", [ev], [KK, "cf:precipitation_flux"], [KK], POINTS[KK]),
              w.claim("Khon Kaen gets about 1,366 mm of rain a year.", [ev], [KK, "cf:precipitation_flux"], [KK], POINTS[KK])]
    w.checked()
    records, commit = w.runner().debate_branch(w.store, W, B, claim_ids=claims, materiality={claims[0]: "high"},
                                               run_id=RUN, author=AUTHOR)
    assert commit.message == "Debate (rules-v2): 2 debated, 1 accepted, 1 contested; 1 refined, now 1 accepted"
    state = w.store.state(W, B)
    assert [state.debate(c).verdict for c in claims] == ["accepted", "accepted"]
    assert [d.verdict for d in state.debate_history(claims[1])] == ["contested", "accepted"]
    assert [r.materiality for r in records] == ["high", "high", "high"] and w.store.verify(W, B).ok
    events = w.ledger.events(RUN)
    assert not [e for e in events if e.type in ("argument.added", "debate.round")]
    closed = [e for e in events if e.type == "debate.closed"]
    assert [e.activity["verdict"] for e in closed] == ["accepted", "contested", "accepted"]
    assert [json.loads(w.payloads.get(e.outputs[0].hash)) for e in closed] == [r.model_dump(mode="json") for r in records]
    assert closed[1].activity["summary"].endswith("; open: model_estimates_not_measurements, one_point_not_area; "
                                                  "refined into v2")
    assert closed[2].activity["refines"] == records[1].id and "; refines v1 after dbt_" in closed[2].activity["summary"]
    verified = [e for e in events if e.type == "evidence.verified"][-1]
    assert re.fullmatch(rf"{claims[1]} v2 verified: (\d+) of \1 facts found", verified.activity["summary"])
    assert w.ledger.verify_run(RUN, payloads=w.payloads).ok


def refine(w, claim_id):
    w.runner().debate_branch(w.store, W, B, claim_ids=[claim_id], run_id=RUN, author=AUTHOR)
    state = w.store.state(W, B)
    history = state.debate_history(claim_id)
    return history[0], history[-1], state.claims[claim_id], state


def test_a_contested_season_is_refined_into_a_conditional_claim_and_accepted():
    w = World()
    climatology = w.normals(KK)
    statement = (f"At the representative point of Khon Kaen, the rainy season runs from May to October (6 months with "
                 f"more than 100 mm each) {SOURCE}.")
    claim = w.claim(statement, [w.season(KK)], [KK, "helios:rainy_season"], [KK], POINTS[KK])
    w.checked()
    first, final, refined, state = refine(w, claim)
    assert (first.verdict, final.verdict) == ("contested", "accepted")
    assert refined.version == 2 and refined.supersedes == f"{claim}@1" and refined.refined_from_debate == first.id
    assert first.refinement == f"{claim}@2" and final.claim_version == 2
    assert refined.statement == statement + (" Its start and end depend on the 100 mm threshold: with 120 mm the "
                                             "season would run May to September, and with 80 mm April to October.")
    assert state.history[claim][0].statement == statement
    assert state.verification(claim).verdict == "verified" and state.verification(claim).claim_version == 2
    computed = [state.evidence[e] for e in refined.evidence if state.evidence[e].design == "computation"]
    assert len(computed) == 1 and computed[0].source.kind == "computation" and climatology in refined.evidence
    body = json.loads(w.payloads.get(computed[0].source.uri.removeprefix("payload:")))["structuredContent"]
    assert body["thresholds_mm"] == [80.0, 100.0, 120.0] and body["seasons"]["120"]["end"] == "SEP"
    answer = next(a for a in final.arguments if a.rule == "answer:season_edges_near_threshold")
    assert answer.response == "concession"
    assert w.store.verify(W, B).ok and w.ledger.verify_run(RUN, payloads=w.payloads).ok


def test_refined_comparisons_state_how_small_the_gap_is():
    w = World()
    kk, vt = w.normals(KK), w.normals(VT)
    rain = w.claim("Khon Kaen receives the most rain on average of the places compared (Khon Kaen about 1,366 mm, "
                   "Vientiane about 1,216 mm a year at each area's representative point, NASA POWER/MERRA-2).", [kk, vt],
                   [KK, VT, "cf:precipitation_flux"], [KK, VT])
    heat = w.claim(f"Annual mean 2 m air temperatures compared: Khon Kaen 26.6 °C, Vientiane 25.9 °C {SOURCE}.",
                   [kk, vt], [KK, VT, "cf:air_temperature"], [KK, VT])
    seasons = w.claim(f"Rainy seasons compared: Khon Kaen May to October (6 months); Vientiane May to September "
                      f"(5 months) {SOURCE}.", [w.season(KK), w.season(VT)], [KK, VT, "helios:rainy_season"], [KK, VT])
    w.checked()
    w.runner().debate_branch(w.store, W, B, claim_ids=[rain, heat, seasons], run_id=RUN, author=AUTHOR)
    state = w.store.state(W, B)
    assert state.claims[rain].statement.endswith(
        "The gap, about 150 mm (12% of the smaller value), is small for model estimates at single points and may "
        "not hold for area averages or another data set.")
    assert state.claims[heat].statement.endswith(
        "A difference of 0.6 °C is small for model estimates at single points and may not hold for area averages or "
        "another data set.")
    assert state.claims[seasons].statement.endswith(
        "The comparison depends on the 100 mm threshold: with 120 mm both run May to September; with 80 mm Khon "
        "Kaen's runs April to October (7 months) and Vientiane's runs May to October (6 months).")
    for cid in (rain, heat, seasons):
        assert [d.verdict for d in state.debate_history(cid)] == ["contested", "accepted"]
        assert state.verification(cid).verdict == "verified"


def test_literature_records_that_miss_the_place_are_refined_not_dropped():
    w = World()
    ev = w.search(VT, "drought adaptation rice farmers Vientiane")
    work = w.structured[ev]["works"][0]
    claim = w.claim(f"“{work['title']}” by {work['authors'][0]} and others ({work['year']}) has been cited "
                    f"{work['cited_by_count']} times according to OpenAlex.", [ev], [VT, f"openalex:{work['id']}"], [VT])
    w.checked()
    first, final, refined, _ = refine(w, claim)
    assert (first.verdict, final.verdict) == ("contested", "accepted")
    assert refined.statement.endswith("Its title does not name Vientiane, so it is a search match, not a study known to "
                                      "be about Vientiane.")
    assert refined.evidence == [ev]


def test_refinement_is_skipped_when_switched_off_or_when_no_rule_applies():
    w = World()
    ev = w.normals(KK)
    bare = w.claim("Khon Kaen gets about 1,366 mm of rain a year.", [ev], [KK, "cf:precipitation_flux"], [KK], POINTS[KK])
    w.checked()
    records, _ = w.runner(refine=False).debate_branch(w.store, W, B, claim_ids=[bare], run_id=RUN, author=AUTHOR)
    assert [r.verdict for r in records] == ["contested"] and w.store.state(W, B).claims[bare].version == 1


def test_a_refinement_whose_citations_fail_is_not_kept(monkeypatch):
    from helios_debate import rules

    w = World()
    bare = w.claim("Khon Kaen gets about 1,366 mm of rain a year.", [w.normals(KK)], [KK, "cf:precipitation_flux"],
                   [KK], POINTS[KK])
    w.checked()
    monkeypatch.setitem(rules.REFINEMENTS, "one_point_not_area",
                        lambda v: rules.Refinement("Gauges in the province average 1,111 mm."))
    monkeypatch.setitem(rules.REFINEMENTS, "model_estimates_not_measurements", lambda v: None)
    records, _ = w.runner().debate_branch(w.store, W, B, claim_ids=[bare], run_id=RUN, author=AUTHOR)
    assert [r.verdict for r in records] == ["contested"] and records[0].refinement is None
    assert "not kept: its citation check was partial" in records[0].notes[0]
    assert w.store.state(W, B).claims[bare].version == 1


@pytest.mark.parametrize("statement", ["", "   "])
def test_empty_model_statements_are_ignored(statement):
    w = World()
    claim = w.claim(f"Long-term mean annual precipitation at the representative point of Khon Kaen is about 1,366 mm "
                    f"{SOURCE}.", [w.normals(KK)], [KK, "cf:precipitation_flux"], [KK], POINTS[KK])
    state = w.checked()
    adapter = ScriptedDebater({"arguments": [{"kind": "attack", "attack_type": "scope_overreach", "statement": statement,
                                              "evidence": []}]})
    budget = BudgetLedger(w.ledger)
    router = ModelRouter(ledger=w.ledger, payloads=w.payloads, budget=budget, adapters={"fake": adapter},
                         prices={"fake-opus": PRICES["claude-opus-5-5"]})
    record = w.runner(router=router, model=ModelBinding("fake", "fake-opus")).debate(
        state, claim, run_id=RUN, budget_node=budget.allocate(None, "run", "1.00", run_id=RUN))
    assert record.verdict == "accepted" and all(a.rule is not None for a in record.arguments)


def _check(verdict):
    return VerificationRecord(id="vrf_1", claim_id="clm_1", claim_version=1, verdict=verdict, method="rules",
                              verifier="test", reason="test")


def _arg(aid, kind="support", statement=None, **kw):
    return Argument(id=aid, claim_id="clm_1", claim_version=1, kind=kind, statement=statement or aid, author="test", **kw)


STRONG = {"kind": "attack", "attack_type": "evidence_quality", "rule": "small_gap", "citation": "verified"}
CAVEAT = {"kind": "attack", "attack_type": "evidence_quality", "rule": "model_estimates_not_measurements",
          "statement": "These figures are model estimates (NASA POWER climatology (MERRA-2)), not measurements from rain "
                       "gauges or weather stations, so local records may differ."}
WEAK = {"kind": "attack", "attack_type": "external_validity", "citation": "unverifiable",
        "statement": "The west of the province is drier."}
REPEAT = {"kind": "attack", "attack_type": "evidence_quality", "citation": "unverifiable",
          "statement": "These are model estimates, not station measurements."}


def _answer(aid, target):
    return _arg(aid, round=2, responds_to=target, response="concession")


@pytest.mark.parametrize("citation, arguments, verdict, open_ids, notes", [
    ("verified", [_arg("s")], "accepted", [], 0),
    ("verified", [_arg("a", **STRONG)], "contested", ["a"], 0),
    ("verified", [_arg("a", **STRONG), _answer("c", "a")], "accepted", [], 0),
    ("verified", [_arg("a", **CAVEAT)], "contested", ["a"], 0),
    ("verified", [_arg("w", **WEAK)], "accepted", [], 1),
    ("verified", [_arg("a", **CAVEAT), _answer("c", "a"), _arg("m", **REPEAT)], "accepted", [], 1),
    ("verified", [_arg("a", **CAVEAT), _arg("m", **REPEAT)], "contested", ["a"], 1),
    ("verified", [_arg("d", kind="attack", attack_type="contrary_evidence", citation="verified")], "needs_review",
     ["d"], 0),
    ("verified", [_arg("d", kind="attack", attack_type="contrary_evidence", citation="unverifiable")], "accepted",
     [], 1),
    ("verified", [_arg("a", **STRONG, dismissed=True)], "accepted", [], 1),
    ("partial", [_arg("s")], "needs_review", [], 0),
])
def test_the_verdict_rules(citation, arguments, verdict, open_ids, notes):
    outcome = decide(_check(citation), assess(arguments))
    assert (outcome.verdict, outcome.open_attacks, len(outcome.notes)) == (verdict, open_ids, notes) and outcome.reason


def test_strengths_are_set_on_the_attacks():
    weighed = {a.id: a.strength for a in assess([_arg("a", **CAVEAT), _answer("c", "a"), _arg("m", **REPEAT),
                                                 _arg("x", **STRONG), _arg("w", **WEAK)])}
    assert weighed == {"a": "caveat", "c": None, "m": "redundant", "x": "strong", "w": "weak"}


def test_weak_attacks_can_be_made_to_contest():
    config = DebateConfig(weak_attacks_contest=True)
    outcome = decide(_check("verified"), assess([_arg("w", **WEAK)], config), config)
    assert outcome.verdict == "contested" and outcome.open_attacks == ["w"]


def test_the_config_lives_in_one_place_and_is_recorded(tmp_path):
    path = tmp_path / "debate.toml"
    path.write_text("[debate]\nseason_band = 0.02\nrefine = false\n")
    config = DebateConfig.load(path)
    assert (config.season_band, config.refine, config.rain_gap) == (0.02, False, 0.15)
    assert config.hash() != DebateConfig().hash()
    (tmp_path / "bad.json").write_text('{"season_bnad": 0.1}')
    with pytest.raises(ValueError, match="unknown debate settings: season_bnad"):
        DebateConfig.load(tmp_path / "bad.json")
    with pytest.raises(ValueError, match="between 0 and 1"):
        DebateConfig(rain_gap=1.5)

    w = World()
    w.normals(KK)
    claim = w.claim(f"At the representative point of Khon Kaen, the rainy season runs from May to October {SOURCE}.",
                    [w.season(KK)], [KK, "helios:rainy_season"], [KK], POINTS[KK])
    state = w.checked()
    assert w.runner().debate(state, claim).verdict == "contested"
    narrow = w.runner(config=config).debate(state, claim, run_id=RUN)
    assert narrow.verdict == "accepted" and narrow.config_hash == config.hash()
    closed = [e for e in w.ledger.events(RUN) if e.type == "debate.closed"][-1]
    stored = json.loads(w.payloads.get(next(i.hash for i in closed.inputs if i.role == "debate_config")))
    assert stored["debate_config"]["season_band"] == 0.02 and closed.activity["config_hash"] == config.hash()


def test_the_example_config_file_matches_the_defaults():
    example = Path(__file__).resolve().parents[1] / "debate-config.example.toml"
    assert DebateConfig.load(example) == DebateConfig()
