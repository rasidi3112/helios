from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx

from helios_core.mcp_server import ToolError

API = "https://api.worldbank.org/v2/country/{iso3}/indicator/{indicator}"
USER_AGENT = "helios-collective/0.5 (MCP stats server)"
INDICATOR = "SP.POP.TOTL"
CEREAL_YIELD = "AG.YLD.CREL.KG"
ATTRIBUTION = ("Figures from the World Bank World Development Indicators. "
               "Each figure is for the country, not for a province or other administrative area. "
               "Licensed under CC BY 4.0.")


def fixture_name(indicator: str, iso3: str) -> str:
    return f"{indicator}_{iso3.upper()}.json"


class WorldBankClient:
    """World Bank Indicators API, most-recent non-empty value (`mrnev=1`).

    Fixture mode never touches the network. Live mode writes each response to the cache and reuses it.
    """

    def __init__(self, *, fixtures_dir: str | Path | None = None, cache_dir: str | Path | None = None,
                 client: httpx.Client | None = None, timeout_s: float = 60.0) -> None:
        self.fixtures_dir = Path(fixtures_dir) if fixtures_dir else None
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self._client = client or httpx.Client(timeout=timeout_s, headers={"User-Agent": USER_AGENT})

    @classmethod
    def from_env(cls) -> WorldBankClient:
        return cls(fixtures_dir=os.environ.get("HELIOS_STATS_FIXTURES") or None,
                   cache_dir=os.environ.get("HELIOS_STATS_CACHE", ".helios/cache/worldbank"))

    def indicator(self, iso3: str, indicator: str) -> tuple[Any, str]:
        iso3 = iso3.upper()
        name = fixture_name(indicator, iso3)
        if self.fixtures_dir is not None:
            path = self.fixtures_dir / name
            if not path.exists():
                raise ToolError(f"offline mode: no recorded World Bank response for {indicator} in {iso3}")
            return json.loads(path.read_text(encoding="utf-8")), "fixture"
        if self.cache_dir is not None and (cached := self.cache_dir / name).exists():
            return json.loads(cached.read_text(encoding="utf-8")), "cache"
        try:
            resp = self._client.get(API.format(iso3=iso3, indicator=indicator),
                                     params={"format": "json", "mrnev": 1}, headers={"User-Agent": USER_AGENT})
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ToolError(f"World Bank request failed: {exc}") from exc
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_dir / f".{name}.tmp"
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, self.cache_dir / name)
        return data, "live"
