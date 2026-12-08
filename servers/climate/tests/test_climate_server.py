import json
from pathlib import Path

import httpx
from jsonschema import Draft202012Validator

from helios_climate import PowerClient, build_server, seasonality, stdio_command
from helios_core.mcp import META_PROTOCOL_VERSION, request
from helios_gateway import GrantSigner, McpGateway, ServerConfig
from helios_prov import ActorRef, InMemoryLedger, InMemoryPayloadStore

FIXTURES = Path(__file__).parent / "fixtures"
META = {"_meta": {META_PROTOCOL_VERSION: "2026-07-28"}}
KHON_KAEN = {"lat": 16.4419, "lon": 102.836}


def recorded_server():
    return build_server(PowerClient(fixtures_dir=FIXTURES))


def call(server, tool, args):
    return server.handle(request(1, "tools/call", {**META, "name": tool, "arguments": args}))["result"]


def test_every_gazetteer_place_has_recorded_climatology():
    from helios_climate.server import parse_climatology
    from helios_geo import Gazetteer

    client = PowerClient(fixtures_dir=FIXTURES)
    areas = Gazetteer.load().areas
    assert len(areas) == 12
    for area in areas:
        data, origin = client.climatology(area["point"]["lat"], area["point"]["lon"])
        parsed = parse_climatology(data, origin)
        assert parsed["origin"] == "fixture" and len(parsed["months"]) == 12
        assert parsed["period"] and parsed["annual"]["precip_mm_day"] != -999


def test_monthly_climatology_from_recorded_power_data():
    server = recorded_server()
    tools = {t["name"]: t for t in server.handle(request(1, "tools/list", META))["result"]["tools"]}
    result = call(server, "monthly_climatology", KHON_KAEN)
    assert result["isError"] is False
    out = result["structuredContent"]
    Draft202012Validator(tools["monthly_climatology"]["outputSchema"]).validate(out)
    assert out["annual"] == {"precip_mm_day": 3.74, "precip_mm": 1366.0, "t2m_c": 26.55}
    assert out["months"][7] == {"month": "AUG", "precip_mm_day": 8.51, "precip_mm": 263.8, "t2m_c": 26.51}
    assert out["period"] == "January 2001 - December 2025" and out["origin"] == "fixture"
    assert "NASA Langley Research Center" in out["attribution"]


def test_rainfall_seasonality_from_recorded_power_data():
    server = recorded_server()
    tools = {t["name"]: t for t in server.handle(request(1, "tools/list", META))["result"]["tools"]}
    out = call(server, "rainfall_seasonality", KHON_KAEN)["structuredContent"]
    Draft202012Validator(tools["rainfall_seasonality"]["outputSchema"]).validate(out)
    assert out["wettest"] == {"month": "AUG", "precip_mm": 263.8}
    assert out["driest"] == {"month": "DEC", "precip_mm": 4.0}
    assert out["wet_months"] == ["MAY", "JUN", "JUL", "AUG", "SEP", "OCT"]
    assert out["wet_season"] == {"start": "MAY", "end": "OCT", "months": 6, "share_of_annual": 0.876}


def test_seasonality_wraps_across_the_year_end():
    southern = [200, 180, 150, 90, 30, 10, 5, 5, 20, 60, 120, 190]
    assert seasonality(southern, 100)["wet_season"] | {"share_of_annual": None} == \
        {"start": "NOV", "end": "MAR", "months": 5, "share_of_annual": None}
    assert seasonality([150] * 12, 100)["wet_season"]["months"] == 12
    assert seasonality([10] * 12, 100)["wet_season"] is None


def test_power_client_calls_the_api_once_then_uses_its_cache(tmp_path):
    seen = []
    recorded = json.loads((FIXTURES / "climatology_16.4419_102.8360.json").read_text())

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url)
        return httpx.Response(200, json=recorded)

    client = PowerClient(cache_dir=tmp_path, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.climatology(16.4419, 102.836)[1] == "live"
    assert client.climatology(16.4419, 102.836)[1] == "cache"
    assert len(seen) == 1
    q = seen[0].params
    assert (q["parameters"], q["community"], q["latitude"], q["longitude"], q["format"]) == \
        ("PRECTOTCORR,T2M", "AG", "16.4419", "102.8360", "JSON")


def test_upstream_problems_are_tool_errors(tmp_path):
    def busy(req):
        return httpx.Response(503, text="service busy")

    live = build_server(PowerClient(cache_dir=tmp_path, client=httpx.Client(transport=httpx.MockTransport(busy))))
    failed = call(live, "monthly_climatology", KHON_KAEN)
    assert failed["isError"] and "NASA POWER request failed" in failed["content"][0]["text"]

    offline = call(recorded_server(), "monthly_climatology", {"lat": 0, "lon": 0})
    assert offline["isError"] and "offline mode" in offline["content"][0]["text"]

    recorded = json.loads((FIXTURES / "climatology_16.4419_102.8360.json").read_text())
    recorded["properties"]["parameter"]["T2M"]["JAN"] = -999.0

    def gappy(req):
        return httpx.Response(200, json=recorded)

    gaps = build_server(PowerClient(client=httpx.Client(transport=httpx.MockTransport(gappy))))
    assert "no complete climatology" in call(gaps, "monthly_climatology", KHON_KAEN)["content"][0]["text"]


def test_gateway_calls_the_climate_server_over_stdio():
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    gw = McpGateway(ledger=ledger, payloads=payloads, signer=GrantSigner(b"c" * 32))
    command, env = stdio_command(fixtures_dir=FIXTURES)
    gw.add_server(ServerConfig(alias="climate", transport="stdio", command=command, env=env))
    try:
        names = {d.name for d in gw.introspect("climate", run_id="run_c")}
        assert names == {"monthly_climatology", "rainfall_seasonality"}
        tool = gw.find_tool("rainfall_seasonality")
        assert tool.read_only and tool.annotations["openWorldHint"] is True
        assert tool.outputs == [{"param": "", "type": "stat:RainfallSeasonality"}]
        grant = gw.mint_grant(run_id="run_c", tool_refs=[tool.tool_ref])
        result = gw.call_tool(grant, tool.tool_ref, {"lat": 17.9757, "lon": 102.6331}, run_id="run_c",
                              actor=ActorRef(kind="agent", id="agt_climate_test"))
        assert result.structured["wet_season"]["months"] >= 4
    finally:
        gw.close()
    assert ledger.verify_run("run_c", payloads=payloads).ok
