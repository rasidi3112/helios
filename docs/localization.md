# Localization (Thai)

**Goal:** adapt inquiry results for a non-English audience without changing the evidence. The first target language is Thai (`th-TH`):
- **Language:** the localized brief is in Thai.
- **Local conventions:** it adds local units and Buddhist Era years alongside the original values.
- **Nothing lost:** a mechanical checker confirms that every number, id, quote, month, unit and hedge from the English claims survived.

How this simplifies DESIGN.md §3.6, and why, is recorded in [ADR-008](adr/ADR-008-localization.md).

## Features

### Locale profile and assets
- **`LocaleProfile`** (`helios_l10n.profile`), a subset of §3.6.2: locale, language and native name, script, calendar and how it is shown, numbering, unit policy, audience, expertise, channel, review policy, assets.
- **`locales/en`** is the source language and needs no assets.
- **`locales/th-TH`:**
  - **calendar:** Buddhist Era years shown alongside CE years;
  - **units:** rai as the land unit, with hectares in parentheses, and rainfall as water per rai for farmers and extension workers;
  - **numbering:** Latin digits.
- **Thai assets:**
  - `glossary.toml`: Thai names for every gazetteer place and country, plus preferred terms;
  - `lexicon.toml`: verdicts, debate challenges, gap topics, outcomes, match types, months and hedge markers;
  - `labels.toml`: the brief's fixed text;
  - `sentences.toml`: the sentence templates.
- **Checked by tests:** the assets cover every code Helios records, and labels add no digits of their own.

### Localization pipeline
- **Optional:** `run_inquiry(locale="th-TH")` adds a `context_brief@th-TH` deliverable after the English brief. The English brief and the world model are left exactly as they were.
- **Generated in Thai from structured content** (`BriefDoc`), using labels and lexicon. Claim statements go sentence by sentence through **sentence templates**: 20 sentence forms and 6 list forms covering every sentence the claim templates and debate refinements write.
- **Copied as is:** numbers, ids, DOIs, codes and quoted titles. Place names, months, spans and periods are localized.
- **Equivalents alongside, never instead:**
  - Buddhist Era years next to the CE years of a data period;
  - land areas in rai, with the original in parentheses;
  - rainfall as water per rai for farmers (1 mm on 1 rai = 1.6 m³).
- **Optional model** (`--localize-with-model`): one structured-output call for sentences no template covers, through the Model Router and the run budget.
- **Provenance:**
  - `l10n.stage` events (`generate`, `model`, `check`), each with a summary;
  - the full segment report stored as a payload;
  - a `deliverable.rendered` event for the Thai brief.

### Invariant check
- **What `helios_l10n.invariants.check` compares** in each localized sentence against its English source:
  - numbers by value, with nothing new except declared equivalents, each recomputed exactly;
  - ids, DOIs and quoted text, verbatim;
  - months;
  - units;
  - approximation, possibility and negation, neither dropped nor added.
- **Fallback:**
  - a failing sentence keeps its English text, marked `[EN]`;
  - if the whole brief loses a claim id or verdict, the Thai deliverable becomes the English brief under a Thai note.
- **Tests:**
  - every real claim sentence passes the check;
  - each kind of tampering is caught: changed, dropped or added numbers, swapped months, lost negations, possibilities and approximations, altered DOIs, titles and admin ids, and missing units;
  - wrong or undeclared equivalents are caught;
  - a sloppy model translation keeps its English;
  - the whole-brief fallback works.

### Integration and demo
- **CLI flags:**
  - `--locale th-TH`;
  - `--audience farmer` (or another audience);
  - `--localize-with-model`.
  The run summary gains a "Localized" line, and the Thai brief is printed in place of the English one; `--json` has both.
- **Fails fast:** an unknown locale is refused before any work is done.

## What a run looks like

Offline, from the recorded fixtures (abridged):

