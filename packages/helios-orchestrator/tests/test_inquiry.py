import json
import re
import os
import shutil
import subprocess
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

from helios_climate import PowerClient
from helios_climate import build_server as build_climate_server
from helios_gateway import GrantSigner, McpGateway, ServerConfig
from helios_geo import build_server as build_geo_server
from helios_models import PRICES, BudgetLedger, ModelBinding, ModelResponse, ModelRouter, TokenUsage
from helios_orchestrator import InquirySpec, run_inquiry
from helios_prov import InMemoryLedger, InMemoryPayloadStore
from helios_scholarly import OpenAlexClient, fixture_name
from helios_scholarly import build_server as build_scholarly_server
from helios_scholarly.openalex import WORK_FIELDS
from helios_world import WorldStore, build_world_server

REPO = Path(__file__).resolve().parents[3]
FIXTURES = REPO / "servers/climate/tests/fixtures"
SCHOLARLY_FIXTURES = REPO / "servers/scholarly/tests/fixtures"
STATS_FIXTURES = REPO / "servers/stats/tests/fixtures"
# Every workspace source directory, so the CLI child process also imports when nothing is installed (the Docker image).
SRC_DIRS = sorted((*REPO.glob("packages/*/src"), *REPO.glob("servers/*/src")))
LITERATURE_Q = "What does research say about drought adaptation by rice farmers in Khon Kaen?"


class CitingAdapter:
    provider = "fake"

    def __init__(self, cite_unknown: bool = False):
        self.cite_unknown = cite_unknown

    def complete(self, binding, request):
        facts = json.loads(request.messages[0]["content"])
        cited = "clm_" + "Z" * 26 if self.cite_unknown else facts["claims"][0]["id"]
        text = f"Most rain falls in the wet season. [{cited}]"
        return ModelResponse(text=text, model=binding.model, stop_reason="end_turn",
                             usage=TokenUsage(input_tokens=800, output_tokens=120), raw={"text": text})


def setup(adapter=None, scholarly=False, climate_fixtures=FIXTURES):
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    store = WorldStore.sqlite(":memory:", ledger=ledger, payloads=payloads)
    gateway = McpGateway(ledger=ledger, payloads=payloads, signer=GrantSigner(b"i" * 32))
    gateway.add_server(ServerConfig(alias="geo", transport="inprocess", handler=build_geo_server().handle))
    gateway.add_server(ServerConfig(alias="climate", transport="inprocess",
                                    handler=build_climate_server(PowerClient(fixtures_dir=climate_fixtures)).handle))
    if scholarly:
        openalex = OpenAlexClient(fixtures_dir=SCHOLARLY_FIXTURES if scholarly is True else scholarly)
        gateway.add_server(ServerConfig(alias="scholarly", transport="inprocess",
                                        handler=build_scholarly_server(openalex).handle))
    gateway.add_server(ServerConfig(alias="world", transport="inprocess", handler=build_world_server(store).handle))
    budget = BudgetLedger(ledger)
    router = model = None
    if adapter is not None:
        router = ModelRouter(ledger=ledger, payloads=payloads, budget=budget, adapters={"fake": adapter},
                             prices={"fake-opus": PRICES["claude-opus-5-5"]})
        model = ModelBinding("fake", "fake-opus")
    return dict(ledger=ledger, payloads=payloads, gateway=gateway, world_store=store, budget=budget,
                router=router, model=model)


