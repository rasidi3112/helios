# ADR-006: A limited debate engine

- **Status:** Accepted
- **Date:** 2026-11-28
- **Revisit:** when DF-QuAD scoring, the judge and the specialised critics arrive

## Context

DESIGN.md §3.2 describes the Evidence-Grounded Argumentation Protocol (EGAP):
- typed arguments that must cite verified evidence;
- proponents and several critic roles;
- a judge that weighs edges;
- DF-QuAD scores;
- up to three rounds with early termination;
- selection of claims by materiality.

The goal is a **limited** debate, so that important claims are challenged before anyone relies on them. It needs:
- arguments, stored with a debate record;
- a rule-based verdict;
- an optional step in the inquiry.

Out of scope: DF-QuAD, multiple critic agents, a weighted argument graph, early termination and localization.

## Decisions

### Data model (`packages/helios-world`)

| Area | Choice |
|---|---|
| **`Argument`** | A subset of §3.2.1. `kind` is `support` or `attack`, and attacks carry one of the design's eight `attack_type`s. The design's rebuttals and concessions are **answers**: support arguments with `responds_to` (an attack id) and `response` (`rebuttal` or `concession`). Refinements are deferred. Arguments target the claim, and answers target an attack, so a debate is a tree two levels deep, not a general graph. `evidence_refs` are evidence ids, not source spans. `rule` names the template that wrote the argument; it is empty for model-written ones. There is no `base_score` or `edge_weight`. |
| **Protocol-set fields** | `citation` is the citation verifier's verdict on the argument's own facts. `dismissed` is set when those facts are not in its evidence, or when it cites none of the claim's evidence; a dismissed argument counts for nothing. |
| **`DebateRecord`** | One per claim *version*, holding: <ul><li>the arguments, rounds, verdict and reason;</li><li>the open attacks;</li><li>the claim's citation verdict when the debate ran;</li><li>its materiality, method (`rules` or `rules+model`) and model.</li></ul> |
| **Storage** | A new patch op, `record_debate`. All of a run's debates go in one commit on the run branch: "Debate (rules-v1): …". A record is rejected if: <ul><li>the claim is unknown or retracted, or the version doesn't match;</li><li>argument ids repeat, or an argument is about another claim version;</li><li>an answer targets an attack that isn't in the record;</li><li>an argument cites unknown evidence, or a round is out of range.</li></ul> `state.debate(id)` returns only the current version's debate. The `helios://…/claims` and claim resources include it. |
| **Claim status** | Stays `proposed`. The verdict lives on the debate record. Changing the status would need a new claim version, which would leave the claim's citation check behind on the old one, and acceptance into `main` is a review decision, not built yet. |

### Protocol (`packages/helios-debate`)

- **Rounds.** A deterministic moderator runs two rounds:
  - **Round 1, independent positions:** up to 2 supports (proponent) and up to 2 attacks (critic) from templates, plus up to 2 + 2 from a model when one is configured.
  - **Round 2, answers:** the proponent answers each counted attack it can.
