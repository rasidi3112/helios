from __future__ import annotations

import argparse
import os
import sys

from helios_climate.power import PowerClient
from helios_climate.server import build_server


def main(argv: list[str] | None = None) -> int:
    env = os.environ
    parser = argparse.ArgumentParser(prog="python -m helios_climate", description="Helios climate MCP server.")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8083)
    parser.add_argument("--fixtures", default=env.get("HELIOS_CLIMATE_FIXTURES"),
                        help="serve recorded responses from this directory instead of calling NASA POWER")
    parser.add_argument("--cache-dir", default=env.get("HELIOS_CLIMATE_CACHE", ".helios/cache/power"))
    parser.add_argument("--legacy-only", action="store_true", help="behave like a 2025-11-25 server")
    args = parser.parse_args(argv)

    server = build_server(PowerClient(fixtures_dir=args.fixtures, cache_dir=args.cache_dir), legacy_only=args.legacy_only)
    if args.transport == "stdio":
        server.serve_stdio()
        return 0
    httpd = server.http_server(args.host, args.port)
    print(f"helios-climate listening on http://{args.host}:{args.port}/mcp", file=sys.stderr, flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