def test_rainy_season_inquiry_end_to_end():
    ctx = setup()
    spec = InquirySpec(question="When is the rainy season in Khon Kaen?", deliverables=["context_brief", "claims_table"])
    r = run_inquiry(spec, **ctx)
    assert r.ok, r.errors
    assert [p["admin_area_id"] for p in r.places] == ["iso3166-2:TH-40"]
    assert [(o.id, o.kind, o.status) for o in r.questions] == [
        ("RQ1", "location", "answered"), ("RQ2", "climate_normals", "answered"),
        ("RQ3", "rainfall_seasonality", "answered")]
    assert len(r.claims) == 4 and r.gaps == []

    store, ledger, payloads = ctx["world_store"], ctx["ledger"], ctx["payloads"]
    assert len(store.log("helios-demo", r.branch)) == 5
    assert all(c["verification"] == "verified" for c in r.claims)
    assert r.verification["verified"] == 4
    assert store.resolve("helios-demo", "main") == r.base_commit
    assert r.claims_uri.endswith(f"@{r.head_commit.split(':')[1]}/claims")

    brief = r.deliverables["context_brief"]
    assert all(c["id"] in brief for c in r.claims)
    assert "from May to October" in brief and "NASA Langley Research Center" in brief

    table = json.loads(r.deliverables["claims_table"])
    events = {e.id: e for e in ledger.events(r.run_id)}
    for row in table["claims"]:
        for ev in row["evidence"]:
            assert payloads.verify(ev["source"]["uri"].removeprefix("payload:"))
            assert events[ev["source"]["prov_event_id"]].type == "tool.call"

    counts = Counter(e.type for e in ledger.events(r.run_id))
    assert counts == {"capability.discovered": 3, "policy.decision": 2, "tool.call": 4, "commit.created": 5,
                      "branch.forked": 1, "plan.compiled": 1, "evidence.verified": 4, "resource.read": 1,
                      "deliverable.rendered": 2}
    assert "## Citation check" in brief and "4 claims checked by the citation verifier (rules-v1): 4 verified." in brief
    assert all(row["verification"]["verdict"] == "verified" for row in table["claims"])
    assert r.chain_ok and r.world_ok and r.total_usd == Decimal("0")


def test_two_places_get_a_comparison_and_gaps_are_recorded():
    ctx = setup()
    r = run_inquiry(InquirySpec(question="Compare the rainy seasons and flood risk in Khon Kaen and Vientiane."), **ctx)
    assert r.ok
    assert [p["name"] for p in r.places] == ["Khon Kaen", "Vientiane"]
    assert [o.status for o in r.questions] == ["answered"] * 4
    assert [len(o.claims) for o in r.questions] == [2, 4, 2, 3]
    assert r.verification["verified"] == 11
    assert [g["topic"] for g in r.gaps] == ["flooding"]
    gap_events = [e for e in ctx["ledger"].events(r.run_id) if e.type == "capability.gap"]
    assert [e.activity["source"] for e in gap_events] == ["planner"]
    brief = r.deliverables["context_brief"]
    assert "## Not covered yet" in brief and "Rainy seasons compared" in brief


def test_thai_question_with_a_model_written_brief():
    ctx = setup(adapter=CitingAdapter())
    r = run_inquiry(InquirySpec(question="ฝนตกช่วงไหนที่ขอนแก่น"), **ctx)
    assert r.ok and r.places[0]["admin_area_id"] == "iso3166-2:TH-40"
    assert "rainfall_seasonality" in [o.kind for o in r.questions]
    assert r.brief_renderer == "model:fake-opus"
    assert r.model_calls == 1 and r.model_usd == Decimal("0.005600")
    assert r.total_usd == r.model_usd and r.budget_remaining_usd == Decimal("0.994400")


def test_a_brief_citing_unknown_claims_is_rejected():
    ctx = setup(adapter=CitingAdapter(cite_unknown=True))
    r = run_inquiry(InquirySpec(question="When is the rainy season in Khon Kaen?"), **ctx)
    assert r.brief_renderer == "template-v1"
    assert "The model-written brief was not used: it cited unknown claim ids" in r.deliverables["context_brief"]


def test_unknown_places_stop_before_the_world_is_touched():
    ctx = setup()
    r = run_inquiry(InquirySpec(question="When is the rainy season in Atlantis?"), **ctx)
    assert r.status == "no_places" and r.branch is None and r.chain_ok
    assert not ctx["world_store"].has_world("helios-demo")


