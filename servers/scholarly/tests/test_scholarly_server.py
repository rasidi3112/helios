import json
import threading
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from jsonschema import Draft202012Validator

from helios_core.ids import new_id
from helios_core.mcp import HELIOS_COST, META_PROTOCOL_VERSION, request
from helios_core.mcp_server import ToolInputError
from helios_gateway import GrantSigner, McpGateway, ServerConfig
from helios_models import BudgetLedger
from helios_prov import ActorRef, InMemoryLedger, InMemoryPayloadStore
from helios_scholarly import (
    OpenAlexClient,
    abstract_text,
    build_server,
    fixture_name,
    normalize_work,
    stdio_command,
    work_ref,
)
from helios_scholarly.openalex import WORK_FIELDS

FIXTURES = Path(__file__).parent / "fixtures"
META = {"_meta": {META_PROTOCOL_VERSION: "2026-07-28"}}
VIENTIANE = "drought adaptation rice farmers Vientiane"
SEARCH_PARAMS = {"search": VIENTIANE, "per-page": "5", "select": WORK_FIELDS}
DOI = "10.1038/s41598-021-88405-2"
AGENT = ActorRef(kind="agent", id="agt_scholarly_test")


def recorded():
    return build_server(OpenAlexClient(fixtures_dir=FIXTURES))


def call(server, tool, args):
    return server.handle(request(1, "tools/call", {**META, "name": tool, "arguments": args}))["result"]


def schemas(server):
    return {t["name"]: t["outputSchema"] for t in server.handle(request(1, "tools/list", META))["result"]["tools"]}


def raw(path, params):
    return json.loads((FIXTURES / fixture_name(path, params)).read_text(encoding="utf-8"))["response"]


def test_search_works_from_a_recorded_response():
    server = recorded()
    result = call(server, "search_works", {"query": VIENTIANE, "limit": 5})
    assert result["isError"] is False
    out = result["structuredContent"]
    Draft202012Validator(schemas(server)["search_works"]).validate(out)
    assert out["total"] == 549 and len(out["works"]) == 5 and out["origin"] == "fixture"
    work = {w["id"]: w for w in out["works"]}["W3159163914"]
    assert work["title"] == "Future rice farming threatened by drought in the Lower Mekong Basin"
    assert (work["year"], work["venue"], work["doi"]) == (2021, "Scientific Reports", DOI)
    assert work["cited_by_count"] == 103 and work["authors"] and work["author_count"] >= len(work["authors"])
    assert out["license"] == "CC0-1.0" and out["request"].startswith("https://api.openalex.org/works?search=")
    assert result["_meta"][HELIOS_COST] == {"usd": "0", "basis": "fixture"}


def test_get_work_by_doi_rebuilds_the_abstract():
    server = recorded()
    result = call(server, "get_work", {"work_id": f"https://doi.org/{DOI.upper()}"})
    out = result["structuredContent"]
    Draft202012Validator(schemas(server)["get_work"]).validate(out)
    assert out["work"]["id"] == "W3159163914" and out["work"]["doi"] == DOI
    full = abstract_text(raw(f"/works/doi:{DOI}", {"select": WORK_FIELDS + ",abstract_inverted_index"})
                         ["abstract_inverted_index"])
    assert full and out["work"]["abstract"] == full[:1500].rstrip()
    assert out["work"]["abstract_truncated"] is (len(full) > 1500)
    assert "not part of OpenAlex's CC0 release" in out["note"]
    assert result["_meta"][HELIOS_COST]["usd"] == "0"


def test_normalization_handles_markup_dois_and_missing_fields():
    w = normalize_work({"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1/ABC",
                        "display_name": "<i>Oryza  sativa</i> &amp; drought",
                        "authorships": [{"author": {"display_name": "A. Author"}}, {"author": {}}],
                        "cited_by_count": None})
    assert w["id"] == "W1" and w["title"] == "Oryza sativa & drought" and w["doi"] == "10.1/ABC"
    assert w["authors"] == ["A. Author"] and w["author_count"] == 1 and w["cited_by_count"] == 0
    assert w["venue"] is None and w["open_access"] == {"is_oa": False, "url": None} and "abstract" not in w
    assert abstract_text({"Rice": [0], "farmers": [1, 3], "and": [2]}) == "Rice farmers and farmers"
    assert work_ref("w123") == "W123" and work_ref("https://openalex.org/W9") == "W9"
    assert work_ref("doi:10.1038/S41598") == "doi:10.1038/s41598"
    with pytest.raises(ToolInputError):
        work_ref("not an id")


def test_live_calls_report_openalex_cost_and_keep_the_key_out_of_results_and_cache(tmp_path):
    recorded_body = raw("/works", SEARCH_PARAMS)
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        body = {**recorded_body, "meta": {**recorded_body["meta"], "notice": "An AI agent can get a key for its user..."}}
        return httpx.Response(200, json=body, headers={"x-ratelimit-cost-usd": "0.001"})

    client = OpenAlexClient(cache_dir=tmp_path, api_key="example-openalex-key",
                            client=httpx.Client(transport=httpx.MockTransport(handler)))
    server = build_server(client)
    first = call(server, "search_works", {"query": VIENTIANE})
    assert first["_meta"][HELIOS_COST] == {"usd": "0.001", "basis": "live"}
    assert first["structuredContent"]["origin"] == "live" and first["structuredContent"]["total"] == 549
    assert seen[0].url.params["api_key"] == "example-openalex-key"
    assert seen[0].headers["user-agent"].startswith("helios-collective/")
    second = call(server, "search_works", {"query": VIENTIANE})
    assert second["_meta"][HELIOS_COST] == {"usd": "0", "basis": "cache"} and len(seen) == 1

    everything = json.dumps([first, second]) + "".join(p.read_text(encoding="utf-8") for p in tmp_path.iterdir())
    assert "example-openalex-key" not in everything
    assert "An AI agent" not in everything


