from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator

Audience = Literal["farmer", "extension_worker", "program_staff", "policy_maker", "researcher", "student", "general"]
REQUIRED_ASSETS = ("glossary", "lexicon", "labels")


def locales_dir() -> Path:
    return Path(os.environ.get("HELIOS_LOCALES_DIR") or Path(__file__).resolve().parents[4] / "locales")


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class UnitPolicy(_Frozen):
    land_area: str = "ha"
    land_area_secondary: str | None = None
    precipitation: str = "mm"
    temperature: str = "°C"
    rain_volume_per_land_unit_for: list[Audience] = []


class LocaleProfile(_Frozen):
    locale: str
    language: str
    native_name: str
    script: str | None = None
    calendar: Literal["gregorian", "buddhist"] = "gregorian"
    calendar_display: Literal["gregorian", "alongside"] = "gregorian"
    numbering: Literal["latn"] = "latn"
    units: UnitPolicy = UnitPolicy()
    audience: Audience = "general"
    expertise: Literal["novice", "practitioner", "expert"] = "practitioner"
    channel: Literal["web"] = "web"
    review_policy: Literal["none", "spot_check", "required"] = "spot_check"
    assets: dict[str, str] = {}

    @field_validator("locale")
    @classmethod
    def _bcp47(cls, value: str) -> str:
        parts = value.split("-")
        if not (2 <= len(parts[0]) <= 3 and parts[0].isalpha() and parts[0].islower()):
            raise ValueError(f"not a BCP 47 language tag: {value!r}")
        return value

    @property
    def language_code(self) -> str:
        return self.locale.split("-")[0]


@dataclass(frozen=True)
class Locale:
    profile: LocaleProfile
    root: Path
    glossary: dict[str, Any] = field(default_factory=dict)
    lexicon: dict[str, Any] = field(default_factory=dict)
    labels: dict[str, Any] = field(default_factory=dict)
    sentences: dict[str, Any] = field(default_factory=dict)

    @property
    def code(self) -> str:
        return self.profile.locale

    @property
    def is_source(self) -> bool:
        return self.profile.language_code == "en"

    def with_audience(self, audience: str | None) -> Locale:
        if not audience or audience == self.profile.audience:
            return self
        return replace(self, profile=self.profile.model_copy(update={"audience": audience}))

    def place(self, english: str) -> str:
        return self.glossary.get("places", {}).get(english, english)

    def country(self, code: str) -> str:
        return self.glossary.get("countries", {}).get(code, code)

    def month(self, english: str) -> str:
        return self.lexicon.get("months", {}).get(english, english)

    def term(self, table: str, key: str, default: str | None = None) -> str:
        return self.lexicon.get(table, {}).get(key, default if default is not None else key)

    def label(self, table: str, key: str, **values: Any) -> str:
        text = self.labels.get(table, {}).get(key)
        if text is None:
            raise KeyError(f"{self.code}: no label {table}.{key}")
        return text.format(**values) if values else text

    @property
    def shows_rain_per_land_unit(self) -> bool:
        return self.profile.audience in self.profile.units.rain_volume_per_land_unit_for


def available_locales(root: Path | None = None) -> list[str]:
    root = root or locales_dir()
    return sorted(p.name for p in root.iterdir() if (p / "profile.toml").is_file()) if root.is_dir() else []


def load_locale(code: str, *, root: Path | None = None, audience: str | None = None) -> Locale:
    root = root or locales_dir()
    folder = root / code
    if not (folder / "profile.toml").is_file():
        raise ValueError(f"unknown locale {code!r}; available: {', '.join(available_locales(root)) or 'none'}")
    profile = LocaleProfile.model_validate(tomllib.loads((folder / "profile.toml").read_text(encoding="utf-8")))
    if profile.locale != code:
        raise ValueError(f"{folder / 'profile.toml'} describes {profile.locale!r}, not {code!r}")
    loaded: dict[str, dict[str, Any]] = {}
    for name, file in profile.assets.items():
        path = folder / file
        if not path.is_file():
            raise ValueError(f"{code}: asset {name!r} names a missing file {file}")
        loaded[name] = tomllib.loads(path.read_text(encoding="utf-8"))
    if profile.language_code != "en" and (missing := [a for a in REQUIRED_ASSETS if a not in loaded]):
        raise ValueError(f"{code}: a non-source locale needs the assets {', '.join(missing)}")
    locale = Locale(profile=profile, root=folder, glossary=loaded.get("glossary", {}), lexicon=loaded.get("lexicon", {}),
                    labels=loaded.get("labels", {}), sentences=loaded.get("sentences", {}))
    if not locale.is_source and len(locale.lexicon.get("months", {})) != 12:
        raise ValueError(f"{code}: the lexicon must name all twelve months")
    return locale.with_audience(audience)
