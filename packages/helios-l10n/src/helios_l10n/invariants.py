from __future__ import annotations

import re
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any

from helios_l10n.templates import BUDDHIST_ERA_OFFSET, RAI_PER, WATER_M3_PER_MM_RAI, Addition

if TYPE_CHECKING:
    from helios_l10n.pipeline import Segment
    from helios_l10n.profile import Locale

PROTECTED = re.compile(
    r"“[^”]*”"
    r"|\b(?:clm|ev|run|inq|dbt|arg|vrf)_[0-9A-HJKMNP-TV-Z]{26}\b"
    r"|\biso3166-2:[A-Z]{2}-[A-Z0-9]{1,3}\b"
    r"|\b10\.\d{4,9}/[^\s\"“”<>]*[^\s\"“”<>.,;:)]"
    r"|\bW\d{4,}\b"
    r"|\bMERRA-2\b|\bWGS 84\b|https?://\S+"
)
NUMBER = re.compile(r"(?<![\w.,])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.,])-?\d+(?:\.\d+)?")
THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
MONTHS_EN = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\b")
HEDGES_EN = {
    "approximation": re.compile(r"\b(?:about|around|roughly|nearly|approximately) -?\d|\bapproximate(?:ly)?\b", re.IGNORECASE),
    "possibility": re.compile(r"\b(?:may|might|could)\b"),
    "negation": re.compile(r"\b(?:not|no|never|none|cannot)\b|n't\b", re.IGNORECASE),
}
UNITS_EN = {"mm": re.compile(r"\d mm\b"), "°C": re.compile(r"\d °C")}


def _protected(text: str) -> tuple[list[str], str]:
    found = PROTECTED.findall(text)
    return found, PROTECTED.sub(" ", text)


def _numbers(text: str) -> Counter[Decimal]:
    return Counter(Decimal(m.replace(",", "")) for m in NUMBER.findall(text.translate(THAI_DIGITS)))


def _round(value: Decimal) -> Decimal:
    return value.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def expected(addition: Addition) -> Decimal:
    source = Decimal(addition.source.replace(",", ""))
    if addition.kind == "buddhist_year":
        return source + BUDDHIST_ERA_OFFSET
    if addition.kind == "rain_per_rai":
        return _round(source * WATER_M3_PER_MM_RAI)
    if addition.kind == "area_rai":
        return _round(source * RAI_PER[addition.unit])
    raise ValueError(f"unknown equivalent {addition.kind!r}")


def check(source: str, target: str, locale: Locale, additions: list[Addition] | tuple[Addition, ...] = ()) -> dict[str, Any]:
    problems: list[str] = []
    src_protected, src_rest = _protected(source)
    tgt_protected, tgt_rest = _protected(target)

    if lost := Counter(src_protected) - Counter(tgt_protected):
        problems.append("changed or lost: " + ", ".join(sorted(lost)))
    if gained := Counter(tgt_protected) - Counter(src_protected):
        problems.append("not in the source: " + ", ".join(sorted(gained)))

    src_numbers, tgt_numbers = _numbers(src_rest), _numbers(tgt_rest)
    declared: Counter[Decimal] = Counter()
    for a in additions:
        if a.value != expected(a):
            problems.append(f"wrong equivalent: {a.text} for {a.source} ({a.kind}; expected {expected(a)})")
        declared[a.value] += 1
    if missing := src_numbers - tgt_numbers:
        problems.append("numbers lost: " + ", ".join(str(n) for n in sorted(missing.elements())))
    if extra := tgt_numbers - src_numbers - declared:
        problems.append("numbers added: " + ", ".join(str(n) for n in sorted(extra.elements())))

    to_code = {thai: en for en, thai in locale.lexicon.get("months", {}).items()}
    src_months = set(MONTHS_EN.findall(src_rest))
    tgt_months = {to_code[m] for m in to_code if m in tgt_rest}
    if src_months != tgt_months:
        problems.append(f"months differ: {sorted(src_months)} in the source, {sorted(tgt_months)} here")

    for unit, pattern in UNITS_EN.items():
        label = locale.profile.units.precipitation if unit == "mm" else locale.profile.units.temperature
        if pattern.search(src_rest) and label not in tgt_rest:
            problems.append(f"the unit {unit} is missing")

    markers = locale.lexicon.get("hedges", {})
    hedges = 0
    for kind, pattern in HEDGES_EN.items():
        cleaned = tgt_rest
        for word in markers.get(f"{kind}_not", []):
            cleaned = cleaned.replace(word, " ")
        in_source = bool(pattern.search(src_rest))
        in_target = any(m in cleaned for m in markers.get(kind, []))
        hedges += in_source
        if in_source != in_target:
            problems.append(f"{kind} {'lost' if in_source else 'added'}")

    names = ("MERRA-2", "WGS 84", "http")
    counts = {"numbers": sum(src_numbers.values()),
              "ids": sum(1 for p in src_protected if not p.startswith("“") and not p.startswith(names)),
              "quotes": sum(1 for p in src_protected if p.startswith("“")), "months": len(src_months), "hedges": hedges}
    return {"ok": not problems, "problems": problems, "counts": counts}


def check_segment(segment: Segment, locale: Locale) -> dict[str, Any]:
    return check(segment.source, segment.text or "", locale, segment.additions)
