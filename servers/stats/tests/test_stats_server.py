import json
from pathlib import Path

import httpx
from jsonschema import Draft202012Validator

from helios_core.mcp import META_PROTOCOL_VERSION, request
from helios_gateway import GrantSigner, McpGateway, ServerConfig
from helios_prov import ActorRef, InMemoryLedger, InMemoryPayloadStore
from helios_stats import CEREAL_YIELD, INDICATOR, WorldBankClient, build_server, parse_indicator, stdio_command

FIXTURES = Path(__file__).parent / "fixtures"
META = {"_meta": {META_PROTOCOL_VERSION: "2026-07-28"}}
# The seven countries in the sample gazetteer, and the values recorded on 2026-12-10.
RECORDED = {"THA": 71619863, "LAO": 7873046, "KHM": 17847982, "VNM": 101598527, "IDN": 285721236,
            "KEN": 57532493, "PER": 34576665}
# Cereal yield, kg per hectare, recorded on 2026-12-11. Cambodia's value is a whole number.
RECORDED_YIELD = {"THA": 3084.8, "LAO": 4196.4, "KHM": 3778, "VNM": 6037.8, "IDN": 5421.4, "KEN": 1693.1,
                  "PER": 4850.9}


def recorded_server():
    return build_server(WorldBankClient(fixtures_dir=FIXTURES))


def call(server, tool, args):
    return server.handle(request(1, "tools/call", {**META, "name": tool, "arguments": args}))["result"]


def test_search_lists_only_the_population_indicator():
    server = recorded_server()
    tools = {t["name"]: t for t in server.handle(request(1, "tools/list", META))["result"]["tools"]}
    out = call(server, "search_indicators", {"query": "population"})["structuredContent"]
    Draft202012Validator(tools["search_indicators"]["outputSchema"]).validate(out)
    assert out["count"] == 1 and out["indicators"][0]["id"] == INDICATOR
    yield_hit = call(server, "search_indicators", {"query": "yield"})["structuredContent"]
    assert yield_hit["count"] == 1 and yield_hit["indicators"][0]["id"] == CEREAL_YIELD
    assert call(server, "search_indicators", {})["structuredContent"]["count"] == 2
    assert call(server, "search_indicators", {"query": "fao"})["structuredContent"]["count"] == 0


def test_recorded_population_for_every_gazetteer_country():
    server = recorded_server()
    tools = {t["name"]: t for t in server.handle(request(1, "tools/list", META))["result"]["tools"]}
    for iso3, people in RECORDED.items():
        result = call(server, "get_indicator", {"country": iso3.lower(), "indicator": INDICATOR})
        assert result["isError"] is False, result
        out = result["structuredContent"]
        Draft202012Validator(tools["get_indicator"]["outputSchema"]).validate(out)
        assert out["value"] == people and out["year"] == 2025 and out["origin"] == "fixture"
        assert out["country"]["id"] == iso3 and out["indicator"]["id"] == INDICATOR
        assert out["license"] == "CC-BY-4.0" and out["unit"] == "people" and "not of a province" in out["note"]
        assert "CC BY 4.0" in out["attribution"]


def test_recorded_cereal_yield_for_every_gazetteer_country():
    server = recorded_server()
    tools = {t["name"]: t for t in server.handle(request(1, "tools/list", META))["result"]["tools"]}
    for iso3, amount in RECORDED_YIELD.items():
        result = call(server, "get_indicator", {"country": iso3, "indicator": CEREAL_YIELD})
        assert result["isError"] is False, result
        out = result["structuredContent"]
        Draft202012Validator(tools["get_indicator"]["outputSchema"]).validate(out)
        assert out["value"] == amount and out["year"] == 2024 and out["unit"] == "kg per hectare"
        assert out["indicator"]["id"] == CEREAL_YIELD and "not the yield of one crop" in out["note"]


def test_unknown_indicators_and_missing_fixtures_are_tool_errors():
    server = recorded_server()
    unknown = call(server, "get_indicator", {"country": "THA", "indicator": "AG.LND.AGRI.K2"})
    assert unknown["isError"] and "does not serve" in unknown["content"][0]["text"]
    missing = call(server, "get_indicator", {"country": "USA", "indicator": INDICATOR})
    assert missing["isError"] and "offline mode" in missing["content"][0]["text"]
    bad = call(server, "get_indicator", {"country": "TH", "indicator": INDICATOR})
    assert bad["isError"] and "invalid arguments" in bad["content"][0]["text"]


def test_the_client_calls_the_api_once_then_uses_its_cache(tmp_path):
    seen = []
    recorded = json.loads((FIXTURES / "SP.POP.TOTL_THA.json").read_text(encoding="utf-8"))

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json=recorded)

    client = WorldBankClient(cache_dir=tmp_path, client=httpx.Client(transport=httpx.MockTransport(handler)))
    data, origin = client.indicator("tha", INDICATOR)
    assert origin == "live" and parse_indicator(data, origin)["value"] == RECORDED["THA"]
    assert client.indicator("THA", INDICATOR)[1] == "cache"
    assert len(seen) == 1
    url = seen[0].url
    assert url.path == f"/v2/country/THA/indicator/{INDICATOR}"
    assert (url.params["format"], url.params["mrnev"]) == ("json", "1")
    assert seen[0].headers["user-agent"].startswith("helios-collective/")


def test_upstream_failures_are_tool_errors(tmp_path):
    def busy(req):
        return httpx.Response(503, text="service busy")

    live = build_server(WorldBankClient(cache_dir=tmp_path, client=httpx.Client(transport=httpx.MockTransport(busy))))
    failed = call(live, "get_indicator", {"country": "THA", "indicator": INDICATOR})
    assert failed["isError"] and "World Bank request failed" in failed["content"][0]["text"]

    def empty(req):
        return httpx.Response(200, json=[{"page": 1, "pages": 1, "total": 0}, None])

    gaps = build_server(WorldBankClient(client=httpx.Client(transport=httpx.MockTransport(empty))))
    assert "unexpected World Bank response" in call(gaps, "get_indicator", {"country": "THA", "indicator": INDICATOR})["content"][0]["text"]


def test_gateway_calls_the_stats_server_over_stdio():
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    gw = McpGateway(ledger=ledger, payloads=payloads, signer=GrantSigner(b"s" * 32))
    command, env = stdio_command(fixtures_dir=FIXTURES)
    gw.add_server(ServerConfig(alias="stats", transport="stdio", command=command, env=env))
    try:
        names = {d.name for d in gw.introspect("stats", run_id="run_s")}
        assert names == {"get_indicator", "search_indicators"}
        tool = gw.find_tool("get_indicator")
        assert tool.read_only and tool.annotations["openWorldHint"] is True
        assert tool.outputs == [{"param": "", "type": "stat:Indicator"}]
        grant = gw.mint_grant(run_id="run_s", tool_refs=[tool.tool_ref])
        result = gw.call_tool(grant, tool.tool_ref, {"country": "LAO", "indicator": INDICATOR}, run_id="run_s",
                              actor=ActorRef(kind="agent", id="agt_stats_test"))
        assert result.structured["value"] == RECORDED["LAO"]
        call_event = next(e for e in ledger.events("run_s") if e.type == "tool.call")
        assert call_event.cost.usd == 0
    finally:
        gw.close()
    assert ledger.verify_run("run_s", payloads=payloads).ok
