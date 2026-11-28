import json
import re
import string
import typing
from pathlib import Path

import pytest
from pydantic import ValidationError

from helios_debate import DEFAULT_CONFIG
from helios_l10n import LocaleProfile, available_locales, load_locale, locales_dir
from helios_orchestrator.planner import GAP_TOPICS
from helios_world import DebateVerdict, Verdict

REPO = Path(__file__).resolve().parents[3]
GAZETTEER = json.loads((REPO / "servers/geo/src/helios_geo/data/gazetteer.json").read_text(encoding="utf-8"))["areas"]


def test_locales_live_at_the_repository_root():
    assert locales_dir() == REPO / "locales"
    assert {"en", "th-TH"} <= set(available_locales())


def test_english_is_the_source_and_needs_no_assets():
    en = load_locale("en")
    assert en.is_source and en.profile.calendar == "gregorian" and en.glossary == {}


def test_the_thai_profile():
    th = load_locale("th-TH")
    p = th.profile
    assert (p.language, p.native_name, p.script, p.numbering) == ("Thai", "ภาษาไทย", "Thai", "latn")
    assert (p.calendar, p.calendar_display) == ("buddhist", "alongside")
    assert (p.units.land_area, p.units.land_area_secondary, p.units.precipitation) == ("rai", "ha", "มม.")
    assert not th.shows_rain_per_land_unit and th.with_audience("farmer").shows_rain_per_land_unit
    assert load_locale("th-TH", audience="farmer").profile.audience == "farmer"
    assert th.place("Khon Kaen") == "ขอนแก่น" and th.place("Atlantis") == "Atlantis"


def test_the_thai_assets_cover_every_code_helios_records():
    th = load_locale("th-TH")
    assert set(th.lexicon["citation"]) == {*typing.get_args(Verdict), "unchecked"}
    assert set(th.lexicon["debate"]) == {*typing.get_args(DebateVerdict), "refined"}
    assert set(DEFAULT_CONFIG.strong_rules) | set(DEFAULT_CONFIG.caveat_rules) <= set(th.lexicon["challenges"])
    assert set(GAP_TOPICS) | {"literature"} <= set(th.lexicon["gaps"])
    assert len(set(th.lexicon["months"].values())) == 12
    assert {a["name"] for a in GAZETTEER} <= set(th.glossary["places"])
    assert {a["country"] for a in GAZETTEER} <= set(th.glossary["countries"])
    thai_provinces = {a["name"]: a["local_name"] for a in GAZETTEER if a["country"] == "THA"}
    assert all(th.place(name) == local for name, local in thai_provinces.items())


def test_labels_add_no_digits_and_their_placeholders_are_known():
    th = load_locale("th-TH")
    for table in ("headings", "questions", "phrases"):
        for key, text in th.labels[table].items():
            names_removed = re.sub(r"MERRA-2|CC0|WGS 84", "", text)
            assert not re.search(r"\d", names_removed), f"{table}.{key} adds digits: {text!r}"
            fields = {f for _, f, _, _ in string.Formatter().parse(text) if f}
            assert fields <= {"places", "terms", "inquiry", "run", "world", "commit", "name", "english", "country", "id",
                              "query", "match", "status", "notes", "n", "verifier", "tally", "label", "debater", "rq",
                              "first", "first_verdict", "challenges", "final", "added", "final_verdict", "attribution",
                              "publisher", "uri", "template", "model", "kept", "numbers", "ids", "quotes", "months",
                              "items", "topic", "detail"}, f"{table}.{key}"


def test_profiles_and_folders_are_validated(tmp_path):
    with pytest.raises(ValueError, match="unknown locale 'xx-XX'; available: en, th-TH"):
        load_locale("xx-XX")
    with pytest.raises(ValidationError):
        LocaleProfile(locale="Thai", language="Thai", native_name="ไทย")
    with pytest.raises(ValidationError):
        LocaleProfile(locale="th-TH", language="Thai", native_name="ไทย", calendar="lunar")
    (tmp_path / "lo-LA").mkdir()
    (tmp_path / "lo-LA" / "profile.toml").write_text('locale = "th-TH"\nlanguage = "Lao"\nnative_name = "ລາວ"\n')
    with pytest.raises(ValueError, match="describes 'th-TH', not 'lo-LA'"):
        load_locale("lo-LA", root=tmp_path)
    (tmp_path / "lo-LA" / "profile.toml").write_text('locale = "lo-LA"\nlanguage = "Lao"\nnative_name = "ລາວ"\n')
    with pytest.raises(ValueError, match="needs the assets glossary, lexicon, labels"):
        load_locale("lo-LA", root=tmp_path)
