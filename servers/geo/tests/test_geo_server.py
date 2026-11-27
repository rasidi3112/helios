import threading

import httpx
import pytest
from jsonschema import Draft202012Validator

from helios_core.mcp import (
    HEADER_MISMATCH,
    INVALID_PARAMS,
    META_PROTOCOL_VERSION,
    META_SERVER_INFO,
    METHOD_NOT_FOUND,
    UNSUPPORTED_PROTOCOL_VERSION,
    request,
)
from helios_gateway import GrantSigner, McpGateway, ServerConfig
from helios_geo import SERVER_NAME, Gazetteer, build_server, stdio_command
from helios_prov import ActorRef, InMemoryLedger, InMemoryPayloadStore

META = {"_meta": {META_PROTOCOL_VERSION: "2026-07-28"}}
AGENT = ActorRef(kind="agent", id="agt_geo_test")


def rpc(server, method, params=None, msg_id=1):
    return server.handle(request(msg_id, method, {**META, **(params or {})}))


@pytest.mark.parametrize("query,area_id,kind", [
    ("Khon Kaen", "iso3166-2:TH-40", "exact"),
    ("ขอนแก่น", "iso3166-2:TH-40", "alias"),
    ("khon kaen, Thailand", "iso3166-2:TH-40", "exact"),
    ("Hà Nội", "iso3166-2:VN-HN", "alias"),
    ("Hà Noi", "iso3166-2:VN-HN", "accent_insensitive"),
    ("Cuzco", "iso3166-2:PE-CUS", "alias"),
    ("Savanna", "iso3166-2:LA-SV", "prefix"),
])
def test_gazetteer_matching(query, area_id, kind):
    best = Gazetteer.load().search(query)[0]
    assert (best.area["id"], best.kind) == (area_id, kind)


@pytest.mark.parametrize("text,ids", [
    ("When is the rainy season in Khon Kaen?", ["iso3166-2:TH-40"]),
    ("ฝนตกช่วงไหนที่ขอนแก่น", ["iso3166-2:TH-40"]),
    ("Compare Vientiane and Khon Kaen", ["iso3166-2:LA-VT", "iso3166-2:TH-40"]),
    ("Mùa mưa ở Cần Thơ", ["iso3166-2:VN-CT"]),
    ("A DIY guide to irrigation", []),
    ("Is it rainy in Khon Kaenville?", []),
])
def test_find_places_in_text(text, ids):
    assert [a["id"] for a, _, _ in Gazetteer.load().find_in_text(text)] == ids


def test_gazetteer_filters_and_misses():
    gaz = Gazetteer.load()
    assert gaz.search("Atlantis") == []
    assert gaz.search("Khon Kaen", country="Kenya") == []
    assert gaz.search("Vientiane", country="LA")[0].area["id"] == "iso3166-2:LA-VT"
    assert gaz.search("Vientiane", country="Atlantis") == []


def test_server_discover():
    result = rpc(build_server(), "server/discover")["result"]
    assert result["resultType"] == "complete"
    assert result["supportedVersions"] == ["2026-07-28", "2025-11-25"]
    assert result["capabilities"] == {"tools": {}}
    assert result["_meta"][META_SERVER_INFO]["name"] == SERVER_NAME
    assert result["ttlMs"] > 0 and result["cacheScope"] == "public"


def test_tools_list_is_deterministic_cacheable_and_valid():
    server = build_server()
    first, second = rpc(server, "tools/list")["result"], rpc(server, "tools/list")["result"]
    assert first == second and [t["name"] for t in first["tools"]] == ["admin_to_bbox", "find_places", "resolve_place"]
    assert first["resultType"] == "complete" and first["ttlMs"] > 0
    for tool in first["tools"]:
        Draft202012Validator.check_schema(tool["inputSchema"])
        Draft202012Validator.check_schema(tool["outputSchema"])
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["_meta"]["io.github.helios-collective/semantics"]["outputs"]


def test_tools_call_results_match_their_output_schemas():
    server = build_server()
    tools = {t["name"]: t for t in rpc(server, "tools/list")["result"]["tools"]}
    found = rpc(server, "tools/call", {"name": "resolve_place", "arguments": {"name": "Khon Kaen"}})["result"]
    assert found["isError"] is False and found["resultType"] == "complete"
    Draft202012Validator(tools["resolve_place"]["outputSchema"]).validate(found["structuredContent"])
    area = found["structuredContent"]["candidates"][0]["admin_area_id"]
    box = rpc(server, "tools/call", {"name": "admin_to_bbox", "arguments": {"admin_area_id": area}})["result"]
    Draft202012Validator(tools["admin_to_bbox"]["outputSchema"]).validate(box["structuredContent"])
    assert box["structuredContent"]["bbox"]["min_lon"] < box["structuredContent"]["bbox"]["max_lon"]


