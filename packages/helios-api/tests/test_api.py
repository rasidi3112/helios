import os
import shutil
import time
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from helios_api import Settings, __version__, create_app
from helios_api.app import Job, audit_commands, command
from helios_geo import Gazetteer

REPO = Path(__file__).resolve().parents[3]
CLIMATE_FIXTURES = REPO / "servers/climate/tests/fixtures"
SCHOLARLY_FIXTURES = REPO / "servers/scholarly/tests/fixtures"
STATS_FIXTURES = REPO / "servers/stats/tests/fixtures"
SRC_DIRS = sorted(str(p) for p in (*REPO.glob("packages/*/src"), *REPO.glob("servers/*/src")))


@pytest.fixture
def settings(tmp_path, monkeypatch):
    # The API runs the CLI in a child process; give it the sources like the CLI tests do.
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(SRC_DIRS))
    return Settings(climate_fixtures=str(CLIMATE_FIXTURES), scholarly_fixtures=str(SCHOLARLY_FIXTURES),
                    stats_fixtures=str(STATS_FIXTURES),
                    db=f"sqlite:///{tmp_path / 'helios.sqlite'}", payloads=str(tmp_path / "payloads"),
                    web_dir=REPO / "web", runs_dir=tmp_path / "api-runs", timeout_s=120)


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def wait(client, run_id, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/inquiry/{run_id}").json()
        if job["status"] in ("completed", "failed"):
            return job
        time.sleep(0.2)
    raise AssertionError(f"{run_id} did not finish in {timeout} s")


def test_health_reports_offline_fixtures_and_locales(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["service"] == "helios-api"
    assert body["offline_fixtures"] == {"climate": True, "scholarly": True, "stats": True}
    assert "th-TH" in body["locales"]
    # The UI names these: every gazetteer place, and the ones with recorded climate data.
    names = [area["name"] for area in Gazetteer.load().areas]
    assert body["places"] == names
    assert body["offline_climate_places"] == names


def test_live_mode_reports_no_offline_climate_places(tmp_path):
    with TestClient(create_app(Settings(web_dir=None))) as c:
        body = c.get("/health").json()
    assert body["offline_fixtures"] == {"climate": False, "scholarly": False, "stats": False}
    assert body["offline_climate_places"] is None and "Khon Kaen" in body["places"]


def test_an_offline_inquiry_with_debate_and_thai_brief(client, settings):
    posted = client.post("/inquiry", json={"question": "When is the rainy season in Khon Kaen?", "debate": True,
                                           "locale": "th-TH"})
    assert posted.status_code == 202
    run_id = posted.json()["run_id"]
    assert posted.json()["status"] in ("queued", "running") and posted.json()["options"] == {"debate": "material",
                                                                                              "locale": "th-TH"}

    job = wait(client, run_id)
    assert job["status"] == "completed", job["error"]
    r = job["result"]
    assert r["outcome"] == "completed" and r["ok"] is True
    assert f"run {run_id}" in r["brief"]  # the CLI used the API's run id
    assert r["localized_brief"]["locale"] == "th-TH" and "ขอนแก่น" in r["localized_brief"]["text"]
    assert [p["name"] for p in r["places"]] == ["Khon Kaen"]
    assert r["claims"]["total"] == 4 and r["claims"]["verification"]["verified"] == 4
    assert r["debate"]["mode"] == "material" and r["debate"]["verdicts"]["accepted"] >= 1
    assert r["provenance"]["verified"] is True and r["provenance"]["events"] > 0
    assert r["provenance"]["branch"] == f"runs/{run_id}"
    assert r["complete"] is True and r["questions"]["answered"] == r["questions"]["total"] == 3
    head = r["provenance"]["head_commit"].split(":", 1)[1][:12]
    assert r["audit"] == [
        f"python -m helios_prov verify {run_id} --db {settings.db} --payloads {settings.payloads}",
        f"python -m helios_world --db {settings.db} verify helios-demo --ref runs/{run_id}",
        f"python -m helios_world --db {settings.db} show helios-demo --ref {head}",
    ]


def test_a_place_without_recorded_climate_data_is_partly_answered_not_complete(tmp_path, monkeypatch):
    # The recorded set covers the whole gazetteer. Drop Bangkok's file so this still checks a gap.
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(SRC_DIRS))
    climate = tmp_path / "climate"
    shutil.copytree(CLIMATE_FIXTURES, climate)
    bangkok = climate / "climatology_13.7563_100.5018.json"
    assert bangkok.is_file()
    bangkok.unlink()
    settings = Settings(climate_fixtures=str(climate), scholarly_fixtures=str(SCHOLARLY_FIXTURES),
                        stats_fixtures=str(STATS_FIXTURES),
                        db=f"sqlite:///{tmp_path / 'helios.sqlite'}", payloads=str(tmp_path / "payloads"),
                        web_dir=None, runs_dir=tmp_path / "api-runs", timeout_s=120)
    with TestClient(create_app(settings)) as client:
        run_id = client.post("/inquiry", json={"question": "When is the rainy season in Bangkok?"}).json()["run_id"]
        r = wait(client, run_id)["result"]
    assert r["outcome"] == "completed" and r["ok"] is True  # the run itself finished and verifies
    assert r["complete"] is False
    statuses = {q["id"]: q["status"] for q in r["questions"]["items"]}
    assert statuses == {"RQ1": "answered", "RQ2": "failed", "RQ3": "failed"}
    assert (r["questions"]["total"], r["questions"]["answered"]) == (3, 1)
    assert any("no recorded NASA POWER response" in n for n in r["questions"]["items"][1]["notes"])


def test_without_options_there_is_no_debate_and_no_localized_brief(client):
    run_id = client.post("/inquiry", json={"question": "When is the rainy season in Khon Kaen?"}).json()["run_id"]
    r = wait(client, run_id)["result"]
    assert r["ok"] is True and r["debate"]["mode"] == "off" and r["localized_brief"] is None
    assert r["debate"]["verdicts"]["not_debated"] == r["claims"]["total"]


def test_a_question_without_a_known_place_is_reported_not_crashed(client, settings):
    run_id = client.post("/inquiry", json={"question": "When is the rainy season on Atlantis?"}).json()["run_id"]
    job = wait(client, run_id)
    assert job["status"] == "completed" and job["exit_code"] == 2
    assert job["result"]["outcome"] == "no_places" and job["result"]["ok"] is False
    assert job["result"]["audit"] == [
        f"python -m helios_prov verify {run_id} --db {settings.db} --payloads {settings.payloads}",
    ]


def test_audit_commands_quote_store_paths():
    data = {"run_id": "run_01M8WX45RYSW4H98S515W9W1A2", "world": "helios-demo",
            "branch": "runs/run_01M8WX45RYSW4H98S515W9W1A2", "head_commit": "sha256:abcdef1234567890"}
    settings = Settings(db="sqlite:////tmp/my ledger.sqlite", payloads="/tmp/my payloads")
    prov, verify, show = audit_commands(data, settings)
    assert prov == ("python -m helios_prov verify run_01M8WX45RYSW4H98S515W9W1A2 "
                    "--db 'sqlite:////tmp/my ledger.sqlite' --payloads '/tmp/my payloads'")
    assert verify == ("python -m helios_world --db 'sqlite:////tmp/my ledger.sqlite' "
                      "verify helios-demo --ref runs/run_01M8WX45RYSW4H98S515W9W1A2")
    assert show == ("python -m helios_world --db 'sqlite:////tmp/my ledger.sqlite' "
                    "show helios-demo --ref abcdef123456")


@pytest.mark.parametrize("body", [
    {"question": "hi"},
    {"question": "When is the rainy season in Khon Kaen?", "locale": "xx-XX"},
    {"question": "When is the rainy season in Khon Kaen?", "debate": "loud"},
    {"question": "When is the rainy season in Khon Kaen?", "model": "claude-opus-5-5"},
])
def test_bad_requests_are_rejected_before_a_run_starts(client, body):
    assert client.post("/inquiry", json=body).status_code == 422


@pytest.mark.parametrize(("body", "message"), [
    ({"question": "   "}, "The question is too short: write at least 5 characters."),
    ({}, "A question is required."),
    ({"question": "When is the rainy season in Khon Kaen?", "debate": "loud"},
     'debate must be true, false, "off", "material" or "all".'),
    ({"question": "When is the rainy season in Khon Kaen?", "model": "x"},
     "Unknown field 'model': send only question, debate and locale."),
])
def test_rejections_explain_the_problem_in_plain_words(client, body, message):
    res = client.post("/inquiry", json=body)
    assert res.status_code == 422 and res.json() == {"detail": message}


def test_unknown_run_is_404(client):
    res = client.get("/inquiry/run_01M8WX45RYSW4H98S515W9W1A2")
    assert res.status_code == 404 and res.json()["detail"] == "No inquiry run_01M8WX45RYSW4H98S515W9W1A2 was found on this server."


def test_a_finished_run_can_still_be_read_after_a_restart(settings):
    with TestClient(create_app(settings)) as first:
        run_id = first.post("/inquiry", json={"question": "When is the rainy season in Khon Kaen?"}).json()["run_id"]
        before = wait(first, run_id)
    assert (settings.runs_dir / f"{run_id}.json").is_file()
    with TestClient(create_app(settings)) as second:  # a new app has nothing in memory
        after = second.get(f"/inquiry/{run_id}")
    assert after.status_code == 200 and after.json() == before


def test_saved_runs_are_only_read_for_well_formed_run_ids(settings, client):
    settings.runs_dir.mkdir(parents=True)
    (settings.runs_dir / "secret.json").write_text("{}", encoding="utf-8")
    assert client.get("/inquiry/secret").status_code == 404
    assert client.get("/inquiry/run_01M8WX45RYSW4H98S515W9W1A2").status_code == 404


def test_the_web_ui_is_served(client):
    page = client.get("/")
    assert page.status_code == 200 and "Helios Collective" in page.text
    assert 'id="lang-th"' in page.text and 'data-i18n="thaiOption"' in page.text
    script = client.get("/app.js")
    assert script.status_code == 200 and r"[\u0E00-\u0E7F]" in script.text
    assert "navigator.clipboard" in script.text and "ภาษาไทย" in script.text
    assert "offline_fixtures.stats" in script.text and "What is the population of Khon Kaen?" in page.text
    assert "What are rice yields in Khon Kaen?" in page.text
    assert client.get("/style.css").status_code == 200


def test_the_question_cannot_be_read_as_a_cli_option():
    job = Job(run_id="run_01M8WX45RYSW4H98S515W9W1A2", question="--model claude-opus-5-5 Khon Kaen", debate="off",
              locale=None)
    cmd = command(Settings(), job)
    assert cmd[-2:] == ["--", "--model claude-opus-5-5 Khon Kaen"]
    assert "--debate=off" in cmd and "--locale=en" in cmd
    offline = command(Settings(stats_fixtures="/tmp/stats"), job)
    assert offline[offline.index("--stats-fixtures") + 1] == "/tmp/stats"
    assert "--stats-fixtures" not in cmd


def test_every_package_carries_the_release_version():
    # Release tags are v<version>; the root project and every workspace package share that one version.
    files = [REPO / "pyproject.toml", *REPO.glob("packages/*/pyproject.toml"), *REPO.glob("servers/*/pyproject.toml")]
    versions = {f.parent.name: tomllib.loads(f.read_text(encoding="utf-8"))["project"]["version"] for f in files}
    assert len(versions) == 15 and set(versions.values()) == {__version__}, versions
