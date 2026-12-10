from __future__ import annotations

import argparse
import os
import re
import sys
from decimal import Decimal

from helios_gateway import McpGateway, ServerConfig
from helios_models import BudgetLedger, FakeAdapter, ModelBinding, ModelRouter
from helios_orchestrator.lookup import format_result, run_place_lookup
from helios_prov import FilesystemPayloadStore, open_ledger

ENV = os.environ
DEFAULT_DB = ENV.get("HELIOS_DATABASE_URL", "sqlite:///.helios/ledger.sqlite")
DEFAULT_PAYLOADS = ENV.get("HELIOS_PAYLOAD_DIR", ".helios/payloads")
RUN_ID = re.compile(r"run_[0-9A-HJKMNP-TV-Z]{26}")


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", default=DEFAULT_DB, help="ledger URL: sqlite:///path, postgresql://…, or memory://")
    parser.add_argument("--payloads", default=DEFAULT_PAYLOADS, help="payload directory")
    parser.add_argument("--geo-url", default=ENV.get("HELIOS_GEO_URL"),
                        help="geo server Streamable HTTP endpoint (default: $HELIOS_GEO_URL, else start it over stdio)")
    parser.add_argument("--model", default=ENV.get("HELIOS_MODEL"),
                        help="optional model step: claude-opus-5-5 | openai:<model>@<base_url> | fake:demo")
    parser.add_argument("--effort", default=ENV.get("HELIOS_EFFORT", "low"), help="Claude effort level (default: low)")
    parser.add_argument("--budget", type=Decimal, default=Decimal(ENV.get("HELIOS_BUDGET_USD", "1.00")),
                        help="run budget in USD (default: 1.00)")
    parser.add_argument("--tenant", default=ENV.get("HELIOS_TENANT", "local"))
    parser.add_argument("--json", action="store_true", help="print the result as JSON")


def _geo(gateway: McpGateway, url: str | None) -> str:
    if url:
        gateway.add_server(ServerConfig(alias="geo", transport="http", url=url))
        return "Streamable HTTP"
    from helios_geo import stdio_command

    command, env = stdio_command()
    gateway.add_server(ServerConfig(alias="geo", transport="stdio", command=command, env=env))
    return "stdio"


def _router(args: argparse.Namespace, ledger, payloads, budget: BudgetLedger) -> tuple[ModelRouter | None, ModelBinding | None]:
    if not args.model:
        return None, None
    binding = ModelBinding.parse(args.model, effort=args.effort)
    adapters = {"fake": FakeAdapter(text="(offline demo: no model was called)")} if binding.provider == "fake" else None
    return ModelRouter(ledger=ledger, payloads=payloads, budget=budget, tenant_id=args.tenant, adapters=adapters), binding


def lookup_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m helios_orchestrator",
                                     description="Resolve a place name through the geo MCP server, with full "
                                                 "provenance. For a full inquiry, use the 'inquiry' subcommand.")
    parser.add_argument("place", help='place name, e.g. "Khon Kaen", "ขอนแก่น" or "Vientiane, Laos"')
    _common(parser)
    args = parser.parse_args(argv)

    ledger = open_ledger(args.db)
    payloads = FilesystemPayloadStore(args.payloads)
    gateway = McpGateway(ledger=ledger, payloads=payloads, tenant_id=args.tenant)
    transport = _geo(gateway, args.geo_url)
    budget = BudgetLedger(ledger, tenant_id=args.tenant)
    router, binding = _router(args, ledger, payloads, budget)
    try:
        result = run_place_lookup(args.place, ledger=ledger, payloads=payloads, gateway=gateway, tenant_id=args.tenant,
                                  budget_usd=args.budget, router=router, model=binding, budget=budget)
    finally:
        gateway.close()

    print(result.to_json() if args.json else format_result(result, db_url=args.db, payload_dir=args.payloads, transport=transport))
    if not result.chain_ok:
        return 1
    return 0 if result.found else 2


