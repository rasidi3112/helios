# Changelog

Notable changes to Helios Collective. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/). Before 1.0, a minor version may change behaviour.

## [Unreleased]

## [0.6.0] - 2026-12-11

### Added

- **Cereal yield:** the statistics server also serves World Bank indicator `AG.YLD.CREL.KG`. A question about yield cites the country's cereal yield in kilograms per hectare. The claim says the figure is for the whole country and not for one crop in the administrative area. Harvest and production quantities stay a recorded gap. Recorded responses for the seven gazetteer countries were saved on 2026-12-11.
- **Web UI:** an example question for rice yields in Khon Kaen.
- **Thai:** a sentence template for that cereal-yield claim. It has not been reviewed by a native speaker.

## [0.5.0] - 2026-12-10

### Added

- **Statistics server** (`servers/stats`): World Bank indicator `SP.POP.TOTL`, the total population of a country. A question about population plans a step that cites it. The claim says the figure is the country total, not the population of the administrative area. Tests and offline demos use responses recorded on 2026-12-10 for the seven countries in the sample gazetteer. `--no-stats` leaves the question as a recorded gap.
- **Web UI:** an example question for the population of Khon Kaen. The offline badge now also requires recorded statistics responses.
- **Thai:** a sentence template for that population claim, and a source line for the World Bank. Neither has been reviewed by a native speaker.

### Changed

- The README no longer says the live NASA POWER and OpenAlex path has not been run in Docker. That run is recorded in [docs/live-checks.md](docs/live-checks.md).

## [0.4.0] - 2026-12-08

### Added

- **Web UI:**
  - a copy button on the run id and on each audit command for that run;
  - the Thai locale option ticks itself when the question is written in Thai;
  - Thai labels for the page, with an EN / ไทย switch. Writing Thai, ticking Thai locale, or opening a Thai run switches the page to Thai;
  - an example question in Thai.
- **HTTP API:** a finished result includes `audit`, the `helios_prov verify` and `helios_world` commands for that run, with the ledger and payload paths the run used.
- **Offline climate data:** recorded NASA POWER climatology for every place in the sample gazetteer. Previously only Khon Kaen and Vientiane had a recorded response. The ten new files were recorded on 2026-12-08 from the same POWER Climatology API (v2.10.2).
- **Live check:** [docs/live-checks.md](docs/live-checks.md) records one Compose inquiry that called live NASA POWER and OpenAlex on 8 December 2026. The model-backed options were not run; no model API key was available.

### Changed

- In offline mode, when recorded climate data covers every known place, the page says so instead of listing them as the only covered places.

## [0.3.0] - 2026-12-07

### Added

- **Web UI:**
  - plain error messages for unknown places, rejected questions and an unreachable server;
  - the result scrolls into view, and the previous result clears when a new run starts;
  - the health badge rechecks every 15 seconds;
  - readable names for uncovered topics, with the details on hover;
  - DOIs and web addresses in briefs and claims are links;
  - Ctrl+Enter or Cmd+Enter submits;
  - in offline mode, the hint names the places with recorded climate data;
  - a pasted run link opens without a reload.
- **HTTP API:**
  - rejected requests get one readable sentence per field instead of raw validation output;
  - `GET /health` lists the places the gazetteer knows (`places`) and, in offline mode, those with recorded climate data (`offline_climate_places`);
  - finished runs are saved as JSON, in `api-runs/` next to the payload directory or in `--runs-dir` / `HELIOS_API_RUNS_DIR`, so `GET /inquiry/{run_id}` still answers after a restart.
- **Docker Compose:**
  - `deploy/compose/docker-compose.offline.yml` runs the stack from the recorded responses, with no outbound internet;
  - `deploy/compose/smoke-test.sh` checks the stack end to end.
- **CI:**
  - a job that runs the PostgreSQL tests against PostgreSQL 17, where a skipped test fails the job;
  - a job that runs the Compose smoke test: the test suite in the image against PostgreSQL, a place lookup and an inquiry over HTTP MCP, an inquiry through the web API with a provenance check, and a restart of the web API.
- **Docs:**
  - a contributing guide (`CONTRIBUTING.md`);
  - a guide to writing and registering an MCP server (`docs/mcp-servers.md`);
  - issue templates and a pull request template;
  - this changelog.

### Changed

- Every workspace package now carries the release version. They all said 0.1.0 through v0.2.1; a test now keeps them in step.
- `SECURITY.md` says which versions are supported.

### Fixed

- The lookup and inquiry CLI tests built their own `PYTHONPATH` and left out `helios-l10n` (and, for the lookup test, `helios-debate`). Installed packages hid this locally, but 8 tests failed in the Compose `tests` service.

## [0.2.1] - 2026-12-03

### Fixed

- **Honest result labels:** the web UI says *answered* only when every research question was answered, *partly answered* when some were, and *not answered* when none were. Before, it showed a green "completed" whenever the run finished and its records verified.
- **Per-question summary:** the API result gains `complete` and `questions` (each research question's id, kind, status and notes), and the page shows how many were answered.
- **Language tabs:** a lone "English" tab no longer appears when there is no translation.
- **Run links:** opening `/#run_…` fills the question box and the options from that run.

## [0.2.0] - 2026-12-03

### Added

- **Web UI and HTTP API** (`packages/helios-api`, `web/`), with `make web` to serve both offline:
  - `POST /inquiry` starts a run;
  - `GET /inquiry/{run_id}` returns its status and result;
  - `GET /health` checks the service.

  Each inquiry runs `python -m helios_orchestrator inquiry --json`, the same path as the CLI, one at a time. The page supports debate and Thai briefs, in light and dark mode.
- A `--run-id` option for the inquiry CLI.
- A `web` service in the Compose stack. It was not run in Docker in this release.
- CI on GitHub Actions: lint and tests on Python 3.12 and 3.13, with actions pinned to commit SHAs and Dependabot updates.
- An architecture diagram, a demo recording and badges in the README; `glama.json`; `SECURITY.md`.

## [0.1.0] - 2026-11-29

First public release.

### Added

- **Provenance:** a hash-chained provenance ledger (SQLite, PostgreSQL), a content-addressed payload store, and the `helios_prov` audit CLI.
- **MCP gateway:** server discovery, descriptor pinning, signed per-run grants, JSON Schema validation and budget accounting, over stdio, Streamable HTTP or in-process.
- **MCP servers:**
  - geo (fixture gazetteer);
  - climate (NASA POWER);
  - scholarly (OpenAlex).
- **World model:** a versioned, event-sourced world model served as `helios://` MCP resources, with the `helios_world` audit CLI.
- **Inquiries:** a keyword research planner and the inquiry path, with briefs and claims tables.
- **Citation verifier:** a rule-based checker with an optional model second opinion.
- **Debate:** a template proponent and critic, refinement of contested claims, and configurable verdicts.
- **Localization:** Thai briefs (`th-TH`) with sentence-level invariant checks.
- **Packaging:** a Dockerfile and Compose stack, untested in this release.

[Unreleased]: https://github.com/rasidi3112/helios/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/rasidi3112/helios/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/rasidi3112/helios/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/rasidi3112/helios/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/rasidi3112/helios/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/rasidi3112/helios/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/rasidi3112/helios/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/rasidi3112/helios/releases/tag/v0.1.0
