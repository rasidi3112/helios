# ADR-007: Claim refinement, grouped debate provenance and verdict rules v2

- **Status:** Accepted
- **Date:** 2026-11-28
- **Revisit:** with DF-QuAD scoring and the judge (§3.2), which would replace the categorical strengths

## Context

The first debate engine ([ADR-006](ADR-006-debate.md)) left three problems:
- **No way forward for a contested claim.** The debate flagged it, but there was nothing to do about it.
- **Verbose provenance.** Every argument and every round was its own event, about eight per debate.
- **A blunt verdict.** Any open attack contested a claim, however thin, and the thresholds were scattered as constants.

This strengthens the debate without building EGAP, DF-QuAD or multiple critic agents.

## Decisions

### 1. Refinement as a new claim version

- **Trigger.** A debate ends `contested` and at least one open attack has a refinement rule (`REFINEMENTS` in `rules.py`).
- **What it adds.** One condition sentence per refinable open attack, appended to the statement:

  | Open challenge | The refined claim adds |
  |---|---|
  | Season edges near the threshold | how the season (or the comparison) changes at the thresholds either side, e.g. "Its start and end depend on the 100 mm threshold: with 120 mm the season would run May to September, and with 80 mm April to October." |
  | Small gap | "The gap, about 150 mm (12% of the smaller value), is small for model estimates at single points and may not hold for area averages or another data set." |
  | Title does not name the place | "Its title does not name Vientiane, so it is a search match, not a study known to be about Vientiane." |
  | Model estimates / one point / record not findings / matches not studies / approximate boundary | the qualifier the claim lacked: the named source, "the representative point (…)", "according to OpenAlex", "matched", "approximate" |

- **Computed numbers become evidence.** This adds a new evidence design and source kind, both called `computation`. Its payload holds the values, the method and the ids of the evidence they were computed from. The refined claim cites it, plus any evidence the condition relies on, such as the monthly climatology behind an alternative season. The **unchanged** citation verifier then checks the refined claim; claims get no exemption for derived numbers.
- **Kept only if it verifies.** Otherwise the drafted refinement is noted on the debate, and the original version stands.
- **Debated again,** once, with the same rules. New answer rules concede a challenge that the refined wording already meets. There is at most one refinement per claim per run, so the loop cannot run away.
- **Links in both directions, checked by the world model.**
  - `DebateRecord.refinement` is `"<claim id>@<next version>"`.
  - `Claim.refined_from_debate` names the debate.
  - A supersede that names a debate which didn't lead to it is rejected, and so is a debate that points anywhere but the next version.
  - Every debate is kept per claim (`state.debate_history`), and the original statement stays in the claim's version history.
- **One commit.** The ops land in this order: `record_debate` (v1, linked) → `add_evidence` (computation) → `supersede_claim` (v2) → `record_verification` (v2) → `record_debate` (v2).
- **Why a version, not a new claim.** The claim id stays stable for everything that refers to it (research-question outcomes, briefs), the world model already keeps version history, and DESIGN.md §3.2.3 defines a refinement as a new claim version.
- **What it is not.** A refinement makes a claim say more about its limits; it does not make it truer. The brief shows exactly what was added and what the first version lost to.

### 2. Grouped debate provenance

- **One event per debate.** Each debate (one claim version) is one `debate.closed` event. `argument.added` and `debate.round` are no longer emitted; the types stay in the vocabulary, and older runs still verify.
- **What the event carries:**
  - activity: a one-line `summary`, the counts, open challenges, refinement links, notes and the config hash;
  - inputs: the claim version (content hash), the debate configuration (payload) and the cited evidence payloads;
  - outputs: the **full debate record** as a payload, every argument with its citation check and strength, plus any computation payloads. `helios_prov verify` checks that they exist and match their hashes.
- **The refined version's citation check** is recorded as `evidence.verified`, which now carries a summary too.
- **Readable audit commands:**
  - `helios_prov show` prints each event's summary and filters with `--type` (a trailing dot matches a prefix, e.g. `--type debate.`);
  - `helios_world show` notes refinements, and `show --debates` prints every argument, answer and verdict.
- **Effect.** The same two-place debate logged 108 events before this change. It now logs 43 without refinement, and 53 with five refinements.

### 3. Verdict rules v2 (`rules-v2`)

- **Each counted attack gets one strength.** These are categorical, not numeric scores.

  | Strength | Meaning |
  |---|---|
  | `strong` | Grounded in specific facts of the evidence: a configured template rule (season edges, small gap, place not named, failed citations), or a model attack whose facts the verifier found |
  | `caveat` | A standing limit of that kind of evidence (model estimates, one point, record not findings, matches not studies, approximate boundary). It contests only if the claim's wording ignores it. |
  | `weak` | States no fact its evidence contains: an assertion, typically from the model |
  | `redundant` | Makes the same point as another attack. Two template rules are never redundant. |

  Two attacks make the same point when they have the same attack type and their content words overlap by at least 60% of the shorter statement (the overlap coefficient). Within such a group, an answered attack represents the rest, otherwise the strongest one does.
- **The verdict, in this order:**
  1. `needs_review` if the claim's own citations fail.
  2. `needs_review` if an open, strong attack disputes the claim itself (`citation_mismatch`, `contrary_evidence` or `numeric_error`).
  3. `contested` if an open strong or caveat attack stands.
  4. Otherwise `accepted`. Weak, repeated and dismissed arguments don't count; they add **notes** ("accepted with notes" in the brief).

  An attack with evidence still contests, and one without it can't, unless `weak_attacks_contest` is set.

### 4. One configuration

- **`DebateConfig`** (`helios_debate/config.py`) holds every threshold and switch:
  - the season band, the rain and temperature gaps, and the round sizes;
  - which rules are strong or caveats, and which attack types dispute;
  - the weak-attack switch, the redundancy overlap, and refinement on or off.
- **It is validated, and overridable** from TOML or JSON (`--debate-config FILE`, or `HELIOS_DEBATE_CONFIG`). `packages/helios-debate/debate-config.example.toml` documents it, and a test keeps that file equal to the defaults.
- **Traceable.** Every `DebateRecord` carries the configuration's hash, and every `debate.closed` cites the stored configuration.

## Consequences

**Benefits:**
- Contested claims come out as honest, conditional claims rather than dead ends, and each change is checked, linked and visible.
- An audit reads one line per debate, with the detail one command away.
- Verdicts weigh evidence: a thin or repeated challenge no longer blocks a claim, and a fact-backed dispute still sends it to review.

**Costs:**
- **Refinements are templates.** They can only add the conditions the rules know about.
- **Matching is literal.** Answer rules recognize refined wording by phrase, so a reworded template could stop matching. The tests pin the current phrasing.
- **Redundancy is lexical.** A content-word overlap can miss a paraphrase or merge two different points of the same type.
- **Version history matters.** Briefs and claim indexes show the refined version; the original is one step away, in the claim's history.

**Next:**
- refinements that narrow the scope itself (areas, period), not only add conditions;
- judge calls for model arguments;
- DF-QuAD strengths in place of the categories;
- feeding debate outcomes into the review of merges into `main`.
