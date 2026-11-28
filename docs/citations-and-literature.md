# Citation checks and literature

**Goal:** make an inquiry trustworthy enough to cite literature as well as data:
- every claim is checked against what its cited sources actually say;
- a scholarly MCP server lets inquiries search the literature;
- the planner and the inquiry path use that server, and the verifier checks those claims too.

How this simplifies DESIGN.md, and why, is recorded in [ADR-005](adr/ADR-005-verifier-and-scholarly.md).

## Features

### Citation Verifier, basic (`packages/helios-verifier`)
- **`rules-v1` checks.**
  - Every number in a claim (at the precision it is written), month, quoted phrase, DOI and admin-area id must occur in the cited tool results.
  - Each cited payload must still match its hash.
  - The evidence's areas must overlap the claim's.
- **Verdicts:** `verified`, `partial`, `unsupported`, or `unverifiable` when a statement has nothing checkable. An unverifiable claim is never reported as verified.
- **Optional model second opinion** (`--verify-with-model`), only for partial or unverifiable claims. It is a structured-output call through the Model Router and the run budget, and the rules verdict stands if the call fails.
- **Stored in the world model.** Each verdict is an immutable `VerificationRecord` for one claim version, written by the new patch op `record_verification`. All of a run's verdicts go in one commit on the run branch, "Citation check (rules-v1): …".
- **Provenance:** one `evidence.verified` event per claim.
- **Shown everywhere a claim appears:**
  - the brief tags each claim `[clm_… · verified]` and has a "Citation check" section;
  - the claims table carries each claim's full record;
  - the CLI shows verified counts per research question;
  - `helios://…/claims` resources include the verdict.
- **Tests** cover verified, partial, unsupported, tampered payloads, wrong areas, unverifiable statements and the model second opinion.

### Scholarly MCP server (`servers/scholarly`)
- **`search_works`** (free text, limit, year range, sort) and **`get_work`** (OpenAlex id or DOI) over OpenAlex. Both are read-only with `openWorldHint: true` and strict output schemas, and every result carries a CC0 attribution.
- **Semantic `_meta`.** Outputs are `bib:WorkRecord` and `stat:Count[bib:Work]`; inputs are `text:Text` and `bib:WorkId`. Each tool declares its coverage, licence and cost: $0.001 per search, $0 per `get_work`.
- **Data path:** recorded fixtures, then the on-disk cache, then the live API. A fixture's name is derived from the exact request it answers.
- **Actual cost in every result.** Each result, errors included, reports what the call cost in `_meta["io.github.helios-collective/cost"]`: OpenAlex's own figure for a live call, $0 for fixture or cache hits.
- **Gateway budgeting.** The gateway reserves the declared price on the run budget, settles the reported cost, records `cost_basis`, and refuses calls the budget can't cover (`over_budget`).
- **Secrets and text aimed at agents.**
  - `OPENALEX_API_KEY` (optional) never appears in results, cache files or error messages.
  - OpenAlex's free-text `meta.notice` is dropped before caching and never passed on.
  - The stdio server starts with a minimal environment, so no other credentials reach it.
- **Works with the existing gateway** over stdio, Streamable HTTP and in-process.
- **Four recorded fixtures** (2026-11-28), described in `servers/scholarly/tests/fixtures/README.md`. Tests never call the live service.

### Scholarly in the planner and inquiry flow (`packages/helios-orchestrator`)
- **Planner `rules-v2`.** Research or adaptation wording adds a **literature** research question, with one `search_works` step per place. The query is the question's content words plus the place name.
- **Planned fallback.** A search that lists fewer than 3 works is retried once with the country name (`PlanStep.fallback_arguments`).
- **Claim templates.** Each search gives one count claim plus up to three work claims (title, first author, year, venue, citation count, DOI). Each claim is scoped to the place, with a note that OpenAlex matches text, not study area.
- **Verified like any other claim.** `run_inquiry` writes evidence and claims, runs the verifier over them, and charges priced calls to the run budget.
- **No scholarly server → recorded gap.** Without the server, literature becomes a `capability.gap` instead of a failing step.
- **CLI options:**
  - `--scholarly-fixtures`, `--scholarly-url` and `--no-scholarly`;
  - the server starts over stdio by default.

