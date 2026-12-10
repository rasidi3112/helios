<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/helios-logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/helios-logo-light.svg">
  <img alt="Helios Collective" src="docs/assets/helios-logo-light.svg" width="560">
</picture>

<p>
  <a href="https://github.com/rasidi3112/helios/actions/workflows/tests.yml"><img alt="tests" src="https://github.com/rasidi3112/helios/actions/workflows/tests.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-blue.svg"></a>
  <a href="pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB.svg?logo=python&amp;logoColor=white"></a>
  <a href="https://modelcontextprotocol.io/specification"><img alt="MCP 2026-07-28" src="https://img.shields.io/badge/MCP-2026--07--28-FB8500.svg"></a>
  <a href="https://docs.astral.sh/uv/"><img alt="Built with uv" src="https://img.shields.io/badge/built%20with-uv-DE5FE9.svg"></a>
  <a href="https://glama.ai/mcp/servers/rasidi3112/helios"><img alt="Helios Collective MCP server on Glama" src="https://glama.ai/mcp/servers/rasidi3112/helios/badges/score.svg"></a>
</p>

</div>

# Helios Collective

An MCP-based platform for auditable, localized, cross-domain knowledge synthesis.

Ask a question about a place, for example "When is the rainy season in Khon Kaen?". Helios plans research questions, calls MCP tool servers through a gateway, and records every finding as a cited claim in a versioned world model. Every step lands in a hash-chained provenance ledger, so any answer can be audited back to the tool results it rests on.

```mermaid
flowchart TD
    Q(["Question"]) --> O["Orchestrator<br/>planner · inquiry"]
    O <-->|tool calls| G["MCP gateway<br/>grants · pinning · budgets"]
    G <--> S["MCP servers<br/>geo · climate · scholarly"]
    O -->|cited claims| W[("World model<br/>versioned · helios://")]
    W --> V["Citation verifier"]
    V --> D["Debate<br/>proponent · critic"]
    D -->|"verdicts, refined claims"| W
    W --> L["Localization<br/>en · th-TH"]
    L --> B(["Brief"])
    O & G & W & V & D & L -.-> P[("Provenance ledger<br/>hash-chained")]
```

<p align="center">
  <img alt="Terminal recording of the three make demo targets: a place lookup, an inquiry with debate, and a Thai brief" src="docs/assets/helios-demo.gif" width="820">
  <br>
  <sub>The three <code>make demo</code> targets, run offline: a place lookup, an inquiry with debate and refinement, and the same kind of inquiry with a Thai brief.</sub>
</p>

## Features

- **Provenance by default.** Every model call, tool call, resource read, commit and deliverable is a hash-chained event. Payloads are content-addressed, and `helios_prov verify` checks a whole run.
- **MCP gateway.** It handles server discovery, descriptor pinning, signed per-run grants, JSON-Schema validation and budget accounting, over stdio, Streamable HTTP or in-process.
- **Tool servers:**
  - **geo:** place resolution and bounding boxes over a fixture gazetteer;
  - **climate:** NASA POWER monthly climatology and rainfall seasonality;
  - **scholarly:** OpenAlex work search and lookup, with the actual cost of each call reported;
  - **stats:** World Bank indicators for a country, not for the administrative area. `SP.POP.TOTL` is total population. `AG.YLD.CREL.KG` is cereal yield in kilograms per hectare, not the yield of one crop.
- **Versioned world model.** Claims and evidence live in event-sourced worlds with branches and commits, are served as `helios://` MCP resources, and are checked by `helios_world verify`.
- **Citation verifier.** It checks every number, month, quote, DOI and area id in a claim against the stored source. A model can optionally give a second opinion.
- **Debate.** A template proponent and critic argue over the claims that matter, and every argument is citation-checked. Each claim comes out `accepted`, `contested` or `needs_review`. A contested claim can be refined into a new version that states the conditions it was missing.
- **Localization.** Briefs can also be written in Thai (`th-TH`), generated from the same claims. Rai and Buddhist Era equivalents are shown alongside the original values, and every sentence is checked against its English source.

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or later.