- **Templates (`rules-v1`).** The templates know the claim kinds the inquiry path writes, recognised by subject tags. A challenge is raised only when its condition holds in the stored data:

  | Claim kind | Challenge (attack type) | Condition | Answer |
  |---|---|---|---|
  | Rainy season | Edges near the threshold (`evidence_quality`) | Recomputing the season with the climate server's own `seasonality()` at thresholds 20% lower and higher changes it | none (stays open) |
  | Season comparison | Edges near the threshold | Either place's season changes at ±20% | none |
  | Rain or temperature comparison | Small gap (`evidence_quality`) | Rain gap < 15% of the smaller total; temperature gap < 1 °C | none |
  | Literature record | Place not named (`external_validity`) | The record's title names neither the place nor its local name (the country is noted if named) | none |
  | Literature record | Record, not findings (`scope_overreach`) | always | concession if the claim says "according to OpenAlex" |
  | Search count | Matches are not studies (`scope_overreach`) | always | concession if the claim says "matched" |
  | Any climate claim | Model estimates, not measurements (`evidence_quality`) | evidence design `model_output` | concession if the claim names MERRA-2 |
  | Single-area climate claim | One point, not the area (`external_validity`) | the claim's scope has a point | concession if the claim says "representative point" |
  | Location | Approximate gazetteer (`evidence_quality`) | "approximate" in the scope or evidence | concession if the claim says "approximate" |

  Supports, both data-derived:
  - "every checkable fact appears in the cited evidence" (from the claim's citation check);
  - one argument specific to the kind, such as the share of rain in the season, the record's length, a title that names the place, or a wide gap.
- **Thresholds are assumptions.** The 20% band, 15% and 1 °C are judgment calls about what is fragile for one reanalysis product at single points. They are not taken from the literature, and they are constants in `rules.py`.
- **Every argument is citation-checked.** `CitationVerifier.check_statement` applies the claim rules to the argument. Numbers the template computed (thresholds tried, differences, shares) are declared as `derived` and count as found; every other number, month and quote must be in the cited evidence. This caught a template bug: the critic quoted the gazetteer's point, while NASA POWER reports the data's point rounded, so the critic now quotes the source.
- **Verdict rules**, applied in this order:
  1. `needs_review` if the claim's own citation check is not `verified`.
  2. `needs_review` if an open, counted attack disputes the claim itself (`citation_mismatch`, `contrary_evidence`, `numeric_error`).
  3. `contested` if any counted attack is open.
  4. Otherwise `accepted`.

  Concessions accept a claim's own qualifiers as answers. That doesn't make a claim truer; it shows the claim is honest about its reach.
- **Model debater (optional, `--debate-with-model`).**
  - One structured-output call per claim through the Model Router and the run budget.
  - At most 2 supports and 2 attacks, each with an attack type from the design's list.
  - It contributes round-1 arguments only, and nothing answers its attacks, so a counted model attack stays open.
  - The model never votes: the rules decide the verdict.
  - If the call fails, the template debate stands and the reason says so.
- **Materiality** comes from the planner, set on each research question:
  - locations are `low`;
  - climate normals are `high` when the question uses climate words, otherwise `medium`;
  - seasons, comparisons and literature are `high`.

  `--debate` (or `--debate material`) debates the `high` claims, and `--debate all` debates every claim.
- **Provenance.** These event types are already in §3.5.2.
  - `argument.added`, one per argument. Its inputs are the claim at the head commit and the cited payloads; its output is the argument's hash.
  - `debate.round`, one per round.
  - `debate.closed`, with the verdict; its output is the record's hash.
  - Actors are `debate-proponent`, `debate-critic` and `debate-moderator` (system), or an agent instance for model arguments.

### Claim wording

Every climate claim now names "NASA POWER/MERRA-2". The critic's model-estimates challenge found that the temperature, season and comparison templates didn't. Only the wording changed: the numbers are the same and every claim still verifies.

## Consequences

**Benefits:**
- **The flags are specific.** Claims that rest on fragile choices are flagged with a concrete, checkable reason, such as October's 102.3 mm against a 100 mm cut-off, a 12% rain gap, or a title that never names the place.
- **Debates are reproducible and auditable,** and every argument is held to the same citation rules as the claims.
- **It's cheap.** A template debate makes no model calls.

**Costs:**
- **Templates only know the inquiry's claim kinds.** Any other claim gets only the citation challenge.
- **The thresholds are judgment calls.**
- **No refinement.** A contested claim is not rewritten: the debate surfaces the problem, and a reviewer decides.
- **Provenance is verbose,** at about eight events per debated claim.

**Next:**
- refinements as new, narrower claim versions;
- judge calls on model arguments, and critics on a different model family;
- DF-QuAD strengths;
- early termination;
- debates that feed the review of merges into `main`.
