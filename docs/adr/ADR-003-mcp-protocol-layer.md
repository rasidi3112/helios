# ADR-003: A minimal in-repo subset of MCP 2026-07-28

- **Status:** Accepted
- **Date:** 2026-11-28
- **Revisit:** before adopting the official SDK

## Context

DESIGN.md §6.2 plans to build servers and the gateway on the official MCP Python SDK 2.x.

The foundation needs only a small part of the protocol:
- `server/discover`, `tools/list` and `tools/call`;
- the 2025-11-25 `initialize` fallback;
- stdio and Streamable HTTP (POST) transports.

The SDK 2.x line shipped alongside the 2026-07-28 revision. We had not yet pinned a version of it or checked its stateless-mode API. The rule is simple: correct code rather than integrations built on guesses. When it was released, the Tasks extension was not yet in the Python SDK.

## Decision

Implement that subset in three places:

| Module | Contents |
|---|---|
| `helios_core.mcp` | Constants, error codes, JSON-RPC framing |
| `helios_core.mcp_server` | The server: stdio and HTTP |
| `helios_gateway.client` / `helios_gateway.transports` | The client: in-process, stdio and HTTP |

Behavior follows the 2026-07-28 changelog:

- **Stateless requests.** Every request carries `_meta` keys for protocol version, client capabilities and client info. There is no `initialize` and there are no sessions.
- **`server/discover`** returns `supportedVersions`, `capabilities`, `io.modelcontextprotocol/serverInfo`, `ttlMs` and `cacheScope`.
- **Results.** Every result carries `resultType`. `tools/list` comes back in a deterministic order with cache hints.
- **HTTP.** POST only, with no GET stream. The `Mcp-Method` and `Mcp-Name` headers are checked, and a mismatch returns `HeaderMismatch` (-32020). A request with an Origin header outside the allowed list is rejected.
- **Errors.** An unsupported version returns `UnsupportedProtocolVersion` (-32022). Invalid arguments come back as tool execution errors (`isError: true`), not as protocol errors.
- **Not used:** Sampling, Roots and Logging (all deprecated). Trace context travels in `_meta` (`traceparent`, `tracestate`).
- **Fallback.** If a server doesn't support `server/discover`, the client falls back to the 2025-11-25 `initialize` handshake.

## Consequences

**Benefits:**
- No dependency on an SDK API we haven't verified.
- About 600 lines that we understand and test fully, across stdio, HTTP and legacy mode.

**Costs:**
- Protocol correctness is our responsibility.
- Not implemented yet:
  - multi-round-trip handling (`input_required` raises a clear error);
  - `subscriptions/listen`;
  - the Tasks extension;
  - resources, prompts and completion;
  - OAuth.

**Next:** adopt the official SDK 2.x behind the same `McpClient`/`McpServer` interfaces. Keep this repo's protocol tests as conformance tests and run them against both implementations, along with the official conformance scenarios where they exist.
