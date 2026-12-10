# Writing and registering an MCP server

This guide shows how to add a first-party MCP server, using `servers/geo` as the model. `servers/climate`, `servers/scholarly` and `servers/stats` follow the same pattern and add a live API, a cache and recorded responses. `stats` is the smaller of the three: it serves one World Bank indicator, `SP.POP.TOTL`.

## What a Helios server is

- **A workspace member** under `servers/<name>`, with its own `pyproject.toml`, `src/helios_<name>/` and `tests/`.
- **Deterministic.** It calls no model. Every model call happens in the orchestrator, where it is budgeted and recorded in the ledger.
- **Built on `helios_core.mcp_server.McpServer`.** It speaks MCP 2026-07-28, with a 2025-11-25 fallback, over stdio and Streamable HTTP.
- **Read-only.** The gateway grants only tools whose annotations say `readOnlyHint: true`.
- **Testable offline.** Tests never call a live service; they use recorded responses or local data.

## 1. Create the package

Copy the shape of `servers/geo`:

```
servers/<name>/
  pyproject.toml
  src/helios_<name>/__init__.py
  src/helios_<name>/__main__.py
  src/helios_<name>/server.py
  tests/test_<name>_server.py
  tests/fixtures/README.md      # if the server wraps an external API
```

In `pyproject.toml`:
- use the name `helios-<name>`, the same version as the other workspace packages, and `requires-python = ">=3.12"`;
- depend on `helios-core` and `jsonschema`, plus what the server itself needs;
- point `[tool.uv.sources]` at the workspace for `helios-core`.

## 2. Define the tools

`server.py` exposes `build_server()`, which returns an `McpServer` with a list of `Tool` objects. Each tool has:

| Field | What to put in it |
|---|---|
| `name`, `title`, `description` | A short verb phrase for the name; a description that says what the tool returns and its limits |
| `input_schema` | A strict JSON Schema: `"additionalProperties": false`, required fields, ranges and patterns |
| `output_schema` | The shape of the structured result. The gateway validates results against it. |
| `handler` | A function from the arguments dict to a JSON-serializable result |
| `annotations` | At least `readOnlyHint`, `destructiveHint`, `idempotentHint` and `openWorldHint` (see `READ_ONLY` in `servers/geo`) |
| `meta` | Under the `HELIOS_SEMANTICS` key: semantic input and output types, coverage, cost per call, and the data licence |

Raise `ToolInputError` for bad arguments and `ToolError` when the source fails. Both reach the caller as a tool error, not a crash, and the orchestrator records a gap.

## 3. Add the entry point

`__main__.py` parses `--transport stdio|http`, `--host` and `--port`, then serves. Also give the server a `stdio_command()` helper that returns the command and environment to start it as a child process; the orchestrator uses it when no URL is configured.

If the server wraps an external API, add:
- a `--fixtures` option (default from `HELIOS_<NAME>_FIXTURES`) that serves recorded responses instead of calling the API;
- a `--cache-dir` option for live responses.

## 4. Record fixtures and write tests

- Record a few real responses into `tests/fixtures/`. Add a `README.md` there that says where they came from, when they were recorded, and under which terms they may be redistributed.
- Test the tools directly through `server.handle(...)`, and check every structured result against the tool's output schema.
- Test the server through the gateway too: `McpGateway` with an in-process `ServerConfig`, then introspection, a grant and a call. `servers/geo/tests/test_geo_server.py` shows both.

## 5. Register it in the workspace

Make these changes in one pull request:
1. **Root `pyproject.toml`:** add `helios-<name>` to `dependencies` and `[tool.uv.sources]`, and `servers/<name>/src` to the pytest `pythonpath`.
2. **Lock file:** run `uv lock`, then `uv sync --locked`.
3. **Docker image:** add `/app/servers/<name>/src` to `PYTHONPATH` in `deploy/compose/Dockerfile`, and any new third-party dependency to `deploy/compose/requirements.txt`.
4. **Compose (optional):** add a service that runs it over HTTP, like `geo`, and set its fixtures in `docker-compose.offline.yml`.
5. **Docs:** add the server to the path table in the README.

Then run `make lint` and `make test`.

## 6. Connect it through the gateway

Code that uses the server registers it with the gateway under an alias:

```python
from helios_gateway import ServerConfig

gateway.add_server(ServerConfig(alias="<name>", transport="http", url="http://127.0.0.1:8085/mcp"))
# or transport="stdio" with command/env from stdio_command(), or transport="inprocess" with handler=server.handle
```

What the gateway then does:
- **Introspection:** it lists the tools, describes each as `<server name>@<version>#<tool>`, and records a `capability.discovered` event.
- **Pinning:** it keeps each tool's descriptor hash. If a descriptor changes later in the same process, the tool is quarantined and no grant includes it.
- **Grants:** a run gets a signed grant listing the tools it may call, pinned to their hashes. Tools that are unknown, quarantined, not read-only, or declare an invalid schema are refused.
- **Calls:** arguments and results are validated against the schemas, the cost is counted against the run budget, and every call is recorded in the ledger.

## 7. Use it in inquiries

The inquiry path does not compose tools automatically yet. The capability-graph planner in [DESIGN.md](../DESIGN.md) §3.1 is planned, not built. Today an inquiry uses a server only where code says so:
- **The planner:** `helios_orchestrator.planner` turns a question into research questions whose `PlanStep`s name a server alias and tool.
- **The claim builders:** `helios_orchestrator.claims` turn tool results into cited claims.
- **The run:** `helios_orchestrator.inquiry_run` lists required and optional servers (`SERVERS`, `OPTIONAL_SERVERS`), and the CLI in `helios_orchestrator.__main__` adds them to the gateway.

A new data source therefore usually needs a planner rule, a claim builder that cites the stored tool result, and tests that run the inquiry offline. Open an issue first to agree on the scope.
