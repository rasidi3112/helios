# Foundation: provenance, model routing and the MCP gateway

**Goal:** one end-to-end path that is fully auditable. A place name resolves to geo data, every step is recorded in the provenance ledger, model and tool cost is tracked, and the whole thing runs under Docker Compose.

## Features

### Provenance ledger v0 (`packages/helios-prov`)
- `ProvEvent` / `ProvEventDraft` models (DESIGN.md §3.5.2): actor, activity, inputs/outputs, cost, trace
- Hash chain: `prev_hash` → `event_hash` = sha256 over the RFC 8785 JSON of the event minus its own hash (`helios_core.jcs`, checked against the RFC's example)
- Append-only storage: in-memory; SQLite and PostgreSQL `prov_event` tables, where triggers block UPDATE and DELETE (and TRUNCATE on Postgres)
- `append()`, `events()`, `verify_run()`. Verification checks sequence, chain, per-event hashes, that indexed columns match the stored body, and that referenced payloads still match their hashes.
- Content-addressed payload store on the filesystem (`sha256/ab/cd/<hex>`, atomic writes, integrity check on read)
- Audit CLI: `python -m helios_prov verify|show <run_id>`

### Model Router and Budget Ledger (`packages/helios-models`)
- `ModelRouter` with three adapters:
  - Claude, through the official `anthropic` SDK. Effort is set with `output_config.effort`; thinking stays adaptive. Server-side refusal fallbacks (`fallbacks="default"`) are on by default for the models that support them.
  - OpenAI-compatible endpoints (vLLM, Ollama, and similar).
  - A labelled `FakeAdapter` for tests and offline demos.
- `BudgetLedger`: hierarchical `allocate` / `reserve` / `settle` / `release`. A reservation has to fit in its node and in every parent node, and overruns are flagged.
- Token usage (input, output, cache read, cache write) and estimated USD on every call. When a refusal fallback reports several attempts, each one is priced separately.
- Provenance on every call: `model.call` (with request and response payloads, failures included), then `budget.charge`, which points back to the call.
- The Claude adapter is tested through the real SDK (2.14) against a mocked HTTP layer. The test checks the request body (`fallbacks`, `output_config`, no `thinking`, no `temperature`), the beta header, and how usage is parsed.

### MCP Gateway skeleton (`packages/helios-gateway`)
- Calls downstream servers on MCP 2026-07-28 (`server/discover`, per-request `_meta`), falling back to the 2025-11-25 `initialize` handshake
- Three transports: in-process, stdio subprocess, and Streamable HTTP (`Mcp-Method`/`Mcp-Name` headers, JSON or SSE replies)
- Discovery pins each tool's `descriptor_hash`; a tool whose description or schema later changes is quarantined
- Signed (HMAC), per-run, expiring tool grants. The policy allows read-only tools only.
- Arguments checked against `inputSchema` before the call; results checked against `outputSchema` (JSON Schema 2020-12)
- Provenance for every attempt, refused ones included: `capability.discovered`, `policy.decision`, `tool.call`. Trace context is passed downstream in `_meta`.
- Works with the first-party geo server over all three transports

### Minimal MCP server (`servers/geo`)
- Two read-only tools: `resolve_place` (place name → ranked admin areas) and `admin_to_bbox` (admin area → WGS 84 bounding box)
- Speaks MCP 2026-07-28: `server/discover`, `tools/list` (deterministic order, `ttlMs`/`cacheScope`) and `tools/call` (`structuredContent`, `resultType`). It also answers `initialize` for older clients.
- Semantic annotations in `_meta["io.github.helios-collective/semantics"]`: `geo:PlaceName → geo:AdminArea → geo:BBox`, plus coverage, cost and licence
- stdio and HTTP transports (`/mcp` POST only, `/healthz`, Origin check), and a `--legacy-only` mode for fallback tests
- Matches local scripts (ขอนแก่น, ວຽງຈັນ, ភ្នំពេញ), aliases, accent-insensitive spellings, prefixes and a ", country" suffix

### Orchestrator path (`packages/helios-orchestrator`)
- `run_place_lookup()`: discover → record a fixed 2-step plan (`plan.compiled`) → grant → `resolve_place` → `admin_to_bbox` → optional model summary → verify the chain → total costs from the events
- CLI: `python -m helios_orchestrator "<place>"` prints the result, the server and protocol, tool and model cost, the chain status, and the exact audit command. `--json` gives machine-readable output.
- Runnable examples: `tests/test_lookup.py` runs the path in-process, and also runs the CLI plus the audit CLI as subprocesses over stdio with SQLite

### Docker Compose (`deploy/compose`)
- `docker-compose.yml` with four services: `postgres` (ledger), `geo` (HTTP MCP server), `demo` (a one-shot run against both), and `tests` (profile `test`, includes the Postgres ledger test)
- A single `Dockerfile` (Python 3.13), `requirements.txt` and `.env.example`

## Decisions and assumptions

- **No skeleton existed,** so the repo was created to match DESIGN.md §8.1, keeping only the parts the foundation needs. It's a uv workspace (`uv sync` installs every package in editable mode; `uv.lock` is committed).
- **ADR-003:** Helios implements the MCP 2026-07-28 subset itself instead of using the official Python SDK 2.x; the SDK can be swapped in behind the same interfaces.
- **Synchronous APIs for now.** The DBOS durable workflows and async APIs from §6.3 are not built yet.
- **One new event type:** `capability.discovered`, added to DESIGN.md §3.5.2. `budget.charge` events record ledger movements and point at the call that caused them, so adding up costs across events never counts anything twice.
- **Geo data is a fixture:** 12 first-level admin areas with approximate, hand-entered points and bounding boxes, labelled "not for analysis" in every result. geoBoundaries and Nominatim are planned.
- **Prices** are the Anthropic list prices cached on 2026-11-03. Cache writes are taken as about 1.25× input. Unknown models are recorded as unpriced, not priced with a guess.
- **Policy** is a fixed rule (`read-only-v2`: read-only tools, plus granted resource-URI prefixes), not Cedar yet. If `HELIOS_GRANT_SECRET` is unset, grant keys are random per process.
- **Payloads** are not yet compressed or encrypted. Crypto-shredding comes later (§3.5.3).
- **Python 3.13** is used locally and in Docker; packages declare `>=3.12`.

## Out of scope (by design)

- debate engine
- world model
- localization
- Capability Expansion
- graph planner
- DBOS
- Cedar
- multi-tenant row-level security
- OpenTelemetry export
- the web workspace
- Helios as an MCP server
- MCP features beyond tools: multi-round-trip requests, `subscriptions/listen`, Tasks, resources, prompts, OAuth