def test_tool_failures_become_recorded_gaps(tmp_path):
    # The recorded set covers Bangkok. Remove that one file so a missing response is still a gap.
    climate = tmp_path / "climate"
    shutil.copytree(FIXTURES, climate)
    (climate / "climatology_13.7563_100.5018.json").unlink()
    ctx = setup(climate_fixtures=climate)
    r = run_inquiry(InquirySpec(question="What is the climate like?", geography=["Bangkok"]), **ctx)
    assert r.status == "completed" and r.chain_ok and r.world_ok
    assert [(o.kind, o.status) for o in r.questions] == [("location", "answered"), ("climate_normals", "failed")]
    gap_events = [e for e in ctx["ledger"].events(r.run_id) if e.type == "capability.gap"]
    assert [e.activity["topic"] for e in gap_events] == ["tool:monthly_climatology"]
    assert "offline mode" in r.questions[1].notes[0]


def test_a_literature_question_cites_openalex_records_and_verifies_them():
    ctx = setup(scholarly=True)
    r = run_inquiry(InquirySpec(question=LITERATURE_Q, deliverables=["context_brief", "claims_table"]), **ctx)
    assert r.ok, r.errors
    assert [(o.kind, o.status) for o in r.questions] == [
        ("location", "answered"), ("climate_normals", "answered"), ("rainfall_seasonality", "answered"),
        ("literature", "answered")]
    assert r.gaps == [] and r.planner == "rules-v2"
    rows = {c["id"]: c for c in r.claims}
    literature = [rows[cid]["statement"] for cid in r.questions[3].claims]
    assert literature[0] == "A search of OpenAlex for “drought adaptation rice farmers Khon Kaen” matched 531 works."
    assert len(literature) == 4 and "(doi:10.24259/fs.v9i2.43675)" in literature[2]
    assert r.verification["verified"] == len(r.claims) == 8

    table = json.loads(r.deliverables["claims_table"])
    cited = [row for row in table["claims"] if row["rq_id"] == "RQ4"]
    assert {row["evidence"][0]["source"]["publisher"] for row in cited} == {"OpenAlex"}
    assert all("a matching work may not be about this place" in row["scope"]["notes"] for row in cited)
    brief = r.deliverables["context_brief"]
    assert "released under CC0 1.0" in brief and "a matching work may not be about the place" in brief

    events = ctx["ledger"].events(r.run_id)
    counts = Counter(e.type for e in events)
    assert counts["capability.discovered"] == 4 and counts["tool.call"] == 5 and counts["commit.created"] == 6
    search = next(e for e in events if e.type == "tool.call" and e.activity["tool_ref"].endswith("#search_works"))
    assert search.activity["cost_basis"] == "reported" and search.cost.usd == Decimal("0")
    charge = next(e for e in events if e.type == "budget.charge" and e.activity["cause_event_id"] == search.id)
    assert (charge.activity["reserved_usd"], charge.activity["actual_usd"]) == ("0.001", "0")
    assert r.tool_usd == Decimal("0") and r.budget_remaining_usd == Decimal("1.00")


def test_a_thin_search_is_widened_to_the_country(tmp_path):
    for f in SCHOLARLY_FIXTURES.glob("*.json"):
        shutil.copy(f, tmp_path)
    narrow = tmp_path / fixture_name("/works", {"search": "drought adaptation rice farmers Khon Kaen", "per-page": "5",
                                                "select": WORK_FIELDS})
    doc = json.loads(narrow.read_text(encoding="utf-8"))
    doc["response"]["results"], doc["response"]["meta"]["count"] = doc["response"]["results"][:1], 1
    narrow.write_text(json.dumps(doc), encoding="utf-8")

    ctx = setup(scholarly=tmp_path)
    r = run_inquiry(InquirySpec(question=LITERATURE_Q), **ctx)
    assert r.ok and r.questions[3].status == "answered"
    statements = [{c["id"]: c for c in r.claims}[cid]["statement"] for cid in r.questions[3].claims]
    assert statements[0] == "A search of OpenAlex for “drought adaptation rice farmers Khon Kaen” matched 1 work."
    assert statements[1].startswith("“Impact assessment of climate change on rice production in Khon Kaen province")
    assert statements[2] == "A search of OpenAlex for “drought adaptation rice farmers Thailand” matched 12,147 works."
    assert len(statements) == 5
    assert r.verification["verified"] == len(r.claims)
    searches = [e for e in ctx["ledger"].events(r.run_id)
                if e.type == "tool.call" and e.activity["tool_ref"].endswith("#search_works")]
    assert len(searches) == 2


