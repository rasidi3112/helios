# Common commands. Demos run offline from recorded NASA POWER, OpenAlex and World Bank responses; runs go to .helios/.
FIXTURES = --climate-fixtures servers/climate/tests/fixtures --scholarly-fixtures servers/scholarly/tests/fixtures --stats-fixtures servers/stats/tests/fixtures

.PHONY: sync test lint demo demo-lookup demo-debate demo-thai web

sync:
	uv sync

test:
	uv run pytest

lint:
	uv run --with ruff==0.15.1 ruff check packages servers

demo: demo-lookup demo-debate demo-thai

demo-lookup:
	uv run python -m helios_orchestrator "Khon Kaen"

demo-debate:
	uv run python -m helios_orchestrator inquiry "Compare the rainy seasons in Khon Kaen and Vientiane." --debate $(FIXTURES)

demo-thai:
	uv run python -m helios_orchestrator inquiry "When is the rainy season in Khon Kaen?" --debate --locale th-TH --audience farmer $(FIXTURES)

# Web UI and API at http://127.0.0.1:8000, offline like the demos.
web:
	uv run python -m helios_api $(FIXTURES)
