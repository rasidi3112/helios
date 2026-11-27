from __future__ import annotations

import argparse
import os
import sys

from helios_prov.ledger import open_ledger
from helios_prov.payloads import FilesystemPayloadStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m helios_prov", description="Inspect and verify provenance runs.")
    parser.add_argument("command", choices=["verify", "show"])
    parser.add_argument("run_id")
    parser.add_argument("--type", action="append", dest="types", metavar="TYPE",
                        help="show: only events of this type, or of this prefix with a trailing dot, e.g. "
                             "debate.closed or debate. (repeatable)")
    parser.add_argument("--db", default=os.environ.get("HELIOS_DATABASE_URL", "sqlite:///.helios/ledger.sqlite"),
                        help="ledger URL (default: $HELIOS_DATABASE_URL or sqlite:///.helios/ledger.sqlite)")
    parser.add_argument("--payloads", default=os.environ.get("HELIOS_PAYLOAD_DIR", ".helios/payloads"),
                        help="payload directory to check (default: $HELIOS_PAYLOAD_DIR or .helios/payloads)")
    args = parser.parse_args(argv)

    ledger = open_ledger(args.db)
    if args.command == "show":
        for ev in ledger.events(args.run_id):
            if args.types and not any(ev.type == t or (t.endswith(".") and ev.type.startswith(t)) for t in args.types):
                continue
            usd = ev.cost.usd if ev.cost else 0
            line = f"{ev.seq:>3}  {ev.type:<22} {ev.actor.kind}:{ev.actor.id:<28} ${usd}  {ev.event_hash[:19]}…"
            summary = ev.activity.get("summary") if isinstance(ev.activity, dict) else None
            print(f"{line}  {summary}" if summary else line)
        return 0

    report = ledger.verify_run(args.run_id, payloads=FilesystemPayloadStore(args.payloads))
    if report.ok:
        print(f"OK  run {args.run_id}: {report.events} events, chain intact, payloads present; head {report.head_hash}")
        return 0
    print(f"FAILED  run {args.run_id}: {len(report.errors)} problem(s)", file=sys.stderr)
    for err in report.errors:
        print(f"  - {err}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
