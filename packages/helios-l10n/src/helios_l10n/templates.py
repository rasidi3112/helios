from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from helios_l10n.profile import Locale

FIELD = re.compile(r"\{(\?)?(\w+)(?:\|([\w:]+))?\}")
SPAN = re.compile(r"^([A-Z][a-z]+) to ([A-Z][a-z]+)$")
PERIOD = re.compile(r"^([A-Z][a-z]+) (\d{4}) - ([A-Z][a-z]+) (\d{4})$")
AREA = re.compile(r"^([\d,]+(?:\.\d+)?) ?(ha|km²|km2)$")
RAI_PER = {"ha": Decimal("6.25"), "km²": Decimal("625"), "km2": Decimal("625")}
WATER_M3_PER_MM_RAI = Decimal("1.6")
BUDDHIST_ERA_OFFSET = 543


@dataclass(frozen=True)
class Addition:
    kind: str
    text: str
    source: str
    note: str
    unit: str = ""

    @property
    def value(self) -> Decimal:
        return Decimal(self.text.replace(",", ""))


@dataclass(frozen=True)
class Rendering:
    text: str
    template: str
    additions: tuple[Addition, ...] = ()


class _Missing(Exception):
    ...


class _NoTemplate(Exception):
    ...


@dataclass
class _Items:
    split: str
    join: str
    patterns: list[tuple[re.Pattern[str], str]] = field(default_factory=list)


