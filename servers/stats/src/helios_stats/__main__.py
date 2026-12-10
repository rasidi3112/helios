from __future__ import annotations

import argparse
import os
import sys

from helios_stats.server import build_server
from helios_stats.worldbank import WorldBankClient


def main(argv: list[str] | None = None) -> int:
    env = os.environ
    parser = argparse.ArgumentParser(prog="python -m helios_stats", description="Helios statistics MCP server.")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8085)
    parser.add_argument("--fixtures", default=env.get("HELIOS_STATS_FIXTURES"),
                        help="serve recorded World Bank responses from this directory instead of calling the API")
    parser.add_argument("--cache-dir", default=env.get("HELIOS_STATS_CACHE", ".helios/cache/worldbank"))
    args = parser.parse_args(argv)

    server = build_server(WorldBankClient(fixtures_dir=args.fixtures, cache_dir=args.cache_dir))
    if args.transport == "stdio":
        server.serve_stdio()
        return 0
    httpd = server.http_server(args.host, args.port)
    print(f"helios-stats listening on http://{args.host}:{args.port}/mcp", file=sys.stderr, flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
