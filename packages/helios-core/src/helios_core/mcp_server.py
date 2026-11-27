from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Protocol, TextIO

from jsonschema import Draft202012Validator

from helios_core.mcp import (
    HEADER_MISMATCH,
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    LEGACY_COMPATIBLE,
    LEGACY_PROTOCOL_VERSION,
    META_PROTOCOL_VERSION,
    META_SERVER_INFO,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    PROTOCOL_VERSION,
    UNSUPPORTED_PROTOCOL_VERSION,
    McpError,
    error_response,
    response,
)


class ToolError(Exception):
    def __init__(self, message: str, *, meta: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.meta = meta


class ToolInputError(ToolError):
    ...


class ResourceNotFound(LookupError):
    ...


@dataclass
class ToolReturn:
    structured: Any
    meta: dict[str, Any] | None = None


@dataclass
class ResourceRead:
    contents: list[dict[str, Any]]
    ttl_ms: int
    cache_scope: str = "private"


class ResourceProvider(Protocol):
    def list_resources(self) -> list[dict[str, Any]]: ...

    def list_templates(self) -> list[dict[str, Any]]: ...

    def read(self, uri: str) -> ResourceRead: ...


@dataclass
class Tool:
    name: str
    title: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None
    handler: Callable[[dict[str, Any]], Any]
    annotations: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] | None = None

    def definition(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name, "title": self.title, "description": self.description,
                             "inputSchema": self.input_schema, "annotations": self.annotations}
        if self.output_schema is not None:
            d["outputSchema"] = self.output_schema
        if self.meta:
            d["_meta"] = self.meta
        return d


