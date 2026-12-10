from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from helios_api.app import DEFAULT_WEB_DIR, Settings, create_app

ENV = os.environ


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m helios_api",
                                     description="Serve the Helios inquiry API and the web UI. Each inquiry runs "
                                                 "'python -m helios_orchestrator inquiry' with the options below.")
    parser.add_argument("--host", default=ENV.get("HELIOS_API_HOST", "127.0.0.1"),
                        help="address to listen on (default: 127.0.0.1; the API has no authentication)")
    parser.add_argument("--port", type=int, default=int(ENV.get("HELIOS_API_PORT", "8000")))
    parser.add_argument("--climate-fixtures", default=ENV.get("HELIOS_CLIMATE_FIXTURES"),
                        help="serve recorded NASA POWER responses from this directory (offline)")
    parser.add_argument("--scholarly-fixtures", default=ENV.get("HELIOS_SCHOLARLY_FIXTURES"),
                        help="serve recorded OpenAlex responses from this directory (offline)")
    parser.add_argument("--stats-fixtures", default=ENV.get("HELIOS_STATS_FIXTURES"),
                        help="serve recorded World Bank responses from this directory (offline)")
    parser.add_argument("--db", default=None, help="ledger URL (default: the CLI's, $HELIOS_DATABASE_URL or "
                                                   "sqlite:///.helios/ledger.sqlite)")
    parser.add_argument("--payloads", default=None, help="payload directory (default: the CLI's, "
                                                         "$HELIOS_PAYLOAD_DIR or .helios/payloads)")
    parser.add_argument("--web-dir", type=Path, default=DEFAULT_WEB_DIR, help="static UI directory (default: web/)")
    parser.add_argument("--runs-dir", type=Path, default=ENV.get("HELIOS_API_RUNS_DIR"),
                        help="where finished runs are saved, so run links work after a restart (default: "
                             "$HELIOS_API_RUNS_DIR, else api-runs/ next to the payload directory)")
    parser.add_argument("--timeout", type=float, default=300.0, help="seconds one inquiry may take (default: 300)")
    args = parser.parse_args(argv)

    import uvicorn

    payload_dir = Path(args.payloads or ENV.get("HELIOS_PAYLOAD_DIR") or ".helios/payloads")
    runs_dir = Path(args.runs_dir) if args.runs_dir else payload_dir.parent / "api-runs"
    settings = Settings(climate_fixtures=args.climate_fixtures, scholarly_fixtures=args.scholarly_fixtures,
                        stats_fixtures=args.stats_fixtures,
                        db=args.db, payloads=args.payloads, web_dir=args.web_dir, runs_dir=runs_dir,
                        timeout_s=args.timeout)
    if not args.web_dir.is_dir():
        print(f"note: {args.web_dir} not found; serving the API only", file=sys.stderr)
    uvicorn.run(create_app(settings), host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