```bash
uv sync
```

```bash
uv run pytest
```

These commands run offline, using recorded NASA POWER, OpenAlex and World Bank responses:

```bash
uv run python -m helios_orchestrator "Khon Kaen"
```

```bash
uv run python -m helios_orchestrator inquiry "Compare the rainy seasons in Khon Kaen and Vientiane." --debate --climate-fixtures servers/climate/tests/fixtures --scholarly-fixtures servers/scholarly/tests/fixtures --stats-fixtures servers/stats/tests/fixtures
```

```bash
uv run python -m helios_orchestrator inquiry "When is the rainy season in Khon Kaen?" --debate --locale th-TH --audience farmer --climate-fixtures servers/climate/tests/fixtures --scholarly-fixtures servers/scholarly/tests/fixtures --stats-fixtures servers/stats/tests/fixtures
```

They are, in order:
1. a place lookup;
2. an inquiry with debate and refinement;
3. the same with a Thai brief.

`make demo` runs all three. Runs are stored in `.helios/`, which is git-ignored.

## Usage

### Place lookup

```bash
uv run python -m helios_orchestrator "Khon Kaen"
```

The output shows the resolved admin area and its bounding box, the MCP server and protocol used, tool and model cost, and whether the provenance chain verified. Names in other scripts work too, e.g. `"ขอนแก่น"`, `"Hà Nội"`, `"Vientiane, Laos"`.

### Inquiries

```bash
uv run python -m helios_orchestrator inquiry "When is the rainy season in Khon Kaen?"
```

Helios then:
1. finds the places in the question and forks a run branch of the `helios-demo` world;
2. plans research questions and calls the geo, climate, scholarly and statistics servers;
3. commits each finding as cited claims;
4. checks every citation;
5. prints a brief in which every claim carries its id and verdict.

| Option | Effect |
|---|---|
| `--place "Can Tho"` | Study an explicit place (repeatable, up to 3) |
| `--deliverable context_brief --deliverable claims_table` | Produce the brief, the claims table, or both |
| `--climate-fixtures DIR`, `--scholarly-fixtures DIR`, `--stats-fixtures DIR` | Use recorded responses instead of the live APIs |
| `--no-scholarly` | Skip the literature server; literature questions are recorded as not covered |
| `--no-stats` | Skip the statistics server; population questions are recorded as not covered |
| `--model claude-opus-5-5` | Have a model write the brief, accepted only if every claim id it cites exists |
| `--verify-with-model` | Ask the model for a second opinion on claims the citation rules can't fully verify |
| `--json` | Machine-readable output |

Questions about research or adaptation also search the literature, for example "What does research say about drought adaptation by rice farmers in Khon Kaen?". A question about population, for example "What is the population of Khon Kaen?", cites the World Bank total for the country. That figure is not the population of the province. A question about yield, for example "What are rice yields in Khon Kaen?", cites the country's cereal yield in kilograms per hectare. That figure is not the rice yield of the province. A question about harvest or production is still recorded as not covered.

### Debate

Add `--debate` after the question to debate the claims that answer it, or `--debate all` to debate every claim.
- **Verdicts:** the brief lists each claim's verdict and every open challenge.
- **Refinement:** contested claims are refined and debated again; `--no-refine` turns this off.
- **Thresholds:** they live in one configuration (`packages/helios-debate/debate-config.example.toml`). Override them with `--debate-config FILE`.
- **Model arguments:** `--debate-with-model` (with `--model`) adds the model's own arguments, which are citation-checked before they count.

### Localization

Add `--locale th-TH` for a Thai brief; `--audience farmer` also shows rainfall as water per rai.
- **What's checked:** every Thai sentence is checked against its English source for numbers, ids, quotes, months, units, hedges and negations. A sentence that fails keeps its English text.
- **What's untouched:** the claims and the English brief stay exactly as they are.
- **Model translation:** `--localize-with-model` lets the model translate sentences no template covers, and those are checked too.

Locale assets live in [locales/](locales/README.md).

### Auditing a run

