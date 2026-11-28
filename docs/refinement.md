# Refinement, debate provenance and weighed verdicts

**Goal:** make the debate's results more useful and cleaner, without building the full EGAP/DF-QuAD system.
- A contested claim is **refined**: a new version states the condition it was missing.
- Debate provenance is **grouped and readable**.
- Verdicts **weigh attacks**: an attack backed by evidence contests a claim, while weak and repeated ones only add notes.
- Every threshold lives in **one configuration**.

What changed relative to the first debate engine and DESIGN.md, and why, is recorded in [ADR-007](adr/ADR-007-refinement-provenance-verdicts.md).

## Features

### Claim refinement
- **When it happens:** a debate ends `contested` and an open challenge has a refinement rule. The claim gets a new version (`supersede_claim`) that appends one condition sentence per such challenge.
- **Computed numbers are evidence.** Values a refinement computes are stored as **computation evidence**, a new evidence design and source kind. Examples are the season at 80 and 120 mm, or a gap and its share. The refined claim cites them, so the unchanged citation verifier checks it.
- **Kept only if it verifies.** Otherwise the drafted refinement is noted on the debate, and the original stands.
- **Debated again,** once. Answer rules concede the challenges that the refined wording meets.
- **Linked both ways, and checked by the world model:**
  - the first debate's `refinement` is `"<claim id>@2"`;
  - version 2's `refined_from_debate` names that debate;
  - all debates are kept per claim (`debate_history`), and the original statement stays in the claim's history.
- **Switchable:** on by default with `--debate`; `--no-refine` turns it off.
- **Tests on real recorded data:** the Khon Kaen and Vientiane seasons, all three comparisons, a Vientiane literature record, refinement switched off, and a refinement whose citations fail (not kept).

### Cleaner debate provenance
- **One `debate.closed` event per debate,** instead of one event per argument plus one per round. It carries:
  - a one-line summary;
  - counts, open challenges, refinement links, notes and the config hash;
  - the **full debate record as a hash-checked payload**, so the run audit still covers every argument.
- **The refined version's citation check** is recorded as `evidence.verified`, now with a summary.
- **Audit commands:**
  - `helios_prov show RUN --type debate.` prints one line per debate;
  - `helios_world show` notes refinements;
  - `helios_world show --debates` prints every argument, answer, strength and verdict.
- **Provenance verification unchanged.** Older runs with per-argument events still verify.

### Better verdict rules (`rules-v2`)
- **Each counted attack gets one strength:**
  - `strong`: grounded in specific facts of the evidence;
  - `caveat`: a standing limit of that kind of evidence;
  - `weak`: states no fact its evidence holds;
  - `redundant`: repeats another attack.
- **The verdict, in order:**
  1. `needs_review` if the claim's citations fail, or an evidence-backed attack disputes the claim;
  2. `contested` if a strong or caveat attack stands;
  3. otherwise `accepted`. Weak, repeated and dismissed arguments only add notes ("accepted with notes").
- **One configuration:** `DebateConfig` in `helios_debate/config.py`.
  - It covers the season band, rain and temperature gaps, round sizes, which rules are strong or caveats, the disputing types, weak attacks, the redundancy overlap and refinement.
  - It's validated and can be overridden from TOML or JSON (`--debate-config FILE`).
  - `packages/helios-debate/debate-config.example.toml` documents it, and a test keeps that file equal to the defaults.
  - Every debate record carries the configuration's hash, and each run stores the configuration itself.
- **Tests:** a table of the verdict rules, strengths, contesting weak attacks, loading the configuration, and a CLI run with a different season band.

### Demo and docs

## What a run looks like

Offline, from the recorded fixtures (abridged):

