from __future__ import annotations

import argparse
import json
import os
import sys

from helios_core.mcp import HELIOS_COST, META_PROTOCOL_VERSION, PROTOCOL_VERSION, request
from helios_scholarly.openalex import OpenAlexClient
from helios_scholarly.server import build_server


def _client(args: argparse.Namespace) -> OpenAlexClient:
    return OpenAlexClient(fixtures_dir=args.fixtures, cache_dir=args.cache_dir or None,
                          api_key=os.environ.get("OPENALEX_API_KEY") or None)


def _options(parser: argparse.ArgumentParser) -> None:
    env = os.environ
    parser.add_argument("--fixtures", default=env.get("HELIOS_SCHOLARLY_FIXTURES"),
                        help="serve recorded OpenAlex responses from this directory instead of calling the API")
    parser.add_argument("--cache-dir", default=env.get("HELIOS_SCHOLARLY_CACHE", ".helios/cache/openalex"),
                        help="cache live responses here (pass '' to disable)")


def search_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m helios_scholarly search", description="Search OpenAlex once.")
    parser.add_argument("query")
    parser.add_argument("--limit", type=int, default=5)
    _options(parser)
    args = parser.parse_args(argv)
    client = _client(args)
    server = build_server(client)
    reply = server.handle(request(1, "tools/call", {"_meta": {META_PROTOCOL_VERSION: PROTOCOL_VERSION},
                                                    "name": "search_works",
                                                    "arguments": {"query": args.query, "limit": args.limit}}))
    result = reply["result"]
    cost = (result.get("_meta") or {}).get(HELIOS_COST)
    print(f"mode: {client.mode} · cost: {cost}", file=sys.stderr)
    if result["isError"]:
        print(result["content"][0]["text"], file=sys.stderr)
        return 1
    print(json.dumps(result["structuredContent"], ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "search":
        return search_main(argv[1:])
    parser = argparse.ArgumentParser(prog="python -m helios_scholarly",
                                     description="Helios scholarly MCP server: OpenAlex search and lookup.")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8084)
    parser.add_argument("--legacy-only", action="store_true", help="behave like a 2025-11-25 server")
    _options(parser)
    args = parser.parse_args(argv)

    server = build_server(_client(args), legacy_only=args.legacy_only)
    if args.transport == "stdio":
        server.serve_stdio()
        return 0
    httpd = server.http_server(args.host, args.port)
    print(f"helios-scholarly listening on http://{args.host}:{args.port}/mcp", file=sys.stderr, flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
