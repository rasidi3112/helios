# ADR-004: Simplifications of the world model, planner and inquiry path

- **Status:** Accepted
- **Date:** 2026-11-28
- **Revisit:** before adding merges into `main` and more servers

## Context

The inquiry path must let a user submit a simple inquiry and get an auditable result. The result has to involve a world model (branch + commit), a research planner, a second MCP server, and provenance for the whole flow.

DESIGN.md describes the full versions of these (§2.5, §3.1, §3.3, §5.3). Building them in full now would pull in the debate engine, the graph planner and a review workflow, all of which are out of scope.

## Decisions

### World model (`packages/helios-world`, DESIGN.md §3.3)

| Area | Choice |
|---|---|
| **Storage** | Event-sourced: immutable commits on SQLite or PostgreSQL, each holding one patch. A commit id is the sha256 of its header, and the header includes the patch hash. Mutable branch refs are moved with compare-and-set. |
| **State** | Computed by replaying patches from the root, with an in-memory LRU cache. Projector tables, pgvector embeddings and PostGIS scope geometries (§3.3.2) are deferred until queries need them. |
| **Merges** | None. Inquiries write only to `runs/<run_id>` branches, and `main` changes only through a future reviewed merge (§3.3.4). There is therefore no 3-way merge and no contradiction detection yet. |
| **Schemas** | Simplified from §5.3. `Scope` holds area ids, an optional point, a period and notes. `EvidenceItem` has a `SourceRef` (tool result payload + `tool.call` event id) and an excerpt. `Claim` has no `Effect` and no computed `strength` (DF-QuAD is out of scope); `status` stays `proposed`. Two additions: the evidence design type `reference_data` (gazetteers, boundaries) and `Claim.status_note` (the reason for a retraction). |
| **Writes** | Through the in-process `WorldStore` API only. The MCP server is read-only (resources), so the §3.3.3 tools `wm_query`, `wm_propose_patch` and friends are deferred. |
| **URIs** | Follow §3.3.3. Branch names are percent-encoded, because run branches contain `/`. Commit refs are 64 hex digits, or any unique prefix of 12 or more. A `…@{ref}/claims` index resource is added. |

### Research Planner (`helios_orchestrator.planner`, DESIGN.md §2.5)

- **`rules-v1`** is a pure keyword planner, not the HTN decomposition with an LLM. It produces 2–4 research questions with fixed tool steps instead of graph-planned ToolPlans (§3.1). The same inquiry always yields the same plan.
- **Topics no tool covers** (floods, yields, markets, soils, literature) are recorded as `capability.gap` events and listed in the brief under "Not covered yet".

### Claims (`helios_orchestrator.claims`)

- **Fixed templates** turn tool results into descriptive claims. No model extracts claims, so every number in a claim comes straight from a stored tool result, and every claim cites the evidence item for that result.
- **The model-written brief is optional.** It is accepted only if every claim id it cites exists. This is a minimal check, not the localization invariant checker (§3.6).

### Servers and gateway

| Component | Choice |
|---|---|
| **Climate server** | NASA POWER monthly climatology only. Values are for a point (the area's representative point), not areal averages, and every result says so. Data comes from recorded fixtures, an on-disk cache, or the live API. |
| **Geo server** | Gained `find_places` (free text → admin areas), a stand-in for the `kg__link_entity` scoping step. It handles Thai and Lao text, which has no spaces between words. |
| **Gateway grants** | Now carry resource-URI prefixes per server alias (policy `read-only-v2`). Every `resources/read` is recorded as a `resource.read` event. |

### Provenance vocabulary (DESIGN.md §3.5.2, updated)

Two new event types: `branch.forked` and `deliverable.rendered`.

## Consequences

**Benefits:**
- The whole flow is auditable today:
  - `python -m helios_prov verify` checks the run's events and payloads;
  - `python -m helios_world verify` checks every commit hash and replays every patch.
- Claims are reproducible, because no model is involved in writing them.

**Costs:**
- **The world model doesn't scale:** replay cost grows with history.
- **The planner only understands its keyword lists.**
- **Climate claims describe one point per area.**

**Next:** projector tables, reviewed merges with contention detection, an LLM-assisted planner behind the same `ResearchPlan` model, and areal statistics (zonal means) for climate.