def test_upstream_problems_are_tool_errors_with_their_cost(tmp_path):
    def limited(req):
        return httpx.Response(429, headers={"retry-after": "40"}, json={"error": "Rate limit exceeded"})

    busy = build_server(OpenAlexClient(cache_dir=tmp_path, client=httpx.Client(transport=httpx.MockTransport(limited))))
    r = call(busy, "search_works", {"query": VIENTIANE})
    assert r["isError"] and "HTTP 429" in r["content"][0]["text"] and "retry after 40 s" in r["content"][0]["text"]
    assert HELIOS_COST not in (r.get("_meta") or {})

    offline = call(recorded(), "search_works", {"query": "a search nobody recorded"})
    assert offline["isError"] and "offline mode" in offline["content"][0]["text"]
    assert offline["_meta"][HELIOS_COST] == {"usd": "0", "basis": "not_sent"}

    backwards = call(recorded(), "search_works", {"query": VIENTIANE, "from_year": 2020, "to_year": 2010})
    assert backwards["isError"] and "from_year is after to_year" in backwards["content"][0]["text"]

    def missing(req):
        return httpx.Response(404, json={"error": "not found"})

    gone = build_server(OpenAlexClient(client=httpx.Client(transport=httpx.MockTransport(missing))))
    assert "no record" in call(gone, "get_work", {"work_id": "W1"})["content"][0]["text"]
    assert "work_id must be" in call(recorded(), "get_work", {"work_id": "nonsense"})["content"][0]["text"]


def test_gateway_settles_the_reported_cost_against_the_run_budget():
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    budget = BudgetLedger(ledger)
    gw = McpGateway(ledger=ledger, payloads=payloads, signer=GrantSigner(b"s" * 32))
    gw.add_server(ServerConfig(alias="scholarly", transport="inprocess", handler=recorded().handle))
    run_id = new_id("run")
    tools = {d.name: d for d in gw.introspect("scholarly", run_id=run_id)}
    search = tools["search_works"]
    assert search.read_only and search.annotations["openWorldHint"] is True and search.data_license == "CC0-1.0"
    assert search.cost["usd_per_call"] == 0.001 and search.outputs[0]["type"] == "bib:WorkRecord"
    assert tools["get_work"].inputs == [{"param": "/properties/work_id", "type": "bib:WorkId"}]
    grant = gw.mint_grant(run_id=run_id, tool_refs=[d.tool_ref for d in tools.values()])
    node = budget.allocate(None, "run", "0.01", run_id=run_id)
    r = gw.call_tool(grant, search.tool_ref, {"query": VIENTIANE, "limit": 5}, run_id=run_id, actor=AGENT,
                     budget=budget, budget_node=node)
    assert r.structured["total"] == 549
    event = next(e for e in ledger.events(run_id) if e.id == r.event_id)
    assert event.activity["cost_basis"] == "reported" and event.cost.usd == Decimal("0")
    assert budget.remaining(node) == Decimal("0.01")
    assert ledger.verify_run(run_id, payloads=payloads).ok


def test_gateway_calls_the_scholarly_server_over_stdio(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-for-tool-servers")
    command, env = stdio_command(fixtures_dir=FIXTURES)
    assert "ANTHROPIC_API_KEY" not in env
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    gw = McpGateway(ledger=ledger, payloads=payloads, signer=GrantSigner(b"s" * 32))
    gw.add_server(ServerConfig(alias="scholarly", transport="stdio", command=command, env=env))
    try:
        assert {d.name for d in gw.introspect("scholarly", run_id="run_s")} == {"search_works", "get_work"}
        tool = gw.find_tool("get_work")
        grant = gw.mint_grant(run_id="run_s", tool_refs=[tool.tool_ref])
        result = gw.call_tool(grant, tool.tool_ref, {"work_id": DOI}, run_id="run_s", actor=AGENT)
        assert result.structured["work"]["id"] == "W3159163914"
    finally:
        gw.close()
    assert ledger.verify_run("run_s", payloads=payloads).ok


def test_gateway_reads_the_reported_cost_over_streamable_http():
    httpd = recorded().http_server("127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    gw = McpGateway(ledger=ledger, payloads=payloads, signer=GrantSigner(b"s" * 32))
    gw.add_server(ServerConfig(alias="scholarly", transport="http", url=f"http://127.0.0.1:{httpd.server_address[1]}/mcp"))
    try:
        assert {d.name for d in gw.introspect("scholarly", run_id="run_h")} == {"search_works", "get_work"}
        tool = gw.find_tool("search_works")
        grant = gw.mint_grant(run_id="run_h", tool_refs=[tool.tool_ref])
        result = gw.call_tool(grant, tool.tool_ref, {"query": VIENTIANE}, run_id="run_h", actor=AGENT)
        assert result.structured["total"] == 549
        event = next(e for e in ledger.events("run_h") if e.id == result.event_id)
        assert event.activity["mode"] == "stateless" and event.activity["cost_basis"] == "reported"
    finally:
        gw.close()
        httpd.shutdown()
        httpd.server_close()