def test_tool_input_problems_are_tool_errors():
    server = build_server()
    bad = rpc(server, "tools/call", {"name": "resolve_place", "arguments": {"name": ""}})["result"]
    assert bad["isError"] is True and "invalid arguments" in bad["content"][0]["text"]
    unknown = rpc(server, "tools/call", {"name": "admin_to_bbox", "arguments": {"admin_area_id": "iso3166-2:XX-99"}})["result"]
    assert unknown["isError"] is True and "unknown admin_area_id" in unknown["content"][0]["text"]


def test_protocol_errors():
    server = build_server()
    assert rpc(server, "tools/call", {"name": "nope", "arguments": {}})["error"]["code"] == INVALID_PARAMS
    assert rpc(server, "resources/list")["error"]["code"] == METHOD_NOT_FOUND
    wrong = server.handle(request(1, "tools/list", {"_meta": {META_PROTOCOL_VERSION: "2099-01-01"}}))
    assert wrong["error"]["code"] == UNSUPPORTED_PROTOCOL_VERSION
    legacy = server.handle(request(1, "initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {}}))
    assert legacy["result"]["protocolVersion"] == "2025-11-25"
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def run_lookup(config: ServerConfig, place: str = "Khon Kaen"):
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    gw = McpGateway(ledger=ledger, payloads=payloads, signer=GrantSigner(b"s" * 32))
    gw.add_server(config)
    try:
        gw.introspect(config.alias, run_id="run_t")
        resolve, bbox = gw.find_tool("resolve_place"), gw.find_tool("admin_to_bbox")
        grant = gw.mint_grant(run_id="run_t", tool_refs=[resolve.tool_ref, bbox.tool_ref])
        found = gw.call_tool(grant, resolve.tool_ref, {"name": place}, run_id="run_t", actor=AGENT)
        area = found.structured["candidates"][0]["admin_area_id"]
        box = gw.call_tool(grant, bbox.tool_ref, {"admin_area_id": area}, run_id="run_t", actor=AGENT)
    finally:
        gw.close()
    assert ledger.verify_run("run_t", payloads=payloads).ok
    return ledger.events("run_t"), box.structured


def test_gateway_over_stdio():
    cmd, env = stdio_command()
    events, box = run_lookup(ServerConfig(alias="geo", transport="stdio", command=cmd, env=env))
    assert box["admin_area_id"] == "iso3166-2:TH-40"
    assert [e.type for e in events] == ["capability.discovered", "policy.decision", "tool.call", "tool.call"]
    assert events[0].activity["mode"] == "stateless" and events[0].activity["protocol_version"] == "2026-07-28"


def test_gateway_falls_back_for_a_legacy_server_over_stdio():
    cmd, env = stdio_command(legacy_only=True)
    events, box = run_lookup(ServerConfig(alias="geo", transport="stdio", command=cmd, env=env), place="Vientiane")
    assert events[0].activity["mode"] == "legacy" and box["admin_area_id"] == "iso3166-2:LA-VT"


@pytest.fixture
def http_url():
    httpd = build_server().http_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/mcp"
    httpd.shutdown()
    httpd.server_close()


def test_gateway_over_streamable_http(http_url):
    events, box = run_lookup(ServerConfig(alias="geo", transport="http", url=http_url), place="กรุงเทพมหานคร")
    assert box["admin_area_id"] == "iso3166-2:TH-10"
    assert events[0].activity["mode"] == "stateless"


def test_http_transport_rules(http_url):
    base = http_url.rsplit("/", 1)[0]
    assert httpx.get(base + "/healthz").text == "ok"
    assert httpx.get(http_url).status_code == 405
    body = request(1, "tools/list", META)
    no_header = httpx.post(http_url, json=body)
    assert no_header.json()["error"]["code"] == HEADER_MISMATCH
    ok = httpx.post(http_url, json=body, headers={"Mcp-Method": "tools/list"})
    assert len(ok.json()["result"]["tools"]) == 3
    assert httpx.post(http_url, json=body, headers={"Mcp-Method": "tools/list", "Origin": "https://evil.example"}).status_code == 403
