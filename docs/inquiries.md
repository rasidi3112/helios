# Inquiries: world model, planner and climate data

**Goal:** a user submits a simple structured inquiry and gets back a basic result that can be audited end to end. The result uses:
- a world model (branch + commit);
- a research planner;
- a second MCP server;
- provenance for the whole flow.

How this simplifies DESIGN.md, and why, is recorded in [ADR-004](adr/ADR-004-world-model-planner-inquiry.md).

## Features

### World Model v1 (`packages/helios-world`)
- Event-sourced store on SQLite (local) and PostgreSQL (Compose). `wm_commit` and `wm_world` are immutable, enforced by triggers. `wm_branch` refs are mutable and only move if they haven't changed since the patch was written.
- Create a world (a root commit holding `init_world`), fork a branch, and apply a patch to make a commit. A patch written against an old head is refused (`StaleBranch`).
- Patch operations: `add_entity`, `add_evidence`, `add_claim`, `supersede_claim`, `retract_claim`. The rules: claims must cite evidence that exists, versions go up one at a time, and nothing is ever edited in place.
- Simplified `Claim`, `EvidenceItem`, `Scope` and `SourceRef` schemas (ADR-004)
- `verify()` recomputes every patch hash and commit id and replays every patch, so edits made directly in the database are caught
- MCP resources from the `helios-world` server: `resources/list`, `resources/templates/list`, and `resources/read` for `helios://worlds/…` (worlds, world, branch, commit, claims index, claim, evidence). Reads pinned to a commit can be cached for a day; branch reads for 10 seconds.
- The gateway reads resources under a grant, writing `resource.read` events for both allowed and refused reads
- Provenance: `commit.created` and `branch.forked`
- CLI: `python -m helios_world log|show|verify <world> --ref <branch-or-commit>`, and `serve --transport stdio|http`

### Research Planner (`helios_orchestrator.planner`)
- `InquirySpec`: a question, 0–3 places (found in the question if none are given), and 1–2 deliverables (`context_brief`, `claims_table`)
- `rules-v1` detects topics with multilingual keywords (English, Thai, Lao, Vietnamese, Indonesian, Spanish) and plans 2–4 research questions with concrete tool steps:
  - location;
  - climate normals;
  - rainfall seasonality;
  - a comparison, when there are two or more places.
- Topics no tool covers (floods, yields, markets, soils, literature) become capability-gap notes. Literature is covered by the scholarly server (see [citations-and-literature.md](citations-and-literature.md)).
- A population question (English, Thai, Lao, Vietnamese, Indonesian or Spanish) adds one more research question. It calls `stats.get_indicator` for World Bank `SP.POP.TOTL` and the claim states the country total, not the population of the administrative area. Without the statistics server, that question is a capability gap.
- A yield question calls the same server for `AG.YLD.CREL.KG` and the claim states the country's cereal yield in kilograms per hectare, not the yield of one crop in the administrative area. Harvest and production stay a capability gap. Without the statistics server, a yield question stays the existing agricultural-statistics gap.
- Deterministic: the same inquiry gives the same plan

### Additional MCP server (`servers/climate`)
- Two tools over the NASA POWER monthly climatology (MERRA-2, 2001–2025): `monthly_climatology` and `rainfall_seasonality`. Both have strict output schemas, semantic `_meta`, `openWorldHint: true`, and NASA's attribution in every result.
- Data comes from recorded fixtures (offline and tests), then an on-disk cache, then the live API. Upstream failures and fill values come back as tool errors.
- Works with the existing gateway over stdio, HTTP and in-process
- The geo server gained `find_places` (free text → admin areas) for scoping

### Extended orchestrator path (`helios_orchestrator.inquiry_run`)
- `run_inquiry()` runs these steps, and every one of them is recorded:
  1. discover the servers;
  2. find the places;
  3. fork `runs/<run_id>`;
  4. plan (`plan.compiled`);
  5. grant the plan's tools;
  6. run each research question and commit its evidence and claims;
  7. read the claims back over MCP, pinned to the head commit;
  8. render deliverables (`deliverable.rendered`);
  9. verify the chain and the world.
- Returns a summary plus the world commit reference (`claims_uri`, pinned to the head commit)
- Tool failures, unreachable servers and uncovered topics become `capability.gap` events, and the run still completes and verifies
- Optional model-written brief (`--model`), accepted only if every claim id it cites exists

### Demo and docs
- CLI: `uv run python -m helios_orchestrator inquiry "…"`, with `--place`, `--deliverable`, `--climate-fixtures`, `--model` and `--json`
- Compose: new `climate` (HTTP) and `inquiry` (one-shot) services

## What a run looks like (live NASA POWER data, abridged)

```
$ uv run python -m helios_orchestrator inquiry "When is the rainy season in Khon Kaen, and how often does it flood?"
Helios inquiry · run run_01M8GPFZ8G5WWXSD7CH58CR3JJ
  Places        Khon Kaen (ขอนแก่น) THA · iso3166-2:TH-40
  Plan          rules-v1 · 3 research questions · topics rainfall, seasonality
    RQ1 answered  Where exactly is Khon Kaen? → 1 claim
    RQ2 answered  What are the long-term monthly rainfall and temperature normals for Khon Kaen? → 2 claims
    RQ3 answered  When is the rainy season in Khon Kaen, and which months are driest? → 1 claim
  Not covered   flooding (no flood-hazard data source is registered yet)
  World         helios-demo · branch runs/run_01M8GPFZ8G5WWXSD7CH58CR3JJ · 3 new commits · head 85aa003e55ac
  Provenance    19 events · chain verified · world history verified
```

The brief says, for example: *"At the representative point of Khon Kaen, the rainy season runs from May to October (6 months with more than 100 mm each) and brings about 88% of the year's rain; August is the wettest month (about 264 mm) and December the driest (about 4 mm) (January 2001 - December 2025). [clm_…]"*

## Decisions and assumptions

All of these are in ADR-004; the main ones:

| Area | Decision |
|---|---|
| World state | Rebuilt by replaying patches, with a cache. No projector tables, no merges into `main`. |
| Planner | Keyword rules, not HTN plus an LLM |
| Claims | Written by fixed templates, not a model |
| Climate values | For each area's representative point, not areal averages |
| Event types | New: `branch.forked`, `deliverable.rendered` |
| Gateway policy | Now `read-only-v2`, which adds resource-URI prefixes to grants |
| Data | Fixture gazetteer; recorded real NASA POWER responses for every sample place serve as offline test data |

## Out of scope (by design)

- EGAP debate and DF-QuAD scoring
- localization engine
- Capability Expansion
- team composer / multi-agent roster
- full multi-tenancy
- merges into `main` and contention detection
- graph planner
- DBOS durable workflows
- Cedar policies