def _number(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def _fmt(value: Decimal, places: int = 0) -> str:
    q = value.quantize(Decimal(1) if places == 0 else Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    return f"{q:,.{places}f}"


class Templates:
    def __init__(self, locale: Locale) -> None:
        self.locale = locale
        data = locale.sentences
        self.filters: dict[str, str] = data.get("filters", {})
        self.sentences = [(s["id"], re.compile(s["en"]), s["to"]) for s in data.get("sentence", [])]
        self.items: dict[str, _Items] = {}
        for name, spec in (data.get("items") or {}).items():
            if len(spec["en"]) != len(spec["to"]):
                raise ValueError(f"{locale.code}: items.{name} needs one 'to' per 'en' pattern")
            self.items[name] = _Items(spec["split"], spec["join"], [(re.compile(e), t) for e, t in zip(spec["en"], spec["to"])])

    def render(self, sentence: str) -> Rendering | None:
        for template_id, pattern, target in self.sentences:
            m = pattern.fullmatch(sentence)
            if m is None:
                continue
            additions: list[Addition] = []
            try:
                text = self._fill(target, m.groupdict(), additions)
            except _NoTemplate:
                continue
            if text is not None:
                return Rendering(" ".join(text.split()), template_id, tuple(additions))
        return None

    def _fill(self, t: str, groups: dict[str, str | None], additions: list[Addition]) -> str | None:
        out, i = [], 0
        while i < len(t):
            if t.startswith("[[", i):
                j = self._close(t, i)
                pending: list[Addition] = []
                inner = self._fill(t[i + 2:j], groups, pending)
                if inner is not None:
                    out.append(inner)
                    additions += pending
                i = j + 2
                continue
            k = t.find("[[", i)
            k = len(t) if k < 0 else k
            try:
                out.append(FIELD.sub(lambda m: self._field(m, groups, additions), t[i:k]))
            except _Missing:
                return None
            i = k
        return "".join(out)

    @staticmethod
    def _close(t: str, start: int) -> int:
        depth, i = 0, start
        while i < len(t):
            if t.startswith("[[", i):
                depth, i = depth + 1, i + 2
            elif t.startswith("]]", i):
                depth, i = depth - 1, i + 2
                if depth == 0:
                    return i - 2
            else:
                i += 1
        raise ValueError(f"unbalanced [[ ]] in template: {t!r}")

    def _field(self, m: re.Match[str], groups: dict[str, str | None], additions: list[Addition]) -> str:
        presence, name, filt = m.group(1), m.group(2), m.group(3)
        if name not in groups:
            raise ValueError(f"template uses {{{name}}}, which its pattern does not capture")
        value = groups[name]
        if value is None:
            raise _Missing(name)
        if presence:
            return ""
        return self._apply(filt, value, additions) if filt else value

    def _apply(self, filt: str, value: str, additions: list[Addition]) -> str:
        loc = self.locale
        if filt == "place":
            return loc.place(value)
        if filt == "month":
            return loc.month(value)
        if filt == "span":
            m = SPAN.fullmatch(value)
            return self.filters["span"].format(start=loc.month(m[1]), end=loc.month(m[2])) if m else value
        if filt == "period":
            return self._period(value, additions)
        if filt.startswith("items:"):
            return self._items(filt.split(":", 1)[1], value, additions)
        if filt == "rain_per_rai":
            return self._rain_per_rai(value, additions)
        if filt == "area":
            return self._area(value, additions)
        raise ValueError(f"unknown template filter {filt!r}")

    def _period(self, value: str, additions: list[Addition]) -> str:
        m = PERIOD.fullmatch(value)
        if m is None:
            return value
        loc = self.locale
        text = self.filters["period"].format(start_month=loc.month(m[1]), start_year=m[2], end_month=loc.month(m[3]),
                                             end_year=m[4])
        p = loc.profile
        if p.calendar == "buddhist" and p.calendar_display == "alongside":
            years = [str(int(m[2]) + BUDDHIST_ERA_OFFSET), str(int(m[4]) + BUDDHIST_ERA_OFFSET)]
            for ce, be in zip((m[2], m[4]), years):
                additions.append(Addition("buddhist_year", be, ce, self.filters["buddhist_year_note"].format(be=be, ce=ce)))
            text += self.filters["buddhist_years"].format(start_year=years[0], end_year=years[1])
        return text

    def _items(self, name: str, value: str, additions: list[Addition]) -> str:
        spec = self.items[name]
        rendered = []
        for part in value.split(spec.split):
            for pattern, target in spec.patterns:
                m = pattern.fullmatch(part)
                if m is not None and (text := self._fill(target, m.groupdict(), additions)) is not None:
                    rendered.append(text)
                    break
            else:
                raise _NoTemplate(part)
        return spec.join.join(rendered)

    def _rain_per_rai(self, value: str, additions: list[Addition]) -> str:
        if not self.locale.shows_rain_per_land_unit:
            return ""
        m3 = _fmt(_number(value) * WATER_M3_PER_MM_RAI)
        additions.append(Addition("rain_per_rai", m3, value, self.filters["rain_per_rai_note"].format(value=m3, mm=value)))
        return self.filters["rain_per_rai"].format(value=m3)

    def _area(self, value: str, additions: list[Addition]) -> str:
        m = AREA.fullmatch(value.strip())
        if m is None:
            return value
        rai = _fmt(_number(m[1]) * RAI_PER[m[2]])
        additions.append(Addition("area_rai", rai, m[1], self.filters["area_note"].format(rai=rai, original=value),
                                  unit="km²" if m[2].startswith("km") else m[2]))
        return self.filters["area"].format(rai=rai, original=value)


def sentences(text: str) -> list[str]:
    out, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch == "“":
            depth += 1
        elif ch == "”":
            depth = max(0, depth - 1)
        elif ch == "." and depth == 0 and i + 2 < len(text) and text[i + 1] == " " and (text[i + 2].isupper() or text[i + 2] == "“"):
            if i >= 1 and text[i - 1].isupper() and (i == 1 or not text[i - 2].isalpha()):
                continue
            out.append(text[start:i + 1].strip())
            start = i + 2
    if text[start:].strip():
        out.append(text[start:].strip())
    return out


def additions_note(additions: list[Addition]) -> str:
    return "; ".join(dict.fromkeys(a.note for a in additions))