```
$ uv run python -m helios_orchestrator inquiry "Compare the rainy seasons in Khon Kaen and Vientiane." --debate \
    --locale th-TH --audience farmer --climate-fixtures servers/climate/tests/fixtures --no-scholarly
  Debate        9 debated (material) · 9 accepted · 0 contested · 0 needs review · 5 refined first (helios-debate/rules-v2)
  Localized     th-TH (farmer) · 16 of 16 sentences from templates, 0 by model, 0 kept in English · 16 checked, 0 failed · localized (helios-l10n/templates-v1)
  Provenance    56 events · chain verified · world history verified

──── context_brief@th-TH ─────────────────────────────────────

### RQ2 · ปริมาณฝนและอุณหภูมิเฉลี่ยรายเดือนระยะยาวของขอนแก่นและเวียงจันทน์เป็นอย่างไร
- ปริมาณฝนเฉลี่ยรายปีระยะยาว ณ จุดตัวแทนของขอนแก่น อยู่ที่ประมาณ 1,366 มม. หรือคิดเป็นน้ำฝนราว 2,186 ลูกบาศก์เมตรต่อไร่
  (มกราคม 2001 - ธันวาคม 2025 หรือ พ.ศ. 2544 - 2568, NASA POWER/MERRA-2) [clm_… · ตรวจสอบแล้ว · ผ่านการโต้แย้ง]

### RQ3 · ฤดูฝนของขอนแก่นและเวียงจันทน์อยู่ในช่วงใด และเดือนใดแล้งที่สุด
- ณ จุดตัวแทนของขอนแก่น ฤดูฝนอยู่ในช่วงเดือนพฤษภาคมถึงเดือนตุลาคม (6 เดือนที่มีฝนเดือนละมากกว่า 100 มม.) …
  ช่วงต้นและปลายฤดูฝนขึ้นกับเกณฑ์ 100 มม.: หากใช้เกณฑ์ 120 มม. ฤดูฝนจะเป็นช่วงพฤษภาคมถึงกันยายน
  และหากใช้เกณฑ์ 80 มม. จะเป็นช่วงเมษายนถึงตุลาคม [clm_… · ตรวจสอบแล้ว · ผ่านการโต้แย้ง · ปรับถ้อยคำแล้ว]

## การตรวจสอบการแปล
- ข้อความ 16 ส่วน: แปลด้วยแม่แบบ 16 ส่วน แปลด้วยแบบจำลอง 0 ส่วน และคงภาษาอังกฤษ 0 ส่วน
- ตัวเลข 66 ค่า รหัส 2 รหัส ข้อความในเครื่องหมายคำพูด 0 ข้อความ และชื่อเดือน 39 ชื่อ ตรงกับต้นฉบับทุกส่วนที่แปล
- ค่าที่เพิ่มให้ผู้อ่านไทย (คำนวณจากต้นฉบับและตรวจสอบแล้ว): พ.ศ. 2544 คือ ค.ศ. 2001; …; น้ำฝน 2,186 ลูกบาศก์เมตรต่อไร่ คำนวณจากฝน 1,366 มม. …
```

(Lines are wrapped here; the brief has one line per claim.)

In English, the first claim reads: *mean annual rainfall at Khon Kaen's representative point is about 1,366 mm, or about 2,186 m³ of water per rai*. The data period reads *January 2001 – December 2025, or BE 2544–2568*. Every number and month is the English claim's. The m³-per-rai and Buddhist Era values are additions, each recomputed by the checker and listed in the localization section.

The claim's tag keeps both checks: ตรวจสอบแล้ว (citations verified) and ผ่านการโต้แย้ง (accepted in debate). A refined claim also carries ปรับถ้อยคำแล้ว (refined); its refinement is shown in Thai in the debate section, along with the challenge it lost to.

**With literature:** the two-place literature question with `--debate --locale th-TH` localizes all 27 of its sentences, and all 27 pass the check.
- **Titles and search queries stay as written,** inside “quotes”.
- **The rest of each record is in Thai,** e.g. “Future rice farming threatened by drought in the Lower Mekong Basin” โดย Hyunwoo Kang และคณะ (2021) ตีพิมพ์ใน Scientific Reports ได้รับการอ้างอิง 103 ครั้งตามข้อมูลของ OpenAlex (doi:10.1038/s41598-021-88405-2) …
- **Each Vientiane record's refinement** reads: ชื่อเรื่องไม่ได้ระบุเวียงจันทน์ จึงเป็นเพียงผลการค้นหาที่ตรงคำค้น ไม่ใช่งานที่ทราบว่าศึกษาเวียงจันทน์ (*the title does not name Vientiane, so it is a search match, not a study known to be about Vientiane*).

**Audit:** `python -m helios_prov show <run_id> --type l10n.` prints two lines:

```
l10n.stage  th-TH: 16 of 16 sentences from templates (farmer)
l10n.stage  th-TH: 16 template, 0 model, 0 kept in English; 16 checked, 0 failed
```

## Decisions and assumptions

All of these are in ADR-008; the main ones:

| Area | Decision |
|---|---|
| Source of truth | The English claims in the world model. Localization writes only a deliverable. |
| Generation | Thai assembled from structured content; claim sentences through templates; a model only for sentences no template covers |
| Numbers | Latin digits, unchanged. Buddhist Era years, rai and m³ per rai are shown alongside, never instead. |
| Check | Mechanical: numbers, ids, quotes, months, units, hedges and negations. A failing sentence keeps its English; a failing brief falls back to English. |
| Verdicts | Every claim keeps its citation and debate verdicts in Thai; argument detail stays in the (English) claims table. |
| Review | Not yet reviewed by native speakers. The profile's review policy is `spot_check`. |

## Out of scope (by design)

- more locales
- Thai digits, style guides and reading levels
- model checks of conditions, back-translation, and regenerate-on-violation
- PDF, SMS and IVR
- cultural adaptation beyond translation
- web UI
