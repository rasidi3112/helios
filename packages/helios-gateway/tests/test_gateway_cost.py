from decimal import Decimal

import pytest

from helios_core.ids import new_id
from helios_core.mcp import HELIOS_COST, HELIOS_SEMANTICS
from helios_core.mcp_server import McpServer, Tool, ToolReturn
from helios_gateway import GrantSigner, McpGateway, PolicyDenied, ServerConfig
from helios_models import BudgetLedger
from helios_prov import ActorRef, InMemoryLedger, InMemoryPayloadStore

AGENT = ActorRef(kind="agent", id="agt_test", role="tester")
SCHEMA = {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"], "additionalProperties": False}


def priced_server(reported: str | None) -> McpServer:
    def search(args):
        out = {"q": args["q"]}
        return ToolReturn(out, {HELIOS_COST: {"usd": reported}}) if reported is not None else out

    tool = Tool(name="search", title="Search", description="A priced search.", input_schema=SCHEMA,
                output_schema=SCHEMA, handler=search,
                annotations={"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True},
                meta={HELIOS_SEMANTICS: {"cost": {"usd_per_call": 0.001}}})
    return McpServer("priced", "0.0.1", [tool])


def setup(reported: str | None, limit: str):
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    budget = BudgetLedger(ledger)
    gateway = McpGateway(ledger=ledger, payloads=payloads, signer=GrantSigner(b"c" * 32), budget=budget)
    gateway.add_server(ServerConfig(alias="priced", transport="inprocess", handler=priced_server(reported).handle))
    run_id = new_id("run")
    (d,) = gateway.introspect("priced", run_id=run_id)
    grant = gateway.mint_grant(run_id=run_id, tool_refs=[d.tool_ref])
    node = budget.allocate(None, "run", limit, run_id=run_id)

    def call():
        return gateway.call_tool(grant, d.tool_ref, {"q": "rice"}, run_id=run_id, actor=AGENT, budget_node=node)

    return ledger, budget, run_id, node, call


def test_reported_cost_is_recorded_and_settled():
    ledger, budget, run_id, node, call = setup("0.0004", "0.01")
    event_id = call().event_id
    event = next(e for e in ledger.events(run_id) if e.id == event_id)
    assert event.activity["cost_basis"] == "reported" and event.cost.usd == Decimal("0.0004")
    assert budget.remaining(node) == Decimal("0.01") - Decimal("0.0004")


def test_declared_cost_is_used_when_the_server_reports_none():
    ledger, budget, run_id, node, call = setup(None, "0.01")
    event_id = call().event_id
    event = next(e for e in ledger.events(run_id) if e.id == event_id)
    assert event.activity["cost_basis"] == "declared" and event.cost.usd == Decimal("0.001")
    assert budget.remaining(node) == Decimal("0.009")


def test_an_exhausted_budget_stops_the_call_before_it_is_made():
    ledger, budget, run_id, node, call = setup("0.001", "0.0005")
    with pytest.raises(PolicyDenied):
        call()
    calls = [e for e in ledger.events(run_id) if e.type == "tool.call"]
    assert [e.activity["status"] for e in calls] == ["over_budget"]
    assert budget.remaining(node) == Decimal("0.0005")
