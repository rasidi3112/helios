# Debate

**Goal:** challenge the claims that matter before anyone relies on them.
- Each important claim gets supporting and attacking arguments.
- The arguments and a verdict (`accepted`, `contested` or `needs_review`) are recorded in the world model.
- The inquiry output says which claims did not survive the challenge, and why.

How this simplifies DESIGN.md §3.2, and why, is recorded in [ADR-006](adr/ADR-006-debate.md).

## Features

### Debate data model (`packages/helios-world`)
- **`Argument`:**
  - id, claim id and version, `kind` (support or attack), statement and `evidence_refs`;
  - author, round, and `attack_type` from the design's eight types;
  - for answers, `responds_to` and `response` (rebuttal or concession);
  - the template `rule`;
  - two protocol-set fields: `citation` (the verifier's verdict on the argument) and `dismissed`.
- **`DebateRecord`:** one per claim version, with arguments, rounds, verdict, reason, open attacks, the claim's citation verdict, materiality, method and model.
- **Stored by a new patch op, `record_debate`,** checked when applied:
  - the claim exists and the version matches;
  - argument ids are unique, and each argument is about that claim version;
  - answers target attacks in the same record;
  - cited evidence exists, and rounds are in range.
- **Read back:** `state.debate(id)` returns the current version's debate only. The `helios://…/claims` and claim resources include it, commit activity lists the debated claims, and `helios_world show` prints each claim's verdict.

### Debate runner (`packages/helios-debate`)
- **Round 1:** up to 2 supports and 2 attacks per claim from `rules-v1` templates, each grounded in a stored source. Attacks fire only when the data supports them:
  - season edges that move when the 100 mm threshold shifts ±20%, recomputed with the climate server's own method;
  - comparisons separated by less than 15% (rain) or 1 °C;
  - literature records whose title doesn't name the place;
  - the general limits of model estimates and of single points.
- **Round 2:** the proponent answers an attack when the claim's own wording already meets it, as a concession.
- **Every argument goes through the citation verifier** (`check_statement`, with computed numbers declared). Arguments whose facts aren't in their evidence are dismissed.
- **Optional model debater** (`--debate-with-model`): up to 2 + 2 more arguments per claim through the Model Router and the run budget, under the same checks.
- **Provenance:** `argument.added` per argument, `debate.round` per round, `debate.closed` per claim, and one "Debate (rules-v1): …" commit on the run branch.
- **In `run_inquiry`:**
  - `debate="material"` (CLI `--debate`) debates the claims of high-materiality research questions, as the planner marks them;
  - `debate="all"` (CLI `--debate all`) debates every claim;
  - the default is off.

### Basic verdict
- **The rules, in order:**
  1. `needs_review` if the claim's own citations don't check out;
  2. `needs_review` if an open, counted attack disputes the claim itself (citation mismatch, contrary evidence or numeric error);
  3. `contested` if any counted attack is unanswered;
  4. otherwise `accepted`.
- **Stored on the `DebateRecord`.** Claim status stays `proposed` (ADR-006).
- **Shown in the inquiry output:**
  - the CLI shows tallies per research question and a Debate line;
  - the brief tags each claim with its verdict and adds a "Debate" section listing every open challenge;
  - the claims table carries the full records.

### Tests, demo and docs
- **Tests:**
  - world-record invariants;
  - the debate rules on real recorded data;
  - a table of the verdict rules;
  - the model debater with a scripted model;
  - inquiries with `material`, `all` and off;
  - a CLI run with `--debate`.

## What a run looks like

Offline, from the recorded fixtures (abridged):

```
$ uv run python -m helios_orchestrator inquiry "Compare the rainy seasons and flood risk in Khon Kaen and Vientiane." --debate \
    --climate-fixtures servers/climate/tests/fixtures --no-scholarly
  Plan          rules-v2 · 4 research questions · topics rainfall, seasonality
    RQ1 answered  Where exactly are Khon Kaen and Vientiane? → 2 claims (2 verified)
    RQ2 answered  What are the long-term monthly rainfall and temperature normals for Khon Kaen and Vientiane? → 4 claims (4 verified · 4 accepted)
    RQ3 answered  When is the rainy season in Khon Kaen and Vientiane, and which months are driest? → 2 claims (2 verified · 2 contested)
    RQ4 answered  How do Khon Kaen and Vientiane compare on rainfall and temperature? → 3 claims (3 verified · 3 contested)
  Citations     11 verified · 0 partial · 0 unsupported · 0 unverifiable (helios-verifier/rules-v1)
  Debate        9 debated (material) · 4 accepted · 5 contested · 0 needs review (helios-debate/rules-v1)
  Provenance    108 events · chain verified · world history verified
```

Every claim's citations check out, but five claims don't survive the challenge, for reasons in the data:
- **Khon Kaen's season** runs May to October only because October has 102.3 mm against a 100 mm cut-off. With 120 mm it would end in September; with 80 mm it would start in April.
- **Vientiane's season** would run into October if the cut-off were 80 mm, since October has 84.9 mm.
- **The season comparison** disappears at 120 mm, where both places run May to September.
- **The other two comparisons** have small gaps for single-point reanalysis: 150 mm (12%) of annual rain, and 0.6 °C.

The four climate normals are accepted. Both challenges to each are answered by the claim's own wording: it names NASA POWER/MERRA-2 and says "at the representative point".

One debate in full: the Khon Kaen rainy season, from the claims table.

| Round | Argument | Citation | Statement |
|---|---|---|---|
| 1 | support | unverifiable | Every checkable fact in the statement appears in the evidence it cites (checked by helios-verifier/rules-v1). |
| 1 | support | verified | The rainy season brings about 88% of the year's rain, so wet and dry months are clearly apart. |
| 1 | attack · evidence_quality | verified | Where the season starts and ends depends on the 100 mm cut-off: October has 102.3 mm and April has 81.0 mm. With 120 mm it would run May to September; with 80 mm, April to October. |
| 1 | attack · evidence_quality | unverifiable | These figures are model estimates (NASA POWER climatology (MERRA-2)), not measurements from rain gauges or weather stations, so local records may differ. |
| 2 | support · concession to the previous attack | unverifiable | The statement names its source (NASA POWER/MERRA-2), so it does not present model estimates as measurements. |

**Verdict: contested**, with one open challenge (the threshold). "Unverifiable" means the argument has no numbers, months or quotes to check; it still counts. The threshold attack's 120 and 80 are declared as derived, and its 100, 102.3 and 81.0 were found in the cited evidence.

**With literature:** the same debate on "What does research say about drought adaptation by rice farmers in Khon Kaen and Vientiane?" (add `--scholarly-fixtures servers/scholarly/tests/fixtures`) debates 17 claims: 9 accepted and 8 contested.
- **Accepted:** the three Khon Kaen records, whose titles name Khon Kaen.
- **Contested:** the three Vientiane records, because their titles never name Vientiane. One names only "Lao"; another is about the Mekong Delta in Vietnam.

## Decisions and assumptions

All of these are in ADR-006; the main ones:

| Area | Decision |
|---|---|
| Arguments | Supports and attacks, with answers as supports that respond to an attack; a tree two levels deep, no weights |
| Who argues | Template proponent and critic (`rules-v1`); an optional model adds round-1 arguments only |
| Grounding | Every argument is citation-checked; derived numbers are declared; failing arguments are dismissed |
| Verdict | Rules on open attacks and the claim's own citation check; no scores, no judge, the model never votes |
| Where it lives | One `DebateRecord` per claim version, via `record_debate`; claim status unchanged |
| Which claims | Materiality from the planner; `--debate` debates the high-materiality claims, `--debate all` every claim |
| Thresholds | ±20% for season edges, 15% for rain gaps, 1 °C for temperature gaps: judgment calls, kept as constants |
| Claim wording | Every climate claim names NASA POWER/MERRA-2, after the critic flagged the templates that didn't |

## Out of scope (by design)

- DF-QuAD scoring and argument strengths
- multiple specialised critic agents and a judge
- a formal argument graph with edge weights
- early termination
- refinements (new, narrower claim versions)
- localization