Every run prints the commands to audit it:

```bash
uv run python -m helios_prov verify <run_id>
```

```bash
uv run python -m helios_prov show <run_id> --type debate.
```

```bash
uv run python -m helios_world verify helios-demo --ref runs/<run_id>
```

```bash
uv run python -m helios_world show helios-demo --ref runs/<run_id> --debates
```

## Web UI

A small web page and HTTP API for inquiries. It runs offline from the recorded responses, like `make demo`:

```bash
make web
```

Then open http://127.0.0.1:8000, type a question, tick **Enable debate** or **Thai locale** if you want them, and press **Run inquiry**. A question written in Thai ticks **Thai locale** itself, and the page labels switch to Thai (the **EN** / **ไทย** switch does the same). The page shows whether every research question was answered, the brief (English, and Thai when asked), the places, the claims with their verification and debate verdicts, and whether the provenance chain verified. Copy buttons sit on the run id and on the audit commands for that run.

The API (`packages/helios-api`) runs each inquiry as `python -m helios_orchestrator inquiry --json`, the same path as the CLI, one at a time:

| Endpoint | What it does |
|---|---|
| `POST /inquiry` | Starts a run. Body: `{"question": "…", "debate": true, "locale": "th-TH"}`; `debate` and `locale` are optional. Returns `202` with the `run_id`. |
| `GET /inquiry/{run_id}` | Status (`queued`, `running`, `completed`, `failed`) and, when done, the brief, which research questions were answered, the claims summary, debate verdicts, the provenance check, and `audit` (the commands that check that run). |
| `GET /health` | Liveness, whether offline fixtures are on, the available locales, the places Helios knows, and (offline) the places with recorded climate data. |

Runs are stored in the ledger and world store as usual (`.helios/`, or `HELIOS_DATABASE_URL` and `HELIOS_PAYLOAD_DIR`).
- **Saved results:** the API also saves each finished run's result as JSON in `api-runs/` next to the payload directory (or in `--runs-dir`). `GET /inquiry/{run_id}` and run links therefore still work after a restart. Only finished runs are saved.
- **Access:** the API has no authentication and listens on 127.0.0.1 by default.

For live data, start it without fixtures:

```bash
uv run python -m helios_api
```

## Configuration

| Variable | Purpose |
|---|---|
| `HELIOS_DATABASE_URL` | Ledger and world store: `sqlite:///path`, `postgresql://…` or `memory://` (default `sqlite:///.helios/ledger.sqlite`) |
| `HELIOS_PAYLOAD_DIR` | Payload store directory (default `.helios/payloads`) |
| `ANTHROPIC_API_KEY` | Needed only for `--model claude-…` |
| `OPENALEX_API_KEY` | Optional: your own OpenAlex allowance. Without a key, searches share a small daily allowance. |
| `HELIOS_GRANT_SECRET` | Key for signing tool grants (default: random per process) |
| `HELIOS_API_RUNS_DIR` | Where the web API saves finished runs (default: `api-runs/` next to the payload directory) |

## Docker Compose

This starts PostgreSQL and the geo, climate and scholarly servers over HTTP, then runs the demos:

```bash
docker compose -f deploy/compose/docker-compose.yml up --build
```

```bash
docker compose -f deploy/compose/docker-compose.yml run --rm inquiry "Compare the rainy seasons in Khon Kaen and Vientiane" --debate
```

```bash
docker compose -f deploy/compose/docker-compose.yml --profile test run --rm tests
```

The `web` service serves the web UI and API at http://127.0.0.1:8000 with live data:

```bash
docker compose -f deploy/compose/docker-compose.yml up --build web
```

Add the offline override to run the stack from the recorded NASA POWER and OpenAlex responses, with no outbound internet:

```bash
docker compose -f deploy/compose/docker-compose.yml -f deploy/compose/docker-compose.offline.yml up --build web
```

CI checks the stack offline on every push with `deploy/compose/smoke-test.sh`. The script:
1. builds the image;
2. runs the test suite in it against PostgreSQL;
3. runs a place lookup and an inquiry over HTTP MCP;
4. runs an inquiry through the web API, verifies its provenance, and reads it back after a restart.

