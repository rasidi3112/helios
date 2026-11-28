import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

from helios_gateway import McpGateway, ServerConfig
from helios_geo import build_server
from helios_models import PRICES, BudgetLedger, FakeAdapter, ModelBinding, ModelRouter, TokenUsage
from helios_orchestrator import format_result, run_place_lookup
from helios_prov import InMemoryLedger, InMemoryPayloadStore

REPO = Path(__file__).resolve().parents[3]
SRC_DIRS = [REPO / p for p in ("packages/helios-core/src", "packages/helios-prov/src", "packages/helios-models/src",
                               "packages/helios-gateway/src", "packages/helios-orchestrator/src", "servers/geo/src")]


def setup(with_model: bool = False):
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    gateway = McpGateway(ledger=ledger, payloads=payloads)
    gateway.add_server(ServerConfig(alias="geo", transport="inprocess", handler=build_server().handle))
    budget = BudgetLedger(ledger)
    router = model = None
    if with_model:
        fake = FakeAdapter(text="Khon Kaen is a province in Northeast Thailand (approximate coordinates).",
                           usage=TokenUsage(input_tokens=400, output_tokens=100))
        router = ModelRouter(ledger=ledger, payloads=payloads, budget=budget, adapters={"fake": fake},
                             prices={"fake-opus": PRICES["claude-opus-5-5"]})
        model = ModelBinding("fake", "fake-opus")
    return ledger, payloads, gateway, budget, router, model


def test_place_lookup_end_to_end_with_model_step():
    ledger, payloads, gateway, budget, router, model = setup(with_model=True)
    result = run_place_lookup("Khon Kaen", ledger=ledger, payloads=payloads, gateway=gateway,
                              router=router, model=model, budget=budget)
    assert result.found and result.area["admin_area_id"] == "iso3166-2:TH-40"
    assert result.bbox == {"min_lon": 101.73, "min_lat": 15.67, "max_lon": 103.27, "max_lat": 17.10}
    assert result.server["protocol_version"] == "2026-07-28" and result.server["mode"] == "stateless"
    assert [e.type for e in ledger.events(result.run_id)] == [
        "capability.discovered", "plan.compiled", "policy.decision", "tool.call", "tool.call", "model.call", "budget.charge",
    ]
    assert result.model_usd == Decimal("0.003600") and result.tool_usd == Decimal("0")
    assert result.total_usd == Decimal("0.003600") and result.budget_remaining_usd == Decimal("0.996400")
    assert result.chain_ok and result.events == 7
    traces = {e.trace.traceparent for e in ledger.events(result.run_id) if e.trace}
    assert len(traces) == 1
    text = format_result(result, db_url="memory://", payload_dir="(memory)", transport="in-process")
    assert "chain verified" in text and "$0.003600" in text


def test_unknown_place_still_produces_a_verified_record():
    ledger, payloads, gateway, budget, *_ = setup()
    result = run_place_lookup("Atlantis", ledger=ledger, payloads=payloads, gateway=gateway, budget=budget)
    assert not result.found and result.tool_calls == 1 and result.chain_ok


def test_cli_runs_the_demo_and_the_audit(tmp_path):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, SRC_DIRS))}
    db, pdir = f"sqlite:///{tmp_path / 'ledger.sqlite'}", str(tmp_path / "payloads")
    demo = subprocess.run(
        [sys.executable, "-m", "helios_orchestrator", "ขอนแก่น", "--db", db, "--payloads", pdir, "--model", "fake:demo", "--json"],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert demo.returncode == 0, demo.stderr
    result = json.loads(demo.stdout)
    assert result["area"]["admin_area_id"] == "iso3166-2:TH-40" and result["chain_ok"] and result["model_calls"] == 1

    audit = subprocess.run([sys.executable, "-m", "helios_prov", "verify", result["run_id"], "--db", db, "--payloads", pdir],
                           capture_output=True, text=True, env=env, timeout=60)
    assert audit.returncode == 0, audit.stderr
    assert f"OK  run {result['run_id']}: 7 events" in audit.stdout