def test_debate_contests_the_fragile_comparisons_and_accepts_the_qualified_normals():
    ctx = setup()
    r = run_inquiry(InquirySpec(question="Compare the rainy seasons and flood risk in Khon Kaen and Vientiane.",
                                deliverables=["context_brief", "claims_table"]), debate="material", refine=False, **ctx)
    assert r.ok, r.errors
    assert r.debate == {"accepted": 4, "contested": 5, "needs_review": 0, "not_debated": 2,
                        "refined": 0}
    by_rq = {}
    for c in r.claims:
        by_rq.setdefault(c["rq_id"], []).append(c["debate"])
    assert by_rq == {"RQ1": [None, None], "RQ2": ["accepted"] * 4, "RQ3": ["contested"] * 2, "RQ4": ["contested"] * 3}
    assert r.new_commits == 6

    brief = r.deliverables["context_brief"]
    assert "## Debate" in brief and "9 claims debated (helios-debate/rules-v2): 4 accepted, 5 contested." in brief
    assert "October has 102.3 mm and April has 81.0 mm" in brief and "differ by only 0.6 °C" in brief
    assert brief.count(" · contested]") == 5
    table = {row["id"]: row for row in json.loads(r.deliverables["claims_table"])["claims"]}
    debated = [row["debate"] for row in table.values() if row["debate"]]
    assert len(debated) == 9 and all(d["citation_verdict"] == "verified" for d in debated)
    assert all(not a["dismissed"] for d in debated for a in d["arguments"])

    events = ctx["ledger"].events(r.run_id)
    counts = Counter(e.type for e in events)
    assert counts["debate.closed"] == 9 and not counts["argument.added"] and not counts["debate.round"]
    assert counts["commit.created"] == 7 and r.chain_ok and r.world_ok
    closed = {e.activity["claim_id"]: e for e in events if e.type == "debate.closed"}
    for claim_id, record in ((row["id"], row["debate"]) for row in table.values() if row["debate"]):
        event = closed[claim_id]
        stored = json.loads(ctx["payloads"].get(event.outputs[0].hash))
        assert stored == record and event.outputs[0].role == "debate"
        assert event.activity["summary"].startswith(f"{claim_id} v1 {record['verdict']}: ")
    rain = next(row for row in table.values() if row["rq_id"] == "RQ2" and "precipitation" in row["statement"])
    assert {a["rule"] for a in rain["debate"]["arguments"]} == {
        "citations_check_out", "long_record", "model_estimates_not_measurements", "one_point_not_area",
        "answer:model_estimates_not_measurements", "answer:one_point_not_area"}


def test_contested_claims_are_refined_and_the_brief_says_what_changed():
    ctx = setup()
    r = run_inquiry(InquirySpec(question="Compare the rainy seasons and flood risk in Khon Kaen and Vientiane.",
                                deliverables=["context_brief", "claims_table"]), debate="material", **ctx)
    assert r.ok, r.errors
    assert r.debate == {"accepted": 9, "contested": 0, "needs_review": 0, "not_debated": 2, "refined": 5}
    table = {row["id"]: row for row in json.loads(r.deliverables["claims_table"])["claims"]}
    refined = [row for row in table.values() if len(row["versions"]) == 2]
    assert len(refined) == 5 and {row["rq_id"] for row in refined} == {"RQ3", "RQ4"}
    for row in refined:
        first, final = row["debates"]
        assert (first["verdict"], final["verdict"]) == ("contested", "accepted")
        assert first["refinement"] == f"{row['id']}@2" and row["statement"].startswith(row["versions"][0]["statement"])
        assert row["verification"]["verdict"] == "verified" and row["verification"]["claim_version"] == 2
    season = next(row for row in refined if row["rq_id"] == "RQ3" and "Khon Kaen" in row["statement"][:60])
    assert season["statement"].endswith("with 120 mm the season would run May to September, and with 80 mm April to "
                                        "October.")
    brief = r.deliverables["context_brief"]
    assert "9 claims debated (helios-debate/rules-v2): 9 accepted; 5 of them were refined first." in brief
    assert brief.count("- **refined** · ") == 5 and brief.count(" · accepted · refined]") == 5
    assert r.new_commits == 6 and r.chain_ok and r.world_ok


