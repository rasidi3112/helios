# Project status

The test suite has **232 tests**. Two of them need a live PostgreSQL (`HELIOS_TEST_DATABASE_URL`) and are skipped otherwise; CI runs them against PostgreSQL 17.

## Implemented

| Area | What works | Guide |
|---|---|---|
| Foundation | Hash-chained provenance ledger (SQLite, PostgreSQL), payload store, model router with a budget ledger, MCP gateway (stdio, HTTP, in-process) with signed grants, geo server, place lookup | [foundation](docs/foundation.md), [ADR-003](docs/adr/ADR-003-mcp-protocol-layer.md) |
| Inquiries | Event-sourced world model (branches, commits, `helios://` resources), keyword research planner, NASA POWER climate server, World Bank country statistics (population `SP.POP.TOTL`, cereal yield `AG.YLD.CREL.KG`), briefs and claims tables | [inquiries](docs/inquiries.md), [ADR-004](docs/adr/ADR-004-world-model-planner-inquiry.md) |
| Citations and literature | Citation verifier (rules, optional model second opinion), OpenAlex scholarly server with reported per-call cost, literature questions | [citations and literature](docs/citations-and-literature.md), [ADR-005](docs/adr/ADR-005-verifier-and-scholarly.md) |
| Debate | Template proponent and critic, citation-checked arguments, rule-based verdicts | [debate](docs/debate.md), [ADR-006](docs/adr/ADR-006-debate.md) |
| Refinement | Contested claims refined into new versions, one provenance event per debate, weighed verdicts, one debate configuration | [refinement](docs/refinement.md), [ADR-007](docs/adr/ADR-007-refinement-provenance-verdicts.md) |
| Localization | Thai briefs (`--locale th-TH`) from the same claims, with rai and Buddhist Era equivalents and an invariant check | [localization](docs/localization.md), [ADR-008](docs/adr/ADR-008-localization.md) |
| Web UI and API | `make web`: inquiries from a browser or over HTTP, one at a time, with plain error messages and results saved as JSON so they survive a restart | [README](README.md#web-ui) |
| Packaging and CI | Lint and tests on Python 3.12 and 3.13, the PostgreSQL tests, and an offline end-to-end check of the Docker Compose stack (`deploy/compose/smoke-test.sh`) | [README](README.md#docker-compose), [CONTRIBUTING](CONTRIBUTING.md) |

## Known limitations

- **Docker Compose is checked offline in CI.** CI builds the image and runs the stack, the web service included, from the recorded responses. A live NASA POWER and OpenAlex inquiry has been run once in Compose, on 8 December 2026; see [live checks](docs/live-checks.md). That run is not part of CI.
- **Model paths are tested with stand-ins only.** Every model-backed option is covered by tests with scripted models, not live calls: the model-written brief, the citation second opinion, the model debater and model translation. A live-model check on 8 December 2026 did not run, because no model API key was available.
- **The Thai wording needs review** by native-speaking practitioners before real use. Corrections to briefs go in `locales/th-TH/`. The page labels added in v0.4.0, the population sentence added in v0.5.0, and the cereal-yield sentence added in v0.6.0, are in `locales/th-TH/` and `web/app.js`.
- **Statistics are country figures.** The statistics server serves two World Bank indicators: `SP.POP.TOTL` (population, recorded 2026-12-10) and `AG.YLD.CREL.KG` (cereal yield in kilograms per hectare, recorded 2026-12-11). Both cover the seven countries in the sample gazetteer. Neither is the population or the yield of the province, and cereal yield is not the yield of one crop such as rice. Harvest and production quantities, FAOSTAT, UN SDG and other indicators are not served yet.
- **Live data is metered.** OpenAlex searches without a key share a small daily allowance and can be rate-limited (HTTP 429); the run then records a gap. The tests use recorded responses only.
- **The fixture data is small.** The gazetteer is a hand-entered sample of twelve places with approximate boundaries. Recorded climate data covers all twelve. Recorded population data covers the seven countries those places belong to, as country totals. The boundaries are still approximate, and the scholarly fixtures still cover only the Khon Kaen and Vientiane literature examples.
- **The checks are mechanical.** The citation verifier and the localization checker test presence: numbers, quotes, months, ids, hedge words. A number that also appears elsewhere in a source still passes, and a subtly reworded condition is not caught.
- **Templates are coupled.** The debate rules and Thai sentence templates are written against the inquiry's claim templates. If an English template changes, the matching rule stops applying or the Thai sentence stays in English; the tests catch this.

## Roadmap

From [DESIGN.md](DESIGN.md), not yet built:
- **The full debate system:** argumentation with DF-QuAD scoring, a judge, and specialised critic agents.
- **Planning and orchestration:** an HTN/LLM planner, team composition, and durable workflows (DBOS).
- **The world model at scale:** reviewed merges into `main`, contention detection, and projector tables.
- **Policy and tenancy:** Cedar policies and multi-tenancy.
- **More localization:** more locales, PDF, SMS and IVR channels, and reviewer workflows.
- **Interfaces:** a fuller web UI. A small one exists (`make web`, see the README): it runs one inquiry at a time and has no authentication.
