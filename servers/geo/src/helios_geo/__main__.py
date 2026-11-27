from __future__ import annotations

import argparse
import sys

from helios_geo.server import build_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m helios_geo", description="Helios geo MCP server.")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8081)
    parser.add_argument("--legacy-only", action="store_true",
                        help="behave like a 2025-11-25 server (no server/discover); for fallback testing")
    args = parser.parse_args(argv)

    server = build_server(legacy_only=args.legacy_only)
    if args.transport == "stdio":
        server.serve_stdio()
        return 0
    httpd = server.http_server(args.host, args.port)
    print(f"helios-geo listening on http://{args.host}:{args.port}/mcp", file=sys.stderr, flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
