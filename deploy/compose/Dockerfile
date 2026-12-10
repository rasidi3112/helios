# One image for every Python service: the geo, climate, scholarly and stats MCP servers, the demo runs, the web UI and API,
# and the tests.
# Build context is the repository root (see docker-compose.yml).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY deploy/compose/requirements.txt /app/deploy/compose/requirements.txt
RUN pip install -r /app/deploy/compose/requirements.txt

COPY pyproject.toml /app/pyproject.toml
COPY packages /app/packages
COPY servers /app/servers
COPY locales /app/locales
COPY web /app/web
ENV PYTHONPATH=/app/packages/helios-core/src:/app/packages/helios-prov/src:/app/packages/helios-models/src:/app/packages/helios-gateway/src:/app/packages/helios-world/src:/app/packages/helios-verifier/src:/app/packages/helios-debate/src:/app/packages/helios-l10n/src:/app/packages/helios-orchestrator/src:/app/servers/geo/src:/app/servers/climate/src:/app/servers/scholarly/src:/app/servers/stats/src:/app/packages/helios-api/src

RUN useradd --create-home --uid 10001 helios && mkdir -p /data && chown helios:helios /data
USER helios

CMD ["python", "-m", "helios_orchestrator", "--help"]
