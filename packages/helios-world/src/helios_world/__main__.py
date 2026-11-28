from __future__ import annotations

import argparse
import os
import sys

from helios_world.resources import build_world_server
from helios_world.store import WorldError, open_world_store


def main(argv: list[str] | None = None) -> int:
    env = os.environ
    default_db = env.get("HELIOS_WORLD_DB_URL") or env.get("HELIOS_DATABASE_URL") or "sqlite:///.helios/ledger.sqlite"
    parser = argparse.ArgumentParser(prog="python -m helios_world", description="Inspect, verify or serve world models.")
    parser.add_argument("--db", default=default_db, help="world store URL (default: $HELIOS_WORLD_DB_URL, "
                        "$HELIOS_DATABASE_URL, or sqlite:///.helios/ledger.sqlite)")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("log", "list commits"), ("show", "list claims"), ("verify", "check hashes and invariants")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("world")
        p.add_argument("--ref", default="main", help="branch name or commit hash (default: main)")
        if name == "show":
            p.add_argument("--debates", action="store_true",
                           help="also print each claim's debates: every argument, answer and verdict")
    serve = sub.add_parser("serve", help="serve worlds as MCP resources")
    serve.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8082)
    args = parser.parse_args(argv)

    store = open_world_store(args.db)
    try:
        if args.command == "serve":
            server = build_world_server(store)
            if args.transport == "stdio":
                server.serve_stdio()
            else:
                httpd = server.http_server(args.host, args.port)
                print(f"helios-world listening on http://{args.host}:{args.port}/mcp", file=sys.stderr, flush=True)
                try:
                    httpd.serve_forever()
                except KeyboardInterrupt:
                    pass
                finally:
                    httpd.server_close()
            return 0
        if args.command == "log":
            for c in store.log(args.world, args.ref):
                ops = ", ".join(op.op for op in c.patch.ops)
                print(f"{c.hex[:12]}  {c.created_at:%Y-%m-%d %H:%M:%S}  {c.author.kind}:{c.author.id}  {c.message}  [{ops}]")
            return 0
        if args.command == "show":
            state = store.state(args.world, args.ref)
            print(f"{args.world}@{args.ref} = {state.commit}  ({len(state.claims)} claims, {len(state.evidence)} evidence)")
            for c in sorted(state.claims.values(), key=lambda c: c.id):
                print(f"  {c.id} v{c.version} [{c.status}] {c.statement}")
                print(f"      evidence: {', '.join(c.evidence)}")
                checked, debated = state.verification(c.id), state.debate(c.id)
                if checked or debated:
                    print(f"      citations: {checked.verdict if checked else 'unchecked'}"
                          + (f" · debate: {debated.verdict} ({len(debated.open_attacks)} open challenge"
                             f"{'' if len(debated.open_attacks) == 1 else 's'})" if debated else "")
                          + (f" · refined from v{c.version - 1} after {c.refined_from_debate}"
                             if c.refined_from_debate else ""))
                if args.debates:
                    for d in state.debate_history(c.id):
                        _print_debate(d)
            return 0
        report = store.verify(args.world, args.ref)
        if report.ok:
            print(f"OK  {args.world}@{args.ref}: {report.commits} commits, {report.claims} claims, head {report.head}")
            return 0
        print(f"FAILED  {args.world}@{args.ref}: {len(report.errors)} problem(s)", file=sys.stderr)
        for err in report.errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    except WorldError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close()


def _print_debate(d) -> None:
    led_to = f" → refined into v{d.refinement.rsplit('@', 1)[1]}" if d.refinement else ""
    print(f"      debate {d.id} on v{d.claim_version}: {d.verdict.replace('_', ' ')}{led_to} ({d.debater}, {d.method})")
    for a in d.arguments:
        kind = f"{a.kind} · {a.attack_type}" if a.attack_type else (f"{a.response} of {a.responds_to}" if a.responds_to else a.kind)
        flags = [x for x in (a.citation, getattr(a, "strength", None), "dismissed" if a.dismissed else None) if x]
        print(f"        r{a.round} {a.id} {kind} [{', '.join(flags)}] {a.rule or 'model'}: {a.statement}")
    for note in d.notes:
        print(f"        note: {note}")


if __name__ == "__main__":
    raise SystemExit(main())