class McpServer:
    def __init__(self, name: str, version: str, tools: list[Tool], *, title: str | None = None,
                 list_ttl_ms: int = 300_000, cache_scope: str = "public", legacy_only: bool = False,
                 resources: ResourceProvider | None = None, log: TextIO | None = None) -> None:
        self.name, self.version, self.title = name, version, title
        self.tools = {t.name: t for t in tools}
        self.resources = resources
        self.list_ttl_ms, self.cache_scope = list_ttl_ms, cache_scope
        self.legacy_only = legacy_only
        self._log = log or sys.stderr
        self._validators = {t.name: Draft202012Validator(t.input_schema) for t in tools}

    def handle(self, message: Any, headers: Mapping[str, str] | None = None, *, http: bool = False) -> dict[str, Any] | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return error_response(message.get("id") if isinstance(message, dict) else None, INVALID_REQUEST, "invalid JSON-RPC request")
        if "id" not in message:
            return None
        msg_id = message["id"]
        try:
            return response(msg_id, self._dispatch(message["method"], message.get("params") or {},
                                                   {k.lower(): v for k, v in (headers or {}).items()}, http))
        except McpError as exc:
            return error_response(msg_id, exc.code, exc.message, exc.data)
        except Exception as exc:
            print(f"[{self.name}] internal error: {exc!r}", file=self._log)
            return error_response(msg_id, INTERNAL_ERROR, "internal server error")

    def _dispatch(self, method: str, params: dict[str, Any], headers: dict[str, str], http: bool) -> dict[str, Any]:
        version = (params.get("_meta") or {}).get(META_PROTOCOL_VERSION)
        stateless = version is not None and not self.legacy_only
        if stateless:
            if version != PROTOCOL_VERSION:
                raise McpError(UNSUPPORTED_PROTOCOL_VERSION, f"unsupported protocol version {version!r}",
                               {"supported": [PROTOCOL_VERSION, LEGACY_PROTOCOL_VERSION]})
            if http and headers.get("mcp-method") != method:
                raise McpError(HEADER_MISMATCH, "Mcp-Method header is missing or does not match the request")
            if http and method == "tools/call" and headers.get("mcp-name") != params.get("name"):
                raise McpError(HEADER_MISMATCH, "Mcp-Name header is missing or does not match the tool name")
            if http and method == "resources/read" and headers.get("mcp-name") != params.get("uri"):
                raise McpError(HEADER_MISMATCH, "Mcp-Name header is missing or does not match the resource URI")
        if method == "server/discover" and not self.legacy_only:
            return self._discover()
        if method == "initialize":
            return self._initialize(params)
        if method == "tools/list":
            return self._list(stateless)
        if method == "tools/call":
            return self._call(params, stateless)
        if self.resources is not None and method in ("resources/list", "resources/templates/list", "resources/read"):
            return self._resources(method, params, stateless)
        raise McpError(METHOD_NOT_FOUND, f"method not found: {method}")

    def _capabilities(self) -> dict[str, Any]:
        caps: dict[str, Any] = {}
        if self.tools:
            caps["tools"] = {}
        if self.resources is not None:
            caps["resources"] = {}
        return caps

    def _resources(self, method: str, params: dict[str, Any], stateless: bool) -> dict[str, Any]:
        assert self.resources is not None

        def cacheable(result: dict[str, Any], ttl_ms: int, scope: str) -> dict[str, Any]:
            if stateless:
                result.update(resultType="complete", ttlMs=ttl_ms, cacheScope=scope)
            return result

        if method == "resources/list":
            return cacheable({"resources": self.resources.list_resources()}, 10_000, "private")
        if method == "resources/templates/list":
            return cacheable({"resourceTemplates": self.resources.list_templates()}, self.list_ttl_ms, self.cache_scope)
        uri = params.get("uri")
        if not isinstance(uri, str):
            raise McpError(INVALID_PARAMS, "resources/read needs a uri")
        try:
            read = self.resources.read(uri)
        except ResourceNotFound as exc:
            raise McpError(INVALID_PARAMS, f"resource not found: {exc}", {"uri": uri}) from exc
        return cacheable({"contents": read.contents}, read.ttl_ms, read.cache_scope)

    def _server_info(self) -> dict[str, str]:
        info = {"name": self.name, "version": self.version}
        if self.title:
            info["title"] = self.title
        return info

    def _discover(self) -> dict[str, Any]:
        return {
            "resultType": "complete",
            "supportedVersions": [PROTOCOL_VERSION, LEGACY_PROTOCOL_VERSION],
            "capabilities": self._capabilities(),
            "_meta": {META_SERVER_INFO: self._server_info()},
            "ttlMs": self.list_ttl_ms,
            "cacheScope": self.cache_scope,
        }

    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        requested = params.get("protocolVersion")
        return {
            "protocolVersion": requested if requested in LEGACY_COMPATIBLE else LEGACY_PROTOCOL_VERSION,
            "capabilities": {k: {"listChanged": False} for k in self._capabilities()},
            "serverInfo": self._server_info(),
        }

    def _list(self, stateless: bool) -> dict[str, Any]:
        result: dict[str, Any] = {"tools": [self.tools[n].definition() for n in sorted(self.tools)]}
        if stateless:
            result.update(resultType="complete", ttlMs=self.list_ttl_ms, cacheScope=self.cache_scope)
        return result

    def _call(self, params: dict[str, Any], stateless: bool) -> dict[str, Any]:
        name = params.get("name")
        tool = self.tools.get(name) if isinstance(name, str) else None
        if tool is None:
            raise McpError(INVALID_PARAMS, f"unknown tool: {name!r}")
        arguments = params.get("arguments") or {}
        extra = {"resultType": "complete"} if stateless else {}
        if errors := sorted(self._validators[tool.name].iter_errors(arguments), key=lambda e: e.message):
            return self._tool_error(f"invalid arguments: {errors[0].message}", extra)
        try:
            output = tool.handler(arguments)
        except ToolError as exc:
            return self._tool_error(str(exc), extra, exc.meta)
        except Exception as exc:
            print(f"[{self.name}] tool {tool.name} failed: {exc!r}", file=self._log)
            return self._tool_error("the tool failed unexpectedly", extra)
        structured, meta = (output.structured, output.meta) if isinstance(output, ToolReturn) else (output, None)
        result = {"content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
                  "structuredContent": structured, "isError": False, **extra}
        if meta:
            result["_meta"] = meta
        return result

    @staticmethod
    def _tool_error(text: str, extra: dict[str, Any], meta: dict[str, Any] | None = None) -> dict[str, Any]:
        result = {"content": [{"type": "text", "text": text}], "isError": True, **extra}
        if meta:
            result["_meta"] = meta
        return result

    def serve_stdio(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
        stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                reply: dict[str, Any] | None = error_response(None, PARSE_ERROR, "parse error")
            else:
                reply = (error_response(None, INVALID_REQUEST, "JSON-RPC batches are not supported")
                         if isinstance(message, list) else self.handle(message))
            if reply is not None:
                stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
                stdout.flush()

    def http_server(self, host: str = "127.0.0.1", port: int = 8081, path: str = "/mcp",
                    allowed_origins: tuple[str, ...] = ()) -> ThreadingHTTPServer:
        mcp = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _send(self, status: int, body: bytes = b"", ctype: str = "application/json", extra: dict[str, str] | None = None) -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def _json(self, status: int, payload: dict[str, Any]) -> None:
                self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"))

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/healthz":
                    self._send(200, b"ok", "text/plain")
                else:
                    self._send(405, b"", "text/plain", {"Allow": "POST"})

            def do_POST(self) -> None:  # noqa: N802
                if self.path.split("?", 1)[0] != path:
                    self._send(404, b"", "text/plain")
                    return
                origin = self.headers.get("Origin")
                if origin is not None and origin not in allowed_origins:
                    self._send(403, b"origin not allowed", "text/plain")
                    return
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                try:
                    message = json.loads(body)
                except json.JSONDecodeError:
                    self._json(400, error_response(None, PARSE_ERROR, "parse error"))
                    return
                if isinstance(message, list):
                    self._json(400, error_response(None, INVALID_REQUEST, "JSON-RPC batches are not supported"))
                    return
                reply = mcp.handle(message, dict(self.headers.items()), http=True)
                if reply is None:
                    self._send(202, b"", "text/plain")
                else:
                    self._json(200, reply)

            def log_message(self, fmt: str, *args: Any) -> None:
                print(f"[{mcp.name}] {self.address_string()} {fmt % args}", file=mcp._log)

        return ThreadingHTTPServer((host, port), Handler)