def test_debate_all_also_challenges_the_locations_and_off_leaves_no_trace():
    ctx = setup()
    r = run_inquiry(InquirySpec(question="When is the rainy season in Khon Kaen?"), debate="all", **ctx)
    assert r.debate == {"accepted": 4, "contested": 0, "needs_review": 0, "not_debated": 0, "refined": 1}
    location = next(c for c in r.claims if c["rq_id"] == "RQ1")
    assert location["debate"] == "accepted"
    quiet = setup()
    off = run_inquiry(InquirySpec(question="When is the rainy season in Khon Kaen?"), **quiet)
    assert off.debate_mode == "off" and off.debate["not_debated"] == 4
    assert not [e for e in quiet["ledger"].events(off.run_id) if e.type.startswith(("argument.", "debate."))]
    assert "## Debate" not in off.deliverables["context_brief"]


def test_literature_without_a_scholarly_server_is_a_recorded_gap():
    ctx = setup()
    r = run_inquiry(InquirySpec(question=LITERATURE_Q), **ctx)
    assert r.ok and "literature" not in [o.kind for o in r.questions]
    assert [g["topic"] for g in r.gaps] == ["literature"]
    assert "## Not covered yet" in r.deliverables["context_brief"]


def test_cli_inquiry_and_audits(tmp_path):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, SRC_DIRS)),
          "HELIOS_STATS_FIXTURES": str(STATS_FIXTURES)}
    db, pdir = f"sqlite:///{tmp_path / 'helios.sqlite'}", str(tmp_path / "payloads")
    run = subprocess.run(
        [sys.executable, "-m", "helios_orchestrator", "inquiry", "When is the rainy season in Khon Kaen?",
         "--climate-fixtures", str(FIXTURES), "--db", db, "--payloads", pdir,
         "--deliverable", "context_brief", "--deliverable", "claims_table", "--json"],
        capture_output=True, text=True, env=env, timeout=120,
    )
    assert run.returncode == 0, run.stderr
    result = json.loads(run.stdout)
    assert result["status"] == "completed" and len(result["claims"]) == 4
    assert not any(str(g.get("topic", "")).startswith("server:") for g in result["gaps"])

    def cli(*args):
        return subprocess.run([sys.executable, "-m", *args], capture_output=True, text=True, env=env, timeout=60)

    world = cli("helios_world", "--db", db, "verify", "helios-demo", "--ref", result["branch"])
    assert world.returncode == 0 and "5 commits, 4 claims" in world.stdout, world.stderr
    prov = cli("helios_prov", "verify", result["run_id"], "--db", db, "--payloads", pdir)
    assert prov.returncode == 0, prov.stderr
    shown = cli("helios_world", "--db", db, "show", "helios-demo", "--ref", result["branch"])
    assert "4 claims" in shown.stdout