```
$ uv run python -m helios_orchestrator inquiry "Compare the rainy seasons in Khon Kaen and Vientiane." --debate \
    --climate-fixtures servers/climate/tests/fixtures --no-scholarly
    RQ2 answered  What are the long-term monthly rainfall and temperature normals for Khon Kaen and Vientiane? → 4 claims (4 verified · 4 accepted)
    RQ3 answered  When is the rainy season in Khon Kaen and Vientiane, and which months are driest? → 2 claims (2 verified · 2 accepted · 2 refined)
    RQ4 answered  How do Khon Kaen and Vientiane compare on rainfall and temperature? → 3 claims (3 verified · 3 accepted · 3 refined)
  Debate        9 debated (material) · 9 accepted · 0 contested · 0 needs review · 5 refined first (helios-debate/rules-v2)
  Provenance    53 events · chain verified · world history verified
```

Without refinement these five claims stay contested. Now each one gets a version 2 that states what the critic found, and that version passes:

| Claim | Version 1 lost to | Version 2 adds |
|---|---|---|
| Khon Kaen's rainy season | October has 102.3 mm against a 100 mm cut-off | "Its start and end depend on the 100 mm threshold: with 120 mm the season would run May to September, and with 80 mm April to October." |
| Vientiane's rainy season | October has 84.9 mm | "Its start and end depend on the 100 mm threshold: with 80 mm the season would run May to October." |
| Rain compared | a 150 mm (12%) gap | "The gap, about 150 mm (12% of the smaller value), is small for model estimates at single points and may not hold for area averages or another data set." |
| Temperature compared | a 0.6 °C gap | "A difference of 0.6 °C is small for model estimates at single points and may not hold for area averages or another data set." |
| Seasons compared | the one-month difference vanishes at 120 mm | "The comparison depends on the 100 mm threshold: with 120 mm both run May to September; with 80 mm Khon Kaen's runs April to October (7 months) and Vientiane's runs May to October (6 months)." |

Each version 2 cites a computation evidence item holding the values it states, and its citation check finds every fact. For example, the Khon Kaen season's version 2 has 16 of 16 facts found.

**The audit, one line per debate** (`helios_prov show RUN --type debate.`, abridged):

```
35  debate.closed  clm_…M6 v1 contested: 2 for, 2 against, 1 answered; open: season_edges_near_threshold; refined into v2
36  evidence.verified  clm_…M6 v2 verified: 16 of 16 facts found
37  debate.closed  clm_…M6 v2 accepted: 2 for, 2 against, 2 answered; refines v1 after dbt_…
```

**The world log** shows one debate commit: `Debate (rules-v2): 9 debated, 4 accepted, 5 contested; 5 refined, now 5 accepted`.

**Provenance size** for this debate:
- before grouping: **108** events;
- now, with `--no-refine`: **43** (4 accepted, 5 contested, as without refinement);
- with the five refinements: **53**.

**Literature:** the two-place literature question with `--debate` debates 17 claims, refines 8, and accepts all 17 (81 events). The three Vientiane records keep their bibliographic facts and now say what they are. For example:

> "Farmer participatory varietal selection in Lao lowland rice systems" by Leigh K. Vial and others (2008) has been cited 2 times according to OpenAlex. Its title does not name Vientiane, so it is a search match, not a study known to be about Vientiane.

## Decisions and assumptions

All of these are in ADR-007; the main ones:

| Area | Decision |
|---|---|
| Refinement | A new claim version adds one condition per refinable open challenge. It is kept only if its citations verify, then debated again, at most once per run. |
| Computed values | Stored as `computation` evidence, so claims need no exemption from the citation rules |
| Links | `DebateRecord.refinement` ↔ `Claim.refined_from_debate`, checked by the world model; every debate kept per claim |
| Provenance | One `debate.closed` per debate, with a summary; the full record as a payload; no per-argument events |
| Strengths | Categorical (strong, caveat, weak, redundant), not scores; redundancy by content-word overlap |
| Verdict | An attack with evidence contests; weak, repeated and dismissed arguments only add notes; evidence-backed disputes need review |
| Configuration | Every threshold and switch in `DebateConfig`; hashed onto each record and stored per run |

## Out of scope (by design)

- DF-QuAD scoring and a formal argumentation framework
- multiple specialised critic agents and a judge
- refinements that narrow the scope itself (areas, period)
- localization
- web UI
