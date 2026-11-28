# ADR-008: Limited localization (Thai first)

- **Status:** Accepted
- **Date:** 2026-11-28
- **Revisit:** when a second non-English locale is added, or when native-speaking reviewers start reviewing output

## Context

DESIGN.md §3.6 describes an adaptive localization layer:
- **its principle** (§3.6.1): localize presentation, never evidence;
- **a rich locale profile** (§3.6.2);
- **an eight-step pipeline** (§3.6.3): content selection, structure plan, generation in the target language, locale formatting, a mechanical-then-model invariant check, readability, rendering and review routing;
- **calibrated uncertainty language** (§3.6.4).

The goal is one more language (Thai), a basic pipeline after the brief, and a basic invariant check. It must not change any claim content or number.

## Decisions

### 1. One package and plain-text assets

- **The code** lives in `packages/helios-l10n`:
  - `profile` (`LocaleProfile`, `Locale`, `load_locale`);
  - `templates` (the sentence-template engine);
  - `invariants` (the checker);
  - `pipeline` (`Localizer` and the brief).
- **The assets** live in `locales/<locale>/`, as TOML so a reviewer can edit them: `profile`, `glossary` (places, countries, terms), `lexicon` (labels for verdicts, challenges, gaps, outcomes, months, hedge markers), `labels` (the brief's fixed text) and `sentences` (sentence templates).
- **Locales:** `en` is the source and needs no assets; `th-TH` is the first target. Tests check that the Thai assets cover every verdict, debate rule, gap topic, gazetteer place, country and month Helios records, and that labels add no digits of their own.

### 2. A subset of the locale profile

| Kept | Locale, language and native name, script, calendar (with `calendar_display`), numbering (Latin digits only), units (land area primary and secondary, unit labels, the audiences that see water per land unit), audience, expertise, channel (`web` only), review policy, assets |
|---|---|
| **Deferred** | Reading level, presentation strategy, style-guide URI, an uncertainty lexicon separate from the verdict labels, channels other than Markdown |

### 3. Generated in the target language, sentence by sentence

- **No document-level translation.** The localized brief is assembled in Thai from a structured `BriefDoc` (places, research questions, claims with their citation and debate verdicts, refinements, gaps, sources), using the locale's labels and lexicon. No document is translated as a whole.
- **Claims go sentence by sentence.** The only free text is the claim statements. Each sentence is matched to a **sentence template**: a regular expression for one sentence shape the inquiry's claim templates (and debate refinements) write in English, paired with its Thai form.
  - **Copied as is:** numbers, ids, codes and quoted titles.
  - **Localized by filters:** place names, months, month spans, data periods and lists.
  - There are 20 sentence and 6 list templates, which cover every sentence the current templates write.
- **Why templates, not generation from structured values.** The design generates from a language-neutral `SynthesisDoc`, which Helios doesn't have yet: claims are stored as English statements. Templates keyed to those sentences give the same result for today's claim templates. They are deterministic and offline, and they cannot drift from the stored statement, because they read that statement.
- **A model, optionally, only for what no template covers** (`--localize-with-model`). It is one structured-output call, through the Model Router and the run budget, for the sentences no template covers, with the glossary in the prompt. Its output is checked like any other segment.
- **The world model is never written to.** The localized brief is one more deliverable (`context_brief@th-TH`), and the English brief is left unchanged; a test compares it with a run without localization.

### 4. Locale formatting: equivalents alongside, never instead

- **Digits stay Latin** (`numbering = "latn"`), as in most Thai technical writing.
- **Buddhist Era years** are shown next to the CE years of a data period: "มกราคม 2001 - ธันวาคม 2025 หรือ พ.ศ. 2544 - 2568". Publication years stay CE.
- **Land area in rai.** Hectares and km² become rai, with the original in parentheses (1 rai = 1,600 m²).
- **Water per rai.** For the `farmer` and `extension_worker` audiences, an annual rainfall total is also shown as water per rai. 1 mm on 1 rai is 1.6 m³, so 1,366 mm becomes about 2,186 m³ per rai.
- **Every added value is recorded and checked.** Each is an `Addition` (kind, value, source value, a Thai explanation). The checker recomputes it exactly, and the brief lists every added value under "การตรวจสอบการแปล" (localization check).

### 5. A mechanical invariant check, with fallback

- **What each localized segment must keep from its English source:**
  - **Numbers,** compared by value, with nothing new unless it is a declared equivalent that is exactly right.
  - **Identifiers and quoted text, verbatim:** claim, evidence and admin-area ids, DOIs, OpenAlex work ids, and “quoted” titles and queries.
  - **The same months.**
  - **Units:** millimetre and °C values still carry their unit.
  - **Hedges and negations, both ways.** Approximation (`about` before a number, `approximate`), possibility (`may`) and negation (`not`, `no`) must appear in the target exactly when they appear in the source. The Thai markers live in the lexicon, including words that contain a marker but are not one (ค่าประมาณ, "an estimate").
- **A segment that fails keeps its English text,** marked `[EN]`.
- **The whole brief is checked too.** Every claim id must be present, with its citation and debate verdicts. If any is missing, the Thai deliverable becomes the English brief under a Thai note.
- **Not built yet:** the design's model check of conditions, back-translation, and regenerating a failing segment (at most twice) before human review.

### 6. Verification and debate stay visible

- **Each claim's tag** carries its verdicts, e.g. `[clm_… · ตรวจสอบแล้ว · ผ่านการโต้แย้ง · ปรับถ้อยคำแล้ว]`.
- **The citation and debate summaries** are in Thai.
- **Each refinement** shows its first verdict, the challenges it lost to (named from the lexicon) and what the refinement added, in Thai.
- **Argument-level detail** stays in English, in the claims table and the `helios://` claim resources.

### 7. Provenance

- **Three `l10n.stage` events**, each with a `summary`:
  - `generate`: how many sentences came from templates;
  - `model`: when a model was asked;
  - `check`: the outcome, with every segment's source, text, method, additions and check stored as a payload.
- **The localized brief** gets its own `deliverable.rendered` event, with its locale, audience and status.

### 8. Command line

- **New flags:**
  - `--locale th-TH`;
  - `--audience farmer|extension_worker|…`, overriding the profile's default (`general`);
  - `--localize-with-model`.
- **On screen,** the localized brief stands in for the English one; `--json` carries both.
- **An unknown locale** is refused before any work is done.

## Consequences

**Benefits:**
- Thai output for every current claim type, with nothing invented, rounded or dropped, and a mechanical check that says so.
- A failure degrades to English, sentence by sentence, never to a wrong number.
- A new locale is a data task: copy `locales/th-TH`, translate, and run the tests.

**Costs:**
- **Templates track the English claim templates.** A changed English sentence stops matching and stays in English, unless a model is allowed. The test corpus catches this.
- **The Thai wording has not been reviewed by native-speaking practitioners.** The design requires that review before real use (§3.6.3 step 8), and the profile's `review_policy` is `spot_check`.
- **Hedge detection is by marker words.** It catches a dropped "not", but not a subtly reworded condition, which the design leaves to a model check.

**Next:**
- reviewers' edits as pull requests to the glossary and templates;
- a model check of conditions and hedges, and regenerate-on-violation;
- Thai digits as an option;
- more locales (`lo-LA`, `km-KH`, `vi-VN`);
- print and PDF rendering with Thai line breaking.