def test_cli_literature_inquiry_offline(tmp_path):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, SRC_DIRS)),
          "HELIOS_STATS_FIXTURES": str(STATS_FIXTURES)}
    db, pdir = f"sqlite:///{tmp_path / 'helios.sqlite'}", str(tmp_path / "payloads")
    run = subprocess.run(
        [sys.executable, "-m", "helios_orchestrator", "inquiry", LITERATURE_Q, "--climate-fixtures", str(FIXTURES),
         "--scholarly-fixtures", str(SCHOLARLY_FIXTURES), "--db", db, "--payloads", pdir, "--json"],
        capture_output=True, text=True, env=env, timeout=120,
    )
    assert run.returncode == 0, run.stderr
    result = json.loads(run.stdout)
    assert result["status"] == "completed" and len(result["claims"]) == 8
    assert result["verification"]["verified"] == 8 and result["questions"][3]["kind"] == "literature"
    prov = subprocess.run([sys.executable, "-m", "helios_prov", "verify", result["run_id"], "--db", db, "--payloads", pdir],
                          capture_output=True, text=True, env=env, timeout=60)
    assert prov.returncode == 0, prov.stderr


def test_cli_debate_offline(tmp_path):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, SRC_DIRS)),
          "HELIOS_STATS_FIXTURES": str(STATS_FIXTURES)}
    db, pdir = f"sqlite:///{tmp_path / 'helios.sqlite'}", str(tmp_path / "payloads")
    run = subprocess.run(
        [sys.executable, "-m", "helios_orchestrator", "inquiry", "Compare the rainy seasons in Khon Kaen and Vientiane.",
         "--debate", "--climate-fixtures", str(FIXTURES), "--no-scholarly", "--db", db, "--payloads", pdir],
        capture_output=True, text=True, env=env, timeout=120,
    )
    assert run.returncode == 0, run.stderr
    assert "Debate        9 debated (material) · 9 accepted · 0 contested · 0 needs review · 5 refined first" in run.stdout
    assert "(3 verified · 3 accepted · 3 refined)" in run.stdout and "## Debate" in run.stdout
    run_id = run.stdout.split("run ", 1)[1].split()[0]
    shown = subprocess.run([sys.executable, "-m", "helios_world", "--db", db, "show", "helios-demo", "--ref", f"runs/{run_id}"],
                           capture_output=True, text=True, env=env, timeout=60)
    assert shown.stdout.count("debate: accepted") == 9 and shown.stdout.count(" v2 [proposed] ") == 5
    assert shown.stdout.count("refined from v1 after dbt_") == 5
    detail = subprocess.run([sys.executable, "-m", "helios_world", "--db", db, "show", "helios-demo", "--ref",
                             f"runs/{run_id}", "--debates"], capture_output=True, text=True, env=env, timeout=60)
    assert detail.stdout.count("      debate dbt_") == 14 and detail.stdout.count("→ refined into v2") == 5
    assert "attack · evidence_quality [verified" in detail.stdout and "concession of arg_" in detail.stdout
    prov = subprocess.run([sys.executable, "-m", "helios_prov", "verify", run_id, "--db", db, "--payloads", pdir],
                          capture_output=True, text=True, env=env, timeout=60)
    assert prov.returncode == 0, prov.stderr
    debates = subprocess.run([sys.executable, "-m", "helios_prov", "show", run_id, "--db", db, "--type", "debate."],
                             capture_output=True, text=True, env=env, timeout=60).stdout.splitlines()
    assert len(debates) == 14 and all("debate.closed" in line for line in debates)
    assert sum("; refined into v2" in line for line in debates) == 5
    assert sum(" v2 accepted: " in line and "; refines v1 after dbt_" in line for line in debates) == 5


def test_cli_debate_config_file_changes_the_thresholds(tmp_path):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, SRC_DIRS)),
          "HELIOS_STATS_FIXTURES": str(STATS_FIXTURES)}
    config = tmp_path / "debate.toml"
    config.write_text("[debate]\nseason_band = 0.02  # only months within 2% of the cut-off count as fragile\n")
    db, pdir = f"sqlite:///{tmp_path / 'helios.sqlite'}", str(tmp_path / "payloads")
    run = subprocess.run(
        [sys.executable, "-m", "helios_orchestrator", "inquiry", "When is the rainy season in Khon Kaen?", "--debate",
         "--debate-config", str(config), "--climate-fixtures", str(FIXTURES), "--no-scholarly", "--db", db,
         "--payloads", pdir, "--json"],
        capture_output=True, text=True, env=env, timeout=120,
    )
    assert run.returncode == 0, run.stderr
    result = json.loads(run.stdout)
    assert result["debate"] == {"accepted": 3, "contested": 0, "needs_review": 0, "not_debated": 1, "refined": 0}


