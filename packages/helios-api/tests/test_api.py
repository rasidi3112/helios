import os
import time
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from helios_api import Settings, __version__, create_app
from helios_api.app import Job, command

REPO = Path(__file__).resolve().parents[3]
CLIMATE_FIXTURES = REPO / "servers/climate/tests/fixtures"
SCHOLARLY_FIXTURES = REPO / "servers/scholarly/tests/fixtures"
SRC_DIRS = sorted(str(p) for p in (*REPO.glob("packages/*/src"), *REPO.glob("servers/*/src")))


@pytest.fixture
def settings(tmp_path, monkeypatch):
    # The API runs the CLI in a child process; give it the sources like the CLI tests do.
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(SRC_DIRS))
    return Settings(climate_fixtures=str(CLIMATE_FIXTURES), scholarly_fixtures=str(SCHOLARLY_FIXTURES),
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
    assert body["offline_fixtures"] == {"climate": True, "scholarly": True}
    assert "th-TH" in body["locales"]
    # The UI names these: every gazetteer place, and the ones with recorded climate data.
    assert {"Khon Kaen", "Vientiane", "Bangkok"} <= set(body["places"])
    assert body["offline_climate_places"] == ["Khon Kaen", "Vientiane"]


def test_live_mode_reports_no_offline_climate_places(tmp_path):
    with TestClient(create_app(Settings(web_dir=None))) as c:
        body = c.get("/health").json()
    assert body["offline_fixtures"] == {"climate": False, "scholarly": False}
    assert body["offline_climate_places"] is None and "Khon Kaen" in body["places"]


def test_an_offline_inquiry_with_debate_and_thai_brief(client):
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


def test_a_place_without_recorded_climate_data_is_partly_answered_not_complete(client):
    # Bangkok is in the gazetteer, but the offline fixtures hold no NASA POWER response for it.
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


def test_a_question_without_a_known_place_is_reported_not_crashed(client):
    run_id = client.post("/inquiry", json={"question": "When is the rainy season on Atlantis?"}).json()["run_id"]
    job = wait(client, run_id)
    assert job["status"] == "completed" and job["exit_code"] == 2
    assert job["result"]["outcome"] == "no_places" and job["result"]["ok"] is False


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
    assert client.get("/app.js").status_code == 200 and client.get("/style.css").status_code == 200


def test_the_question_cannot_be_read_as_a_cli_option():
    job = Job(run_id="run_01M8WX45RYSW4H98S515W9W1A2", question="--model claude-opus-5-5 Khon Kaen", debate="off",
              locale=None)
    cmd = command(Settings(), job)
    assert cmd[-2:] == ["--", "--model claude-opus-5-5 Khon Kaen"]
    assert "--debate=off" in cmd and "--locale=en" in cmd


def test_every_package_carries_the_release_version():
    # Release tags are v<version>; the root project and every workspace package share that one version.
    files = [REPO / "pyproject.toml", *REPO.glob("packages/*/pyproject.toml"), *REPO.glob("servers/*/pyproject.toml")]
    versions = {f.parent.name: tomllib.loads(f.read_text(encoding="utf-8"))["project"]["version"] for f in files}
    assert len(versions) == 14 and set(versions.values()) == {__version__}, versions
