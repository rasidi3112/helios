import json
from dataclasses import replace

import pytest

from helios_l10n import load_locale, pipeline
from helios_l10n.invariants import check
from helios_l10n.pipeline import Localizer
from helios_l10n.templates import Addition, Templates
from helios_models import PRICES, BudgetLedger, ModelBinding, ModelRouter
from helios_prov import InMemoryLedger, InMemoryPayloadStore
from l10n_samples import EDGES, PERIOD, RAIN, SEASON, WORK_FULL, ScriptedTranslator, doc

TH = load_locale("th-TH")
FARMER = load_locale("th-TH", audience="farmer")
TEMPERATURE = ("Mean 2 m air temperature at the representative point of Khon Kaen is about 26.6 °C over the year, from "
               f"22.5 °C in December to 30.9 °C in April {PERIOD}.")
GAP = ("The gap, about 150 mm (12% of the smaller value), is small for model estimates at single points and may not hold "
       "for area averages or another data set.")
UNNAMED = "Its title does not name Vientiane, so it is a search match, not a study known to be about Vientiane."
LOCATION = ("Khon Kaen (iso3166-2:TH-40, THA) is a first-level administrative area whose approximate bounding box spans "
            "longitude 101.73 to 103.27 and latitude 15.67 to 17.1 (WGS 84).")


def rendered(sentence, locale=TH):
    r = Templates(locale).render(sentence)
    return r.text, list(r.additions)


@pytest.mark.parametrize("sentence", [RAIN, SEASON, EDGES, WORK_FULL, TEMPERATURE, GAP, UNNAMED, LOCATION])
def test_template_renderings_keep_every_invariant(sentence):
    for locale in (TH, FARMER):
        text, additions = rendered(sentence, locale)
        result = check(sentence, text, locale, additions)
        assert result["ok"], result["problems"]
    assert check(UNNAMED, rendered(UNNAMED)[0], TH)["counts"]["hedges"] == 1


@pytest.mark.parametrize("sentence, edit, problem", [
    (RAIN, lambda t: t.replace("1,366", "1,636"), "numbers lost: 1366"),
    (RAIN, lambda t: t.replace("1,366 มม.", "มม."), "numbers lost: 1366"),
    (SEASON, lambda t: t.replace("(ประมาณ 4 มม.)", "(ประมาณ 4 มม. ในสามวัน 3)"), "numbers added: 3"),
    (SEASON, lambda t: t.replace("ตุลาคม", "กันยายน"), "months differ"),
    (GAP, lambda t: t.replace("และอาจไม่คงอยู่", "และคงอยู่"), "possibility lost"),
    (UNNAMED, lambda t: t.replace("ไม่ได้ระบุ", "ระบุ").replace("ไม่ใช่งาน", "เป็นงาน"), "negation lost"),
    (RAIN, lambda t: t.replace("อยู่ที่ประมาณ ", "อยู่ที่ "), "approximation lost"),
    (EDGES, lambda t: t + " ซึ่งอาจเปลี่ยนแปลงได้", "possibility added"),
    (WORK_FULL, lambda t: t.replace("88405-2", "88405-3"), "changed or lost: 10.1038/s41598-021-88405-2"),
    (WORK_FULL, lambda t: t.replace("Mekong", "Mekhong"), "changed or lost: “Future rice farming"),
    (LOCATION, lambda t: t.replace("iso3166-2:TH-40", "iso3166-2:TH-41"), "changed or lost: iso3166-2:TH-40"),
    (TEMPERATURE, lambda t: t.replace("°C", "องศา"), "the unit °C is missing"),
])
def test_tampering_is_caught(sentence, edit, problem):
    text, additions = rendered(sentence)
    result = check(sentence, edit(text), TH, additions)
    assert not result["ok"] and any(p.startswith(problem) for p in result["problems"]), result["problems"]