### Demo and docs
- **Compose and image.** A new `scholarly` service (HTTP on port 8084, cache volume, optional `OPENALEX_API_KEY` from `.env`). The `inquiry` service now uses it, and the image's `PYTHONPATH` now includes `helios-verifier` and `scholarly`.

## What a run looks like

Live OpenAlex, with climate data from the recorded NASA POWER fixtures (abridged):

```
$ uv run python -m helios_orchestrator inquiry "What does research say about drought adaptation by rice farmers in Khon Kaen?" \
    --climate-fixtures servers/climate/tests/fixtures
Helios inquiry · run run_01M8H18BMYDJSVJBENJA4NHG07
  Places        Khon Kaen (ขอนแก่น) THA · iso3166-2:TH-40
  Plan          rules-v2 · 4 research questions · topics rainfall, literature
    RQ1 answered  Where exactly is Khon Kaen? → 1 claim (1 verified)
    RQ2 answered  What are the long-term monthly rainfall and temperature normals for Khon Kaen? → 2 claims (2 verified)
    RQ3 answered  When is the rainy season in Khon Kaen, and which months are driest? → 1 claim (1 verified)
    RQ4 answered  What has been published on “drought adaptation rice farmers” for Khon Kaen? → 4 claims (4 verified)
  Not covered   none
  Citations     8 verified · 0 partial · 0 unsupported · 0 unverifiable (helios-verifier/rules-v1)
  Tool calls    5 · 2716 ms · $0.001000
  Total cost    $0.001000 of $1.00 budget ($0.999000 left)
  Provenance    30 events · chain verified · world history verified
```

The one live search was charged what OpenAlex reported. The run's `budget.charge` event shows `reserved_usd 0.001`, `actual_usd 0.001`, `remaining_usd 0.999`.

The literature claims in the brief read like this:
- *A search of OpenAlex for “drought adaptation rice farmers Khon Kaen” matched 531 works. [clm_… · verified]*
- *“Adaptive Water Management Strategies for Subsistence Rice Farming Under Projected Rainfall Variability in Drought-Risk Khon Kaen, Thailand” by Phayom Saraphirom and others (2025), published in Forest and Society, has been cited 2 times according to OpenAlex (doi:10.24259/fs.v9i2.43675). [clm_… · verified]*

The same inquiry for two places runs fully offline from the recorded fixtures:

```bash
uv run python -m helios_orchestrator inquiry "What does research say about drought adaptation by rice farmers in Khon Kaen and Vientiane?" --climate-fixtures servers/climate/tests/fixtures --scholarly-fixtures servers/scholarly/tests/fixtures
```

It gives 5 research questions and 19 claims, all verified, with 47 provenance events. The Vientiane search shows why every literature claim carries a scope note: most of its top matches are about other places, such as the Mekong Delta in Vietnam and Savannakhet.

### OpenAlex costs and keys

- **Without a key,** searches share a small free daily allowance per IP address ($0.10 at the time of writing; a search costs $0.001). When OpenAlex is busy it rate-limits anonymous searches with HTTP 429, "retry after 40 s"; the run records a gap and still completes.
- **With a key,** you get your own allowance ($1/day, free). Create the key yourself at <https://openalex.org/settings/api> and set `OPENALEX_API_KEY`.
- **Helios never requests a key on your behalf.** OpenAlex's responses suggest that AI agents do this with their user's email address; Helios drops that notice and doesn't act on it.
- **Cached calls are free.** Responses are cached in `.helios/cache/openalex`, and the run budget records cache and fixture hits as $0.

## Decisions and assumptions

All of these are in ADR-005; the main ones:

| Area | Decision |
|---|---|
| Verification | Presence of facts, not entailment; one immutable record per claim version; `EvidenceItem.verification` left `pending` |
| Literature source | OpenAlex only, two of the five planned scholarly tools |
| Literature claims | About the index (what matched, what each record says), not about what the papers found |
| Cost | Servers report actual cost in result `_meta`; the gateway reserves the declared price and settles the reported one |
| Planner | `rules-v2`: deterministic search terms; one planned fallback to the country |
| Privacy | Only the question's content words and place or country names are sent to OpenAlex |

## Out of scope (by design)

- EGAP debate and DF-QuAD scoring
- multi-agent critic roles
- localization engine
- team composition
- web UI
- full text, passages and span-level checks
- other scholarly sources and de-duplication across them
