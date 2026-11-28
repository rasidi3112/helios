from __future__ import annotations

import json
import tomllib
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any

from helios_core import hash_json


@dataclass(frozen=True)
class DebateConfig:
    season_band: float = 0.2
    rain_gap: float = 0.15
    temperature_gap_c: float = 1.0
    max_supports: int = 2
    max_attacks: int = 2
    max_model_arguments: int = 2
    strong_rules: tuple[str, ...] = (
        "citations_do_not_check_out", "season_edges_near_threshold", "small_gap", "place_not_named")
    caveat_rules: tuple[str, ...] = (
        "model_estimates_not_measurements", "one_point_not_area", "record_not_findings", "matches_not_studies",
        "approximate_boundary")
    disputing_types: tuple[str, ...] = ("citation_mismatch", "contrary_evidence", "numeric_error")
    weak_attacks_contest: bool = False
    redundancy_overlap: float = 0.6
    refine: bool = True

    def __post_init__(self) -> None:
        for name in ("season_band", "rain_gap", "redundancy_overlap"):
            if not 0 < getattr(self, name) < 1:
                raise ValueError(f"{name} must be between 0 and 1")
        if self.temperature_gap_c <= 0 or min(self.max_supports, self.max_attacks, self.max_model_arguments) < 0:
            raise ValueError("temperature_gap_c must be positive and round sizes non-negative")

    @classmethod
    def load(cls, path: str | Path) -> DebateConfig:
        path = Path(path)
        data = tomllib.loads(path.read_text(encoding="utf-8")) if path.suffix == ".toml" else json.loads(path.read_text(encoding="utf-8"))
        return cls.from_dict(data.get("debate", data))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DebateConfig:
        known = {f.name for f in fields(cls)}
        if unknown := set(data) - known:
            raise ValueError(f"unknown debate settings: {', '.join(sorted(unknown))}")
        return replace(cls(), **{k: tuple(v) if isinstance(v, list) else v for k, v in data.items()})

    def to_dict(self) -> dict[str, Any]:
        return {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(self).items()}

    def hash(self) -> str:
        return hash_json(self.to_dict())


DEFAULT_CONFIG = DebateConfig()
