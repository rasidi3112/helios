# Locales

One folder per locale (BCP 47 tag). Each holds a `profile.toml` (see `helios_l10n.profile.LocaleProfile`) and the assets it names:

| File | What it holds |
|---|---|
| `profile.toml` | Language, script, calendar, numbering, unit policy, audience, review policy, and the asset files below |
| `glossary.toml` | Place names, country names and preferred terms in the target language |
| `lexicon.toml` | Labels for the codes Helios records: citation and debate verdicts, debate challenges, gap topics, outcomes, months |
| `labels.toml` | The fixed text of a localized brief: headings, research-question templates, phrases |
| `sentences.toml` | Templates turning each sentence the claim templates write in English into the target language |

`en` is the source language: claims are written in English, so it needs no assets.

**The rule:** localization changes presentation only (DESIGN.md §3.6.1). It must never change a claim's content, numbers, conditions or verdicts.
- **Equivalents are added, never substituted.** Local units (rai) and local calendar years (พ.ศ.) are added next to the original values.
- **Every localized segment is checked** against its English source by `helios_l10n.invariants`. A segment that fails keeps its English text.
- **Labels and templates must not add digits of their own.**

To add a locale, copy `th-TH`, translate the assets, and run `uv run pytest packages/helios-l10n`.
