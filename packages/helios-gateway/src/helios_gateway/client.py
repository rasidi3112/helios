from __future__ import annotations

import threading
from typing import Any, Literal

from pydantic import BaseModel

from helios_core.mcp import (
    LEGACY_COMPATIBLE,
    LEGACY_PROTOCOL_VERSION,
    META_CLIENT_CAPABILITIES,
    META_CLIENT_INFO,
    META_PROTOCOL_VERSION,
    META_SERVER_INFO,
    PROTOCOL_VERSION,
    UNSUPPORTED_PROTOCOL_VERSION,
    McpError,
    notification,
    request,
)
from helios_gateway.transports import Transport

CLIENT_INFO = {"name": "helios-gateway", "version": "0.0.1"}


class InputRequired(McpError):
    ...


class ServerIdentity(BaseModel):
    name: str
    version: str
    protocol_version: str
    mode: Literal["stateless", "legacy"]
    capabilities: dict[str, Any]
    ttl_ms: int | None = None
    cache_scope: str | None = None


class McpClient:
    def __init__(self, transport: Transport, *, client_info: dict[str, str] | None = None,
                 client_capabilities: dict[str, Any] | None = None) -> None:
        self.transport = transport
        self.client_info = client_info or CLIENT_INFO
        self.client_capabilities = client_capabilities or {}
        self.server: ServerIdentity | None = None
        self._next_id = 0
        self._lock = threading.Lock()

    def connect(self) -> ServerIdentity:
        try:
            result = self._call("server/discover", {}, stateless=True)
        except McpError as discover_error:
            try:
                return self._legacy_initialize()
            except McpError as legacy_error:
                raise McpError(legacy_error.code, f"server/discover failed ({discover_error.message}); "
                                                  f"initialize failed ({legacy_error.message})") from legacy_error
        versions = result.get("supportedVersions") or []
        if PROTOCOL_VERSION not in versions:
            if LEGACY_PROTOCOL_VERSION in versions:
                return self._legacy_initialize()
            raise McpError(UNSUPPORTED_PROTOCOL_VERSION, f"server supports {versions}; client needs {PROTOCOL_VERSION}")
        info = (result.get("_meta") or {}).get(META_SERVER_INFO) or {}
        self.server = ServerIdentity(
            name=info.get("name", "unknown"), version=info.get("version", "unknown"),
            protocol_version=PROTOCOL_VERSION, mode="stateless", capabilities=result.get("capabilities") or {},
            ttl_ms=result.get("ttlMs"), cache_scope=result.get("cacheScope"),
        )
        return self.server

    def _legacy_initialize(self) -> ServerIdentity:
        self.transport.protocol_version = LEGACY_PROTOCOL_VERSION
        result = self._call("initialize", {
            "protocolVersion": LEGACY_PROTOCOL_VERSION,
            "capabilities": self.client_capabilities,
            "clientInfo": self.client_info,
        }, stateless=False)
        negotiated = result.get("protocolVersion")
        if negotiated not in LEGACY_COMPATIBLE:
            raise McpError(UNSUPPORTED_PROTOCOL_VERSION, f"server negotiated {negotiated!r}")
        self.transport.protocol_version = negotiated
        self.transport.notify(notification("notifications/initialized"))
        info = result.get("serverInfo") or {}
        self.server = ServerIdentity(
            name=info.get("name", "unknown"), version=info.get("version", "unknown"),
            protocol_version=negotiated, mode="legacy", capabilities=result.get("capabilities") or {},
        )
        return self.server

    def list_tools(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        cursor: str | None = None
        cache: dict[str, Any] = {}
        while True:
            result = self._call("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(result.get("tools") or [])
            cache = {"ttl_ms": result.get("ttlMs"), "cache_scope": result.get("cacheScope")}
            cursor = result.get("nextCursor")
            if not cursor:
                return tools, cache

    def call_tool(self, name: str, arguments: dict[str, Any], *, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._call("tools/call", {"name": name, "arguments": arguments}, meta=meta, name=name)

    def list_resource_templates(self) -> list[dict[str, Any]]:
        templates: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            result = self._call("resources/templates/list", {"cursor": cursor} if cursor else {})
            templates.extend(result.get("resourceTemplates") or [])
            cursor = result.get("nextCursor")
            if not cursor:
                return templates

    def read_resource(self, uri: str, *, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._call("resources/read", {"uri": uri}, meta=meta, name=uri)

    def _call(self, method: str, params: dict[str, Any], *, stateless: bool | None = None,
              meta: dict[str, Any] | None = None, name: str | None = None) -> dict[str, Any]:
        if stateless is None:
            stateless = self.server is None or self.server.mode == "stateless"
        params = dict(params)
        request_meta = dict(meta or {})
        if stateless:
            request_meta.update({
                META_PROTOCOL_VERSION: PROTOCOL_VERSION,
                META_CLIENT_CAPABILITIES: self.client_capabilities,
                META_CLIENT_INFO: self.client_info,
            })
        if request_meta:
            params["_meta"] = request_meta
        with self._lock:
            self._next_id += 1
            msg_id = self._next_id
        reply = self.transport.request(request(msg_id, method, params), name=name)
        if "error" in reply:
            err = reply["error"] or {}
            raise McpError(err.get("code", 0), err.get("message", "unknown error"), err.get("data"))
        result = reply.get("result")
        if not isinstance(result, dict):
            raise McpError(0, f"{method}: response has no result object")
        if result.get("resultType", "complete") == "input_required":
            raise InputRequired(0, f"{method}: server asked for more input (multi round-trip)", result)
        return result

    def close(self) -> None:
        self.transport.close()