A live NASA POWER and OpenAlex inquiry has been run once in Compose; see [docs/live-checks.md](docs/live-checks.md). CI still runs the stack offline. The statistics server is started inside the inquiry process. In the offline override it reads the recorded World Bank responses, so a population question does not call the API.

Optional settings go in `deploy/compose/.env` (copy `.env.example`).

## Development

```bash
make sync
```

```bash
make test
```

```bash
make lint
```

```bash
make demo
```

Two tests need a live PostgreSQL and are skipped otherwise; with Docker installed, `bash deploy/compose/smoke-test.sh` checks the Compose stack. [CONTRIBUTING.md](CONTRIBUTING.md) shows how to run both.

The repository is a uv workspace: `packages/*` and `servers/*` are its members, and `uv.lock` pins every dependency.

| Path | What it is |
|---|---|
| `packages/helios-core` | IDs, RFC 8785 canonical JSON, hashes, the MCP 2026-07-28 protocol layer and server |
| `packages/helios-prov` | Provenance ledger, payload store, audit CLI |
| `packages/helios-models` | Model router (Claude, OpenAI-compatible) and budget ledger |
| `packages/helios-gateway` | MCP gateway |
| `packages/helios-world` | World model, `helios://` resources, audit CLI |
| `packages/helios-verifier` | Citation verifier |
| `packages/helios-debate` | Debate engine |
| `packages/helios-l10n` | Localization engine |
| `packages/helios-orchestrator` | Place lookup, research planner, inquiry path, CLI |
| `packages/helios-api` | HTTP API for inquiries (FastAPI); serves the web UI |
| `servers/geo`, `servers/climate`, `servers/scholarly`, `servers/stats` | First-party MCP servers |
| `locales/` | Locale profiles and assets |
| `web/` | Web UI: plain HTML, CSS and JavaScript |
| `deploy/compose` | Dockerfile, Compose stack, offline override and smoke test |

## Roadmap

The long-term direction comes from [DESIGN.md](DESIGN.md). [STATUS.md](STATUS.md) tracks in detail what is implemented and its known limitations. Items under *Current status* are in the latest release. Later items are not released; where a first slice already exists, the item says so. None of it has a date, and the later stages depend on contributors and partners.

### Current status (v0.6.0)

Released and covered by the test suite:
- a hash-chained provenance ledger, a payload store, and audit CLIs;
- an MCP gateway with signed grants, descriptor pinning, schema validation and budgets;
- four first-party MCP servers:
  - geo;
  - climate (NASA POWER);
  - scholarly (OpenAlex);
  - stats (World Bank `SP.POP.TOTL` for the country's population, and `AG.YLD.CREL.KG` for the country's cereal yield in kilograms per hectare; neither is a figure for the administrative area, and cereal yield is not the yield of one crop);
- a versioned world model served as `helios://` resources;
- a keyword research planner and the inquiry path;
- a citation verifier, a template-based debate with refinement, and rule-based verdicts;
- Thai briefs (`th-TH`) with sentence-level invariant checks;
- a small web UI and HTTP API (`make web`), with plain error messages, saved results that survive a restart, copy buttons for the run id and the audit commands, a Thai locale option that ticks itself when the question is written in Thai, and Thai labels for the page;
- recorded NASA POWER climatology for every place in the sample gazetteer, so offline demos are not limited to Khon Kaen and Vientiane;
- recorded World Bank total population (10 December 2026) and cereal yield (11 December 2026) for the seven countries in the sample gazetteer;
- CI on Python 3.12 and 3.13, plus the PostgreSQL tests and an offline end-to-end check of the Docker Compose stack;
- one live Compose inquiry against NASA POWER and OpenAlex, recorded in [docs/live-checks.md](docs/live-checks.md) (CI itself still runs the stack offline);
- a contributing guide, a guide to writing MCP servers, issue templates and a changelog.