def test_a_thai_brief_comes_from_the_same_claims_and_leaves_the_world_alone():
    plain, thai = setup(), setup()
    question = InquirySpec(question="When is the rainy season in Khon Kaen?", deliverables=["context_brief", "claims_table"])
    english = run_inquiry(question, **plain)
    localized = run_inquiry(question, locale="th-TH", **thai)
    assert sorted(c["statement"] for c in english.claims) == sorted(c["statement"] for c in localized.claims)
    assert set(localized.deliverables) == {"context_brief", "claims_table", "context_brief@th-TH"}
    def masked(text):
        return re.sub(r"[0-9a-f]{12,64}", "H", re.sub(r"\b(inq|run|clm)_[0-9A-Z]{26}", r"\1_X", text))

    assert masked(localized.deliverables["context_brief"]) == masked(english.deliverables["context_brief"])
    brief = localized.deliverables["context_brief@th-TH"]
    assert "## ข้อค้นพบ" in brief and all(f"[{c['id']} · ตรวจสอบแล้ว" in brief for c in localized.claims)
    assert localized.locale == "th-TH" and localized.localization["status"] == "localized"
    assert localized.localization["kept"] == 0 and localized.localization["template"] == 4
    events = thai["ledger"].events(localized.run_id)
    assert [e.activity["stage"] for e in events if e.type == "l10n.stage"] == ["generate", "check"]
    assert [e.activity["deliverable"] for e in events if e.type == "deliverable.rendered"] == [
        "context_brief", "claims_table", "context_brief@th-TH"]
    assert localized.chain_ok and localized.world_ok and english.locale is None and english.localization is None


def test_cli_thai_brief_for_farmers_offline(tmp_path):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, SRC_DIRS)),
          "HELIOS_STATS_FIXTURES": str(STATS_FIXTURES)}
    db, pdir = f"sqlite:///{tmp_path / 'helios.sqlite'}", str(tmp_path / "payloads")
    common = ["--climate-fixtures", str(FIXTURES), "--no-scholarly", "--db", db, "--payloads", pdir]
    run = subprocess.run(
        [sys.executable, "-m", "helios_orchestrator", "inquiry", "When is the rainy season in Khon Kaen?", "--debate",
         "--locale", "th-TH", "--audience", "farmer", *common],
        capture_output=True, text=True, env=env, timeout=120,
    )
    assert run.returncode == 0, run.stderr
    assert ("Localized     th-TH (farmer) · 5 of 5 sentences from templates, 0 by model, 0 kept in English · "
            "5 checked, 0 failed · localized") in run.stdout
    assert "──── context_brief@th-TH" in run.stdout and "──── context_brief ─" not in run.stdout
    assert "## ข้อค้นพบ" in run.stdout and "หรือคิดเป็นน้ำฝนราว 2,186 ลูกบาศก์เมตรต่อไร่" in run.stdout
    run_id = run.stdout.split("run ", 1)[1].split()[0]
    stages = subprocess.run([sys.executable, "-m", "helios_prov", "show", run_id, "--db", db, "--type", "l10n."],
                            capture_output=True, text=True, env=env, timeout=60).stdout.splitlines()
    assert len(stages) == 2 and "th-TH: 5 of 5 sentences from templates (farmer)" in stages[0]
    assert "5 checked, 0 failed" in stages[1]
    prov = subprocess.run([sys.executable, "-m", "helios_prov", "verify", run_id, "--db", db, "--payloads", pdir],
                          capture_output=True, text=True, env=env, timeout=60)
    assert prov.returncode == 0, prov.stderr
    unknown = subprocess.run([sys.executable, "-m", "helios_orchestrator", "inquiry", "Rain in Khon Kaen?", "--locale",
                              "xx-XX", *common], capture_output=True, text=True, env=env, timeout=60)
    assert unknown.returncode == 2 and "unknown locale 'xx-XX'; available: en, th-TH" in unknown.stderr


