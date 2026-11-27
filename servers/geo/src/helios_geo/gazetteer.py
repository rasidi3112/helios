from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from importlib import resources
from typing import Any


def _fold(text: str) -> str:
    return " ".join(text.casefold().replace("-", " ").split())


def _strip_marks(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


@dataclass(frozen=True)
class Match:
    area: dict[str, Any]
    kind: str
    score: float


class Gazetteer:
    def __init__(self, data: dict[str, Any]) -> None:
        self.source: str = data["source"]
        self.note: str = data["note"]
        self.license: str = data["license"]
        self.areas: list[dict[str, Any]] = data["areas"]
        self._by_id = {a["id"]: a for a in self.areas}
        self._countries = {code: {_fold(code), *(_fold(x) for x in names)} for code, names in data["countries"].items()}

    @classmethod
    def load(cls) -> Gazetteer:
        text = resources.files("helios_geo").joinpath("data/gazetteer.json").read_text(encoding="utf-8")
        return cls(json.loads(text))

    def get(self, area_id: str) -> dict[str, Any] | None:
        return self._by_id.get(area_id)

    def country_code(self, hint: str) -> str | None:
        folded = _fold(hint)
        return next((code for code, names in self._countries.items() if folded in names), None)

    def search(self, query: str, country: str | None = None, limit: int = 5) -> list[Match]:
        name = query
        if country is None and "," in query:
            head, _, tail = query.rpartition(",")
            if self.country_code(tail):
                name, country = head, tail
        wanted_country = self.country_code(country) if country else None
        if country and wanted_country is None:
            return []
        q, q_plain = _fold(name), _fold(_strip_marks(name))
        matches = []
        for area in self.areas:
            if wanted_country and area["country"] != wanted_country:
                continue
            names = [area["name"]]
            others = [*(area.get("aliases") or []), *([area["local_name"]] if area.get("local_name") else [])]
            if q in {_fold(n) for n in names}:
                matches.append(Match(area, "exact", 1.0))
            elif q in {_fold(n) for n in others}:
                matches.append(Match(area, "alias", 0.95))
            elif q_plain in {_fold(_strip_marks(n)) for n in names + others}:
                matches.append(Match(area, "accent_insensitive", 0.9))
            elif len(q) >= 3 and any(_fold(n).startswith(q) for n in names + others):
                matches.append(Match(area, "prefix", 0.6))
        matches.sort(key=lambda m: (-m.score, m.area["name"]))
        return matches[:limit]

    def find_in_text(self, text: str, limit: int = 3) -> list[tuple[dict[str, Any], str, str]]:
        folded, plain = _fold(text), _fold(_strip_marks(text))
        hits: list[tuple[int, dict[str, Any], str, str]] = []
        for area in self.areas:
            variants = [(area["name"], "exact"), *((a, "alias") for a in area.get("aliases") or [])]
            if area.get("local_name"):
                variants.append((area["local_name"], "alias"))
            best: tuple[int, dict[str, Any], str, str] | None = None
            for variant, kind in variants:
                if sum(c.isalpha() for c in variant) < 4:
                    continue
                if _is_latin(variant):
                    m = re.search(r"(?<!\w)" + re.escape(_fold(_strip_marks(variant))) + r"(?!\w)", plain)
                else:
                    m = re.search(re.escape(_fold(variant)), folded)
                if m and (best is None or m.start() < best[0]):
                    best = (m.start(), area, variant, kind)
            if best:
                hits.append(best)
        hits.sort(key=lambda h: h[0])
        return [(area, variant, kind) for _, area, variant, kind in hits[:limit]]


def _is_latin(text: str) -> bool:
    return all(ord(c) < 0x250 or unicodedata.combining(c) for c in unicodedata.normalize("NFKD", text))
