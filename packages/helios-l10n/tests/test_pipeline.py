import json
from dataclasses import replace

import pytest

from helios_l10n import load_locale
from helios_l10n.pipeline import Localizer
from helios_l10n.templates import Templates, sentences
from helios_models import PRICES, BudgetLedger, ModelBinding, ModelRouter
from helios_prov import InMemoryLedger, InMemoryPayloadStore
from l10n_samples import COMPARE, EDGES, RAIN, SEASON, WORK, WORK_FULL, ScriptedTranslator, doc

TH = load_locale("th-TH")
FARMER = load_locale("th-TH", audience="farmer")
def render(sentence, locale=TH):
    r = Templates(locale).render(sentence)
    assert r is not None, sentence
    return r


POPULATION = ("The recorded population of Thailand, the country of Khon Kaen, was 71,619,863 in 2025 "
              "(World Bank indicator SP.POP.TOTL).")
CEREAL = ("The recorded cereal yield of Thailand, the country of Khon Kaen, was 3,084.8 kg per hectare in 2024 "
          "(World Bank indicator AG.YLD.CREL.KG), for the whole country and not for one crop in the administrative area.")


def test_claim_sentences_render_in_thai_with_their_numbers_ids_and_titles_untouched():
    season = render(SEASON)
    assert season.template == "rainy_season"
    assert season.text.startswith("ณ จุดตัวแทนของขอนแก่น ฤดูฝนอยู่ในช่วงเดือนพฤษภาคมถึงเดือนตุลาคม (6 เดือน")
    assert "ประมาณ 88% ของฝนทั้งปี" in season.text and "(มกราคม 2001 - ธันวาคม 2025 หรือ พ.ศ. 2544 - 2568" in season.text
    assert render(EDGES).text == ("ช่วงต้นและปลายฤดูฝนขึ้นกับเกณฑ์ 100 มม.: หากใช้เกณฑ์ 120 มม. ฤดูฝนจะเป็นช่วงพฤษภาคม"
                                  "ถึงกันยายน และหากใช้เกณฑ์ 80 มม. จะเป็นช่วงเมษายนถึงตุลาคม")
    assert render(COMPARE).text.endswith("ฤดูฝนของขอนแก่นจะเป็นช่วงเมษายนถึงตุลาคม (7 เดือน) และฤดูฝนของเวียงจันทน์"
                                         "จะเป็นช่วงพฤษภาคมถึงตุลาคม (6 เดือน)")
    work = render(WORK_FULL).text
    assert work == ("“Future rice farming threatened by drought in the Lower Mekong Basin” โดย Hyunwoo Kang และคณะ (2021) "
                    "ตีพิมพ์ใน Scientific Reports ได้รับการอ้างอิง 103 ครั้งตามข้อมูลของ OpenAlex "
                    "(doi:10.1038/s41598-021-88405-2)")
    assert "ตีพิมพ์ใน" not in render(WORK).text and "doi" not in render(WORK).text
    population = render(POPULATION)
    assert population.template == "population_country"
    assert population.text == ("ประชากรที่บันทึกไว้ของไทย ซึ่งเป็นประเทศของขอนแก่น คือ 71,619,863 คน ในปี 2025 "
                               "(ตัวชี้วัดธนาคารโลก SP.POP.TOTL)")
    cereal = render(CEREAL)
    assert cereal.template == "cereal_yield_country"
    assert cereal.text == ("ผลผลิตธัญพืชที่บันทึกไว้ของไทย ซึ่งเป็นประเทศของขอนแก่น คือ 3,084.8 กิโลกรัมต่อเฮกตาร์ในปี 2024 "
                           "(ตัวชี้วัดธนาคารโลก AG.YLD.CREL.KG) สำหรับทั้งประเทศ ไม่ใช่พืชชนิดเดียวในเขตการปกครอง")


def test_equivalents_are_added_alongside_never_instead():
    plain = render(RAIN)
    assert "1,366 มม." in plain.text and "ไร่" not in plain.text
    assert [(a.kind, a.text, a.source) for a in plain.additions] == [("buddhist_year", "2544", "2001"),
                                                                     ("buddhist_year", "2568", "2025")]
    farmer = render(RAIN, FARMER)
    assert "1,366 มม. หรือคิดเป็นน้ำฝนราว 2,186 ลูกบาศก์เมตรต่อไร่" in farmer.text
    gregorian = replace(TH, profile=TH.profile.model_copy(update={"calendar": "gregorian", "calendar_display": "gregorian"}))
    assert "พ.ศ." not in render(RAIN, gregorian).text and not render(RAIN, gregorian).additions
    area, added = Templates(TH)._apply("area", "120 ha", additions := []), additions
    assert area == "750 ไร่ (120 ha)" and added[0].text == "750" and Templates(TH)._apply("area", "2 km²", []) == "1,250 ไร่ (2 km²)"


def test_sentences_split_at_full_stops_but_not_inside_quotes_or_after_initials():
    assert sentences(SEASON + " " + EDGES) == [SEASON, EDGES]
    assert sentences(WORK) == [WORK]
    quoted = "“Rice. A study” by A. Author (2001) has been cited 3 times according to OpenAlex. The boundary is approximate."
    assert sentences(quoted) == [quoted.split(" The")[0], "The boundary is approximate."]


def test_sentences_without_a_template_stay_in_english():
    assert Templates(TH).render("Khon Kaen gets about 1,366 mm of rain a year.") is None
    assert Templates(TH).render("Rainy seasons compared: Khon Kaen all year (12 months) (January 2001 - December 2025, "
                                "NASA POWER/MERRA-2).") is None


@pytest.mark.parametrize("answer, method", [
    ({"segments": [{"id": "clm_1#1", "text": "ขอนแก่นมีฝนประมาณ 1,366 มม. ต่อปี"}]}, "model"),
    ("not json", "kept"),
])
def test_a_model_translates_only_what_no_template_covers(answer, method):
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    budget = BudgetLedger(ledger)
    root = budget.allocate(None, "run", "1.00", run_id="run_l10n")
    router = ModelRouter(ledger=ledger, payloads=payloads, budget=budget, adapters={"fake": ScriptedTranslator(answer)},
                         prices={"fake-opus": PRICES["claude-opus-5-5"]})
    localizer = Localizer(TH, ledger=ledger, payloads=payloads, router=router, model=ModelBinding("fake", "fake-opus"))
    brief = localizer.brief(doc([SEASON, "Khon Kaen gets about 1,366 mm of rain a year."]), run_id="run_l10n",
                            budget_node=root)
    assert [s.method for s in brief.segments] == ["template", method]
    assert ("ขอนแก่นมีฝนประมาณ 1,366 มม. ต่อปี" in brief.text) is (method == "model")
    assert ("[EN] Khon Kaen gets about" in brief.text) is (method == "kept")
    stages = [e.activity["stage"] for e in ledger.events("run_l10n") if e.type == "l10n.stage"]
    assert stages == ["generate", "model", "check"] and len([e for e in ledger.events("run_l10n") if e.type == "model.call"]) == 1
    check = next(e for e in ledger.events("run_l10n") if e.type == "l10n.stage" and e.activity["stage"] == "check")
    stored = json.loads(payloads.get(check.outputs[0].hash))
    assert [s["method"] for s in stored["segments"]] == ["template", method]
    assert ledger.verify_run("run_l10n", payloads=payloads).ok
