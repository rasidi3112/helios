# Contributing to Helios Collective

Thank you for helping. Bug reports, documentation fixes, new MCP servers, locale reviews and code are all welcome.

## Ways to help

- **Report a bug or propose a feature:** open an issue with one of the templates.
- **Review the Thai wording:** corrections go in [locales/th-TH/](locales/README.md). Reviews by native-speaking practitioners are especially useful.
- **Add a data source:** follow [docs/mcp-servers.md](docs/mcp-servers.md), and open an issue first to agree on the scope.
- **Improve the docs:** the README, [STATUS.md](STATUS.md) and the guides in [docs/](docs/).

For security problems, do not open an issue; see [SECURITY.md](SECURITY.md).

## Set up

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or later.

```bash
make sync
```

```bash
make test
```

```bash
make lint
```

`make demo` runs three offline demos, and `make web` serves the web UI at http://127.0.0.1:8000. Neither needs API keys.

### PostgreSQL tests

Two tests need a live PostgreSQL and are skipped otherwise. To run them, install the `postgres` extras and point `HELIOS_TEST_DATABASE_URL` at an empty database:

```bash
uv sync --all-packages --all-extras
```

```bash
HELIOS_TEST_DATABASE_URL=postgresql://user:password@localhost:5432/helios_test uv run --no-sync pytest packages/helios-prov packages/helios-world -rs
```

### Docker Compose check

With Docker installed, this builds the image and checks the whole stack offline, the same way CI does:

```bash
bash deploy/compose/smoke-test.sh
```

## Ground rules

- **Tests run offline.** Use recorded responses (see `servers/*/tests/fixtures/`), never a live API, and never a real API key.
- **Everything is recorded.** Tool calls go through the MCP gateway, and model calls through the model router, so both land in the provenance ledger and count against the run budget.
- **MCP servers stay deterministic.** They call no model; see [docs/mcp-servers.md](docs/mcp-servers.md).
- **Claims stay honest.** If a change affects what works or what is untested, update [STATUS.md](STATUS.md) and the README in the same pull request.
- **No secrets in the repository.** Settings go in `.env` files, which git ignores.

## Pull requests

1. Keep each pull request to one topic, and explain why the change is needed.
2. Add or update tests for the behaviour you change.
3. Run `make lint` and `make test`; CI runs them on Python 3.12 and 3.13, plus the PostgreSQL tests and the Compose check.
4. Add a line under **Unreleased** in [CHANGELOG.md](CHANGELOG.md) for anything a user would notice.

Write commit subjects in the imperative mood, e.g. "Add a soil server", in about 70 characters or fewer.

## License

Helios Collective is licensed under the [Apache License 2.0](LICENSE). By contributing, you agree that your contributions are licensed under the same terms.