def inquiry_main(argv: list[str]) -> int:
    from helios_climate import stdio_command as climate_stdio
    from helios_debate import DebateConfig
    from helios_orchestrator.inquiry import InquirySpec
    from helios_scholarly import stdio_command as scholarly_stdio
    from helios_stats import stdio_command as stats_stdio
    from helios_orchestrator.inquiry_run import format_inquiry, run_inquiry
    from helios_world import build_world_server, open_world_store

    parser = argparse.ArgumentParser(prog="python -m helios_orchestrator inquiry",
                                     description="Answer a structured inquiry with geo, climate, scholarly and statistics tools, "
                                                 "recording claims in the world model and every step in provenance.")
    parser.add_argument("question", help='e.g. "When is the rainy season in Khon Kaen?"')
    parser.add_argument("--place", action="append", default=[], help="place to study (repeatable, up to 3); "
                        "if omitted, places are found in the question")
    parser.add_argument("--deliverable", action="append", choices=["context_brief", "claims_table"],
                        help="what to produce (repeatable; default: context_brief)")
    parser.add_argument("--world", default=ENV.get("HELIOS_WORLD", "helios-demo"), help="world to fork (default: helios-demo)")
    parser.add_argument("--world-db", default=ENV.get("HELIOS_WORLD_DB_URL"),
                        help="world store URL (default: same as --db)")
    parser.add_argument("--climate-url", default=ENV.get("HELIOS_CLIMATE_URL"),
                        help="climate server Streamable HTTP endpoint (default: start it over stdio)")
    parser.add_argument("--climate-fixtures", default=ENV.get("HELIOS_CLIMATE_FIXTURES"),
                        help="serve recorded NASA POWER responses from this directory (offline)")
    parser.add_argument("--scholarly-url", default=ENV.get("HELIOS_SCHOLARLY_URL"),
                        help="scholarly server Streamable HTTP endpoint (default: start it over stdio)")
    parser.add_argument("--scholarly-fixtures", default=ENV.get("HELIOS_SCHOLARLY_FIXTURES"),
                        help="serve recorded OpenAlex responses from this directory (offline)")
    parser.add_argument("--no-scholarly", action="store_true",
                        help="do not start the scholarly server (literature questions become capability gaps)")
    parser.add_argument("--stats-url", default=ENV.get("HELIOS_STATS_URL"),
                        help="statistics server Streamable HTTP endpoint (default: start it over stdio)")
    parser.add_argument("--stats-fixtures", default=ENV.get("HELIOS_STATS_FIXTURES"),
                        help="serve recorded World Bank responses from this directory (offline)")
    parser.add_argument("--no-stats", action="store_true",
                        help="do not start the statistics server (population questions become capability gaps)")
    parser.add_argument("--debate", nargs="?", const="material", default=ENV.get("HELIOS_DEBATE", "off"),
                        choices=["off", "material", "all"],
                        help="challenge claims in a limited debate (put it after the question): 'material', the "
                             "default for a bare --debate, debates the claims that answer the question; 'all' debates "
                             "every claim")
    parser.add_argument("--locale", default=ENV.get("HELIOS_LOCALE"), metavar="LOCALE",
                        help="also write the brief in this language, e.g. th-TH (see locales/); the claims stay as they are")
    parser.add_argument("--audience", default=None,
                        choices=["farmer", "extension_worker", "program_staff", "policy_maker", "researcher", "student",
                                 "general"],
                        help="who the localized brief is for (adapts units; e.g. farmer adds water per rai)")
    parser.add_argument("--localize-with-model", action="store_true",
                        help="let --model translate sentences no template covers (each is checked before it is used)")
    parser.add_argument("--debate-config", default=ENV.get("HELIOS_DEBATE_CONFIG"), metavar="FILE",
                        help="TOML or JSON file overriding debate thresholds and switches (see helios_debate.config)")
    parser.add_argument("--no-refine", action="store_true",
                        help="do not refine contested claims into new versions that state their conditions")
    parser.add_argument("--debate-with-model", action="store_true",
                        help="add --model's own arguments to the debate (each is citation-checked before it counts)")
    parser.add_argument("--verify-with-model", action="store_true",
                        help="ask --model for a second opinion on claims the citation rules cannot fully verify")
    parser.add_argument("--run-id", default=None, help="use this run id (run_<26-char ULID>) instead of a new one; "
                        "lets a caller such as the web API know the id before the run ends")
    _common(parser)
    args = parser.parse_args(argv)
    if args.run_id is not None and not RUN_ID.fullmatch(args.run_id):
        parser.error("--run-id must look like run_<26-char ULID>, e.g. run_01M8WX45RYSW4H98S515W9W1A2")
    world_db = args.world_db or args.db

    ledger = open_ledger(args.db)
    payloads = FilesystemPayloadStore(args.payloads)
    world_store = open_world_store(world_db, ledger=ledger, payloads=payloads, tenant_id=args.tenant)
    gateway = McpGateway(ledger=ledger, payloads=payloads, tenant_id=args.tenant)
    _geo(gateway, args.geo_url)
    if args.climate_url:
        gateway.add_server(ServerConfig(alias="climate", transport="http", url=args.climate_url))
    else:
        command, env = climate_stdio(fixtures_dir=args.climate_fixtures)
        gateway.add_server(ServerConfig(alias="climate", transport="stdio", command=command, env=env, timeout_s=90))
    if args.scholarly_url:
        gateway.add_server(ServerConfig(alias="scholarly", transport="http", url=args.scholarly_url, timeout_s=60))
    elif not args.no_scholarly:
        command, env = scholarly_stdio(fixtures_dir=args.scholarly_fixtures)
        gateway.add_server(ServerConfig(alias="scholarly", transport="stdio", command=command, env=env, timeout_s=60))
    if args.stats_url:
        gateway.add_server(ServerConfig(alias="stats", transport="http", url=args.stats_url, timeout_s=60))
    elif not args.no_stats:
        command, env = stats_stdio(fixtures_dir=args.stats_fixtures)
        gateway.add_server(ServerConfig(alias="stats", transport="stdio", command=command, env=env, timeout_s=60))
    gateway.add_server(ServerConfig(alias="world", transport="inprocess", handler=build_world_server(world_store).handle))
    budget = BudgetLedger(ledger, tenant_id=args.tenant)
    router, binding = _router(args, ledger, payloads, budget)

    if args.locale and args.locale != "en":
        from helios_l10n import load_locale

        try:
            load_locale(args.locale)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    spec = InquirySpec(question=args.question, geography=args.place, deliverables=args.deliverable or ["context_brief"],
                       world=args.world, budget_usd=args.budget)
    try:
        result = run_inquiry(spec, ledger=ledger, payloads=payloads, gateway=gateway, world_store=world_store,
                             tenant_id=args.tenant, budget=budget, router=router, model=binding, run_id=args.run_id,
                             verify_with_model=args.verify_with_model, debate=args.debate,
                             debate_with_model=args.debate_with_model, refine=False if args.no_refine else None,
                             debate_config=DebateConfig.load(args.debate_config) if args.debate_config else None,
                             locale=args.locale, audience=args.audience, localize_with_model=args.localize_with_model)
    finally:
        gateway.close()

    if args.json:
        print(result.to_json())
    else:
        print(format_inquiry(result, db_url=args.db, world_db_url=world_db, payload_dir=args.payloads))
        localized = f"context_brief@{result.locale}" if result.locale else None
        for kind, text in result.deliverables.items():
            if localized and kind == "context_brief":
                continue
            print(f"\n──── {kind} " + "─" * max(4, 60 - len(kind)) + "\n")
            print(text.rstrip())
    if result.status == "no_places":
        return 2
    return 0 if result.ok else 1


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "inquiry":
        return inquiry_main(argv[1:])
    return lookup_main(argv)


if __name__ == "__main__":
    sys.exit(main())