def test_equivalents_must_be_declared_and_exactly_right():
    text, additions = rendered(RAIN, FARMER)
    assert check(RAIN, text, FARMER, additions)["ok"]
    undeclared = check(RAIN, text, FARMER, [])
    assert "numbers added: 2186, 2544, 2568" in undeclared["problems"]
    rounded_up = [replace(a, text="2,200") if a.kind == "rain_per_rai" else a for a in additions]
    wrong = check(RAIN, text.replace("2,186", "2,200"), FARMER, rounded_up)
    assert "wrong equivalent: 2,200 for 1,366 (rain_per_rai; expected 2186)" in wrong["problems"]
    off_by_one = Addition("buddhist_year", "2545", "2001", "พ.ศ. 2545 คือ ค.ศ. 2001")
    assert any(p.startswith("wrong equivalent: 2545") for p in check(RAIN, text, FARMER, [off_by_one])["problems"])
    area = Addition("area_rai", "750", "120", "750 ไร่ คำนวณจาก 120 ha", unit="ha")
    assert check("The plots cover 120 ha.", "แปลงมีพื้นที่ 750 ไร่ (120 ha)", TH, [area])["ok"]


def test_a_segment_that_fails_keeps_its_english():
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    budget = BudgetLedger(ledger)
    root = budget.allocate(None, "run", "1.00", run_id="run_l10n")
    sloppy = ScriptedTranslator({"segments": [{"id": "clm_1#1", "text": "ขอนแก่นมีฝนประมาณ 1,400 มม. ต่อปี"}]})
    router = ModelRouter(ledger=ledger, payloads=payloads, budget=budget, adapters={"fake": sloppy},
                         prices={"fake-opus": PRICES["claude-opus-5-5"]})
    localizer = Localizer(TH, ledger=ledger, payloads=payloads, router=router, model=ModelBinding("fake", "fake-opus"))
    brief = localizer.brief(doc([SEASON, "Khon Kaen gets about 1,366 mm of rain a year."]), run_id="run_l10n",
                            budget_node=root)
    model_segment = brief.segments[1]
    assert model_segment.method == "kept" and model_segment.check["problems"] == ["numbers lost: 1366",
                                                                                  "numbers added: 1400"]
    assert "[EN] Khon Kaen gets about 1,366 mm of rain a year." in brief.text and "1,400" not in brief.text
    assert (brief.report["failed"], brief.report["kept"], brief.report["status"]) == (1, 1, "partial")
    check_event = [e for e in ledger.events("run_l10n") if e.type == "l10n.stage"][-1]
    assert check_event.activity["failed"] == 1 and "1 failed" in check_event.activity["summary"]


def test_the_whole_brief_falls_back_to_english_when_a_claim_goes_missing(monkeypatch):
    real = pipeline.render_brief
    monkeypatch.setattr(pipeline, "render_brief", lambda d, loc, segs: "\n".join(
        line for line in real(d, loc, segs).splitlines() if "[clm_1 · " not in line))
    brief = Localizer(TH).brief(doc([SEASON, RAIN]), english="# English brief\n")
    assert brief.fallback and brief.report["status"] == "fallback" and brief.report["problems"] == ["clm_1 is missing"]
    assert brief.text.startswith("> คำแปลภาษาไทยไม่ผ่านการตรวจสอบความครบถ้วน") and brief.text.endswith("# English brief\n")


def test_the_check_report_counts_what_was_kept_intact():
    brief = Localizer(TH).brief(doc([SEASON, WORK_FULL]))
    assert brief.report["status"] == "localized" and brief.report["failed"] == 0
    assert brief.report["invariants"] == {"numbers": 9, "ids": 1, "quotes": 1, "months": 5}
    assert "ตัวเลข 9 ค่า รหัส 1 รหัส ข้อความในเครื่องหมายคำพูด 1 ข้อความ และชื่อเดือน 5 ชื่อ" in brief.text
    assert json.dumps(brief.report, ensure_ascii=False)
