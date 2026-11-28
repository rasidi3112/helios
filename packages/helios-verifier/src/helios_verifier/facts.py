from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

MONTHS = {"January": "JAN", "February": "FEB", "March": "MAR", "April": "APR", "May": "MAY", "June": "JUN",
          "July": "JUL", "August": "AUG", "September": "SEP", "October": "OCT", "November": "NOV", "December": "DEC"}
MONTH_NAME = re.compile(r"\b(" + "|".join(MONTHS) + r")\b")
MONTH_CODE = re.compile(r"\b(" + "|".join(MONTHS.values()) + r")\b")
DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"“”<>()\[\]]*[^\s\"“”<>()\[\].,;:]")
ADMIN_ID = re.compile(r"\biso3166-2:[A-Z]{2}-[A-Z0-9]{1,3}\b")
QUOTED = re.compile(r"[“\"]([^”\"]{4,300})[”\"]")
NUMBER = re.compile(r"(?<![\w.,])(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?)(\s?%)?")
APPROX = re.compile(r"(about|around|approximately|roughly|nearly|~|≈)\s*$", re.IGNORECASE)
NOT_DATA = [re.compile(p) for p in (r"\bMERRA-2\b", r"\bWGS ?84\b", r"\bEPSG:\d+\b", r"\b2 m\b", r"\bISO 3166(?:-\d)?\b",
                                    r"\b(?:clm|ev|run|inq)_[0-9A-HJKMNP-TV-Z]{26}\b")]


@dataclass(frozen=True)
class Fact:
    kind: str
    text: str
    key: str = ""
    value: float | None = None
    decimals: int = 0
    percent: bool = False
    approx: bool = False


def _norm(text: str) -> str:
    return " ".join(text.casefold().replace("“", '"').replace("”", '"').split())


def extract_facts(statement: str) -> list[Fact]:
    facts: list[Fact] = []
    text = statement
    for pattern, kind in ((DOI, "doi"), (QUOTED, "quote"), (ADMIN_ID, "id")):
        for m in pattern.finditer(text):
            raw = m.group(1) if kind == "quote" else m.group(0)
            facts.append(Fact(kind, raw, key=_norm(raw) if kind != "id" else raw))
        text = pattern.sub(" ", text)
    for pattern in NOT_DATA:
        text = pattern.sub(" ", text)
    for m in MONTH_NAME.finditer(text):
        facts.append(Fact("month", m.group(1), key=MONTHS[m.group(1)]))
    for m in NUMBER.finditer(text):
        raw = m.group(1)
        facts.append(Fact(
            "number", raw + ("%" if m.group(2) else ""), key=raw.replace(",", ""),
            value=float(raw.replace(",", "")), decimals=len(raw.split(".")[1]) if "." in raw else 0,
            percent=bool(m.group(2)), approx=bool(APPROX.search(text[max(0, m.start() - 16):m.start()])),
        ))
    seen, unique = set(), []
    for f in facts:
        if (f.kind, f.key) not in seen:
            seen.add((f.kind, f.key))
            unique.append(f)
    return unique


@dataclass
class SourceIndex:
    numbers: list[float] = field(default_factory=list)
    months: set[str] = field(default_factory=set)
    text: str = ""

    @classmethod
    def of(cls, payload: Any) -> SourceIndex:
        if isinstance(payload, dict) and "structuredContent" in payload:
            payload = payload["structuredContent"]
        index, strings = cls(), []

        def walk(node: Any) -> None:
            if isinstance(node, bool) or node is None:
                return
            if isinstance(node, (int, float)):
                index.numbers.append(float(node))
            elif isinstance(node, str):
                strings.append(node)
                index.numbers.extend(float(m.group(1).replace(",", "")) for m in NUMBER.finditer(node))
                index.months.update(MONTHS[m] for m in MONTH_NAME.findall(node))
                index.months.update(MONTH_CODE.findall(node))
            elif isinstance(node, dict):
                for key, value in node.items():
                    if key in MONTHS.values():
                        index.months.add(key)
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(payload)
        index.text = _norm(" ".join(strings) + " " + json.dumps(payload, ensure_ascii=False))
        return index

    def has(self, fact: Fact) -> bool:
        if fact.kind == "month":
            return fact.key in self.months
        if fact.kind in ("quote", "doi", "id"):
            return _norm(fact.key) in self.text
        assert fact.value is not None
        tolerance = 0.5 * 10 ** (-fact.decimals) + 1e-9
        if fact.approx and fact.decimals == 0:
            digits = str(int(abs(fact.value)))
            tolerance = max(tolerance, 0.5 * 10 ** (len(digits) - len(digits.rstrip("0"))))
        candidates = self.numbers + ([n * 100 for n in self.numbers] if fact.percent else [])
        return any(abs(fact.value - n) <= tolerance for n in candidates)
