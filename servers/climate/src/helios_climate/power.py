from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx

from helios_core.mcp_server import ToolError

POWER_CLIMATOLOGY = "https://power.larc.nasa.gov/api/temporal/climatology/point"
PARAMETERS = "PRECTOTCORR,T2M"
USER_AGENT = "helios-collective/0.1 (MCP climate server)"
ATTRIBUTION = ("These data were obtained from the NASA Langley Research Center (LaRC) POWER Project "
               "funded through the NASA Earth Science/Applied Science Program.")


def _key(lat: float, lon: float) -> str:
    return f"climatology_{lat:.4f}_{lon:.4f}.json"


class PowerClient:
    def __init__(self, *, fixtures_dir: str | Path | None = None, cache_dir: str | Path | None = None,
                 client: httpx.Client | None = None, timeout_s: float = 60.0) -> None:
        self.fixtures_dir = Path(fixtures_dir) if fixtures_dir else None
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self._client = client or httpx.Client(timeout=timeout_s, headers={"User-Agent": USER_AGENT})

    @classmethod
    def from_env(cls) -> PowerClient:
        return cls(fixtures_dir=os.environ.get("HELIOS_CLIMATE_FIXTURES") or None,
                   cache_dir=os.environ.get("HELIOS_CLIMATE_CACHE", ".helios/cache/power"))

    def climatology(self, lat: float, lon: float) -> tuple[dict[str, Any], str]:
        name = _key(lat, lon)
        if self.fixtures_dir is not None:
            path = self.fixtures_dir / name
            if not path.exists():
                raise ToolError(f"offline mode: no recorded NASA POWER response for ({lat:.4f}, {lon:.4f})")
            return json.loads(path.read_text(encoding="utf-8")), "fixture"
        if self.cache_dir is not None and (cached := self.cache_dir / name).exists():
            return json.loads(cached.read_text(encoding="utf-8")), "cache"
        params = {"parameters": PARAMETERS, "community": "AG", "latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}",
                  "format": "JSON"}
        try:
            resp = self._client.get(POWER_CLIMATOLOGY, params=params)
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ToolError(f"NASA POWER request failed: {exc}") from exc
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_dir / f".{name}.tmp"
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, self.cache_dir / name)
        return data, "live"