Not yet verified:
- **Models:** the model-backed options have been tested only with scripted stand-ins. A live check on 8 December 2026 did not run, because no model API key was available. See [docs/live-checks.md](docs/live-checks.md).
- **Thai wording:** it has not been reviewed by native speakers. That includes the page labels, the population sentence, and the cereal-yield sentence.

### Near term (next releases)

Small, concrete work, mostly from the known limitations and from hands-on testing of the web UI:
- **Live model check:** run the model-backed options once against a live model, and record the result next to the Compose check in [docs/live-checks.md](docs/live-checks.md).

### Mid term

Larger parts of the design that are not built yet. Their scope may change as they are built:
- **More MCP servers**, from the list in DESIGN.md §5.2. v0.5.0 added World Bank population and v0.6.0 added cereal yield. Still to build:
  - further statistics (more World Bank indicators, FAOSTAT, UN SDG, SDMX);
  - knowledge graphs (Wikidata, AGROVOC);
  - open-data portals (CKAN);
  - document ingestion;
  - a sandboxed `compute` server.

  Also a larger gazetteer than today's twelve sample places.
- **Stronger debate:** the Evidence-Grounded Argumentation Protocol (EGAP) from DESIGN.md, with DF-QuAD argument scoring, several specialised critics and a judge. It replaces the current rule-based verdicts only if it measurably does better.
- **Planning:**
  - a planner that composes tools from their capability descriptors, beyond today's keyword planner;
  - durable runs that survive restarts.
- **Localization:**
  - a native-speaker review of the Thai wording;
  - more locales (the design names `vi-VN`, `id-ID` and `es` first);
  - a review workflow for translations.
- **Web UI:** a fuller research workspace, built to WCAG 2.2 AA, with:
  - plan review;
  - a run monitor;
  - an evidence map;
  - a debate viewer.
- **Evaluation:** a benchmark of seed tasks with simple baselines, so changes to planning and debate are measured, not assumed.
- **World model:** reviewed merges into `main`, and contradiction detection.

### Long-term vision

These directions from DESIGN.md depend on the stages above and on outside partners. They are goals, not commitments:
- **Multi-tenancy and policy:**
  - Cedar policies;
  - single sign-on;
  - per-tenant isolation;
  - a Helm chart for cluster deployments.
- **Federation:** Helios instances share public world models through signed commits, under trust policies.
- **Capability expansion:** Helios detects recurring gaps and drafts new MCP servers for human review. Drafts are never published automatically.
- **Domain packs and channels:**
  - public health, water and education data, developed with partners;
  - SMS and IVR delivery formats;
  - more locales.
- **Interoperability:** agent-to-agent (A2A) support for external specialist agents.

Some things are deliberately out of scope, for example tools that act on external systems without human approval, and automatic merges into public worlds. See DESIGN.md §8.4.

## Documentation

- **[DESIGN.md](DESIGN.md):** the full architecture.
- **[STATUS.md](STATUS.md):** what is implemented, known limitations, and the roadmap.
- **[CHANGELOG.md](CHANGELOG.md):** what changed in each release.
- **[CONTRIBUTING.md](CONTRIBUTING.md):** how to set up, test and send changes.
- **Guides:**
  - [foundation](docs/foundation.md);
  - [inquiries](docs/inquiries.md);
  - [citation checks and literature](docs/citations-and-literature.md);
  - [debate](docs/debate.md);
  - [refinement and verdicts](docs/refinement.md);
  - [localization](docs/localization.md);
  - [writing and registering an MCP server](docs/mcp-servers.md);
  - [live checks](docs/live-checks.md).
- **[docs/adr](docs/adr):** architecture decision records.

## License

Helios Collective is licensed under the [Apache License 2.0](LICENSE).

Recorded data used by the tests and offline demos comes from NASA POWER, OpenAlex and the World Bank and keeps their terms. See [servers/climate/tests/fixtures/README.md](servers/climate/tests/fixtures/README.md), [servers/scholarly/tests/fixtures/README.md](servers/scholarly/tests/fixtures/README.md) and [servers/stats/tests/fixtures/README.md](servers/stats/tests/fixtures/README.md).