def test_a_population_question_cites_the_world_bank_country_total():
    from helios_stats import WorldBankClient
    from helios_stats import build_server as build_stats

    ctx = setup()
    ctx["gateway"].add_server(ServerConfig(
        alias="stats", transport="inprocess",
        handler=build_stats(WorldBankClient(fixtures_dir=STATS_FIXTURES)).handle))
    r = run_inquiry(InquirySpec(question="What is the population of Khon Kaen?"), locale="th-TH", debate="material", **ctx)
    assert r.ok, r.errors
    pop = next(o for o in r.questions if o.kind == "population")
    assert pop.status == "answered" and pop.id == "RQ3"
    statement = "The recorded population of Thailand, the country of Khon Kaen, was 71,619,863 in 2025 (World Bank indicator SP.POP.TOTL)."
    claim = next(c for c in r.claims if c["rq_id"] == pop.id)
    assert claim["statement"] == statement and claim["verification"] == "verified" and claim["debate"] == "accepted"
    assert r.verification["verified"] == len(r.claims)
    assert r.verification["partial"] == r.verification["unsupported"] == r.verification["unverifiable"] == 0
    brief = r.deliverables["context_brief"]
    assert statement in brief and "CC BY 4.0" in brief and "not for a province or other administrative area" in brief
    thai = r.deliverables["context_brief@th-TH"]
    assert "ประชากรที่บันทึกไว้ของไทย ซึ่งเป็นประเทศของขอนแก่น คือ 71,619,863 คน ในปี 2025" in thai
    assert statement not in thai
    assert r.localization["kept"] == 0 and r.localization["template"] == len(r.claims)


def test_a_yield_question_cites_the_country_cereal_yield_not_the_province():
    from helios_stats import WorldBankClient
    from helios_stats import build_server as build_stats

    ctx = setup()
    ctx["gateway"].add_server(ServerConfig(
        alias="stats", transport="inprocess",
        handler=build_stats(WorldBankClient(fixtures_dir=STATS_FIXTURES)).handle))
    r = run_inquiry(InquirySpec(question="What are rice yields in Khon Kaen?"), locale="th-TH", debate="material", **ctx)
    assert r.ok, r.errors
    asked = next(o for o in r.questions if o.kind == "cereal_yield")
    assert asked.status == "answered"
    statement = ("The recorded cereal yield of Thailand, the country of Khon Kaen, was 3,084.8 kg per hectare in 2024 "
                 "(World Bank indicator AG.YLD.CREL.KG), for the whole country and not for one crop in the "
                 "administrative area.")
    claim = next(c for c in r.claims if c["rq_id"] == asked.id)
    assert claim["statement"] == statement and claim["verification"] == "verified" and claim["debate"] == "accepted"
    assert [g["topic"] for g in r.gaps] == []
    thai = r.deliverables["context_brief@th-TH"]
    assert "3,084.8" in thai and "2024" in thai and "ขอนแก่น" in thai and statement not in thai
    assert r.localization["kept"] == 0 and r.localization["template"] == len(r.claims)


def test_cli_rejects_a_malformed_run_id():
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, SRC_DIRS)),
          "HELIOS_STATS_FIXTURES": str(STATS_FIXTURES)}
    run = subprocess.run([sys.executable, "-m", "helios_orchestrator", "inquiry", "Rain in Khon Kaen?", "--run-id",
                          "run_1; rm -rf", "--db", "memory://"], capture_output=True, text=True, env=env, timeout=60)
    assert run.returncode == 2 and "--run-id must look like run_<26-char ULID>" in run.stderr
