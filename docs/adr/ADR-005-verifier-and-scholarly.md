# ADR-005: Citation verifier, scholarly server and reported tool cost

- **Status:** Accepted
- **Date:** 2026-11-28
- **Revisit:** when the debate engine needs span-level evidence

## Context

This adds two things to the inquiry path:
- a basic **Citation Verifier**, which checks every claim against what its cited sources actually say;
- a minimal **scholarly MCP server**, so inquiries can cite literature as well as data.

DESIGN.md describes fuller versions of both:
- §3.2.4 gives the *v* score for verification;
- §5.2 lists five tools over seven sources for the `scholarly` server;
- §5.3 defines the `EvidenceItem` fields.

Debate, critics, localization and team composition are out of scope here. The full designs would depend on them, so this ADR records what was simplified and what was added.

## Decisions

### Citation Verifier (`packages/helios-verifier`)

| Area | Choice |
|---|---|
| **Method (`rules-v1`)** | Checks **presence, not meaning**. Every number in the statement (at the precision it is written), month, quoted phrase, DOI and admin-area id must occur in the cited tool results. Each cited payload must still match its hash, and the evidence's areas must overlap the claim's. Numbers that name things rather than state data (`MERRA-2`, `2 m`, `EPSG:4326`, ids) are ignored. |
| **Verdicts** | `verified`, `partial`, `unsupported`, plus a new `unverifiable` for statements with nothing checkable, which are never reported as verified. In terms of the design's *v* score: verified ≈ 1.0, partial ≈ 0.5, unsupported = 0. The score itself is not computed, because there is no debate yet. |
| **Model second opinion** | Optional (`--verify-with-model`), and only for `partial` and `unverifiable` claims. It goes through the Model Router and the run budget with a JSON-Schema-constrained answer. If the call fails, the rules verdict stands. The record keeps both verdicts (`method: "rules+model"`). |
| **Storage** | One immutable `VerificationRecord` per claim *version*, written by a new patch op `record_verification` in a commit on the run branch. `EvidenceItem.verification` (§5.3) stays `pending`, because evidence items are immutable and the same evidence can support one claim and not another. A verdict belongs to a claim–evidence pair, not to the evidence. |
| **Events** | One `evidence.verified` per claim. This event type is already in §3.5.2. |

### Scholarly server (`servers/scholarly`)

| Area | Choice |
|---|---|
| **Sources and tools** | OpenAlex only, with two of the five planned tools: `search_works` and `get_work` (by OpenAlex id or DOI). The other tools (`get_oa_fulltext`, `citations`, `find_reviews`) and the other sources (Crossref, Semantic Scholar, Unpaywall, CORE, Europe PMC, arXiv) are deferred. |
| **Data path** | Same as the climate server: recorded fixtures (tests, offline demos), then an on-disk cache, then the live API. A fixture's file name is derived from the exact request, so a fixture can only answer the request that produced it. |
| **Semantics `_meta`** | Outputs are `bib:WorkRecord` (from the design vocabulary) and `stat:Count[bib:Work]`. Inputs are `text:Text` (a query in any language) and a new `bib:WorkId`, which is an OpenAlex work id or a DOI. Declared costs: `search_works` $0.001 per call (OpenAlex's list price), `get_work` $0. Data license: CC0-1.0. |
| **Abstracts** | `get_work` rebuilds up to 1,500 characters from OpenAlex's inverted index and labels them as the publisher's text, which is outside the CC0 release. Claims and deliverables never quote abstracts. |
| **Text addressed to agents** | OpenAlex responses carry a free-text `meta.notice`, which includes advice that an AI agent request an API key using its user's email address. The client drops it before caching and never passes it on. Helios never requests keys on a user's behalf: the user creates one at openalex.org and sets `OPENALEX_API_KEY`. |
| **Secrets** | The key is sent only to api.openalex.org, as the documented query parameter. It never appears in results, request URLs shown to callers, cache files, fixture names or error messages. Error messages are rebuilt rather than copied from the HTTP client. |
| **Least privilege** | The stdio server process gets a minimal environment: path, locale, proxy and CA settings, its own settings and `OPENALEX_API_KEY`. Other credentials, such as `ANTHROPIC_API_KEY`, are not passed to an open-world server. |

### Reported tool cost (helios-core, gateway)

- **The tool result reports its cost.** It can carry `_meta["io.github.helios-collective/cost"] = {"usd": "<decimal>", "basis": "live" | "cache" | "fixture" | "not_sent"}`. Tool errors can carry it too: `ToolError` gained a `meta` argument.
- **The gateway reserves first.** When `call_tool` is given a budget and a budget node, the gateway first reserves the descriptor's declared `usd_per_call`. If the reservation fails, the call is refused (`over_budget`) before anything is sent.
- **The gateway then settles on the reported cost.** It settles the reservation on the reported cost, or on the declared cost when the server reports none, which never under-counts. It records `cost_basis: "reported" | "declared"` on the `tool.call` event. A failed call releases its reservation.
- **Free tools record nothing extra.** Tools whose declared and reported cost is zero add no budget events.

### Planner `rules-v2` and literature claims (`packages/helios-orchestrator`)

- **New topic.** The `literature` topic covers research words (research, studies, evidence…) and adaptation or practice words (adaptation, strategies, resilience…). It replaces the earlier `literature` gap.
- **One search per place.** Each place gets one `search_works` step. The query is the question's content words, in order, with stopwords, question words and place names removed (at most six), followed by the place name.
- **Fallback to the country.** If the search lists fewer than 3 works, it is retried once with the country name. The fallback is planned up front as `PlanStep.fallback_arguments`, not improvised at run time.
- **Missing server.** If the scholarly server is not configured or not up, the planner records a `literature` capability gap instead of a failing step.
- **What leaves the machine.** Only those content words and the place or country name are sent to OpenAlex. Inquiries hold no private data yet. Before they do, this step has to pass the free-text-to-open-world-tool rule in DESIGN.md §5.4 (taint, DLP).
- **Claims are about the index, not the findings.** Each search yields one count claim ("A search of OpenAlex for “…” matched N works") and up to three work claims. A work claim gives title, first author, year, venue, citation count and DOI, and nothing the record does not say. Saying what a paper *found* needs full text, spans and the debate, which are not built yet.
- **Evidence and scope.** Evidence design is `reference_data`, because it describes the index; the study design of each work is unknown until it is read. The scope is the place, with a note that OpenAlex matches text, not study area. The recorded Vientiane search shows why: most of its top results are about other places.

### Vocabulary added to DESIGN.md

- **Semantic types:** `bib:WorkId` and `stat:Count[type]`.
- **Result `_meta` key:** `io.github.helios-collective/cost`.

## Consequences

**Benefits:**
- Every claim in a run carries a recorded, reproducible citation check, and the brief reports the tally.
- Literature claims are checkable against the stored OpenAlex result, like data claims.
- Run budgets track actual spend: a cached or recorded call costs $0, and a live search costs what OpenAlex charged.

**Costs:**
- **Presence checks can be fooled.** A number that happens to appear elsewhere in the cited payload passes. Paraphrased or qualitative statements are only `unverifiable` without the model opinion.
- **Search relevance belongs to OpenAlex,** and a text match is weak evidence that a work concerns the place.
- **Anonymous OpenAlex searches get rate-limited** (HTTP 429, "retry after 40 s") when its search cluster is busy. A live run without a key may then record a gap; with a key this is rare.

**Next:**
- span-level entailment checks (model-assisted *v*);
- `get_oa_fulltext` and passage extraction;
- de-duplicating works across sources;
- weighting reviews and study design when the debate engine arrives.
