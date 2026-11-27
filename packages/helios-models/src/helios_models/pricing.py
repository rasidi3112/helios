from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

MTOK = Decimal(1_000_000)
USD_QUANTUM = Decimal("0.000001")


@dataclass(frozen=True)
class Price:
    input: Decimal
    output: Decimal
    cache_read: Decimal
    cache_write: Decimal
    long_prompt_threshold: int | None = None
    long_input: Decimal | None = None
    long_output: Decimal | None = None


def _p(inp: str, out: str, cache_read: str | None = None, **long: object) -> Price:
    i = Decimal(inp)
    return Price(i, Decimal(out), Decimal(cache_read) if cache_read else i * Decimal("0.1"), i * Decimal("1.25"), **long)  # type: ignore[arg-type]


PRICES: dict[str, Price] = {
    "claude-fable-5-2": _p("8.00", "40.00", "0.20"),
    "claude-opus-5-5": _p("4.00", "20.00", "0.20"),
    "claude-sonnet-5-5": _p("2.00", "10.00", "0.10"),
    "claude-haiku-5-5": _p("0.10", "0.50", long_prompt_threshold=100_000,
                           long_input=Decimal("0.50"), long_output=Decimal("2.50")),
}


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens + self.cache_read_tokens + self.cache_write_tokens


def estimate_cost(model: str, usage: TokenUsage, prices: dict[str, Price] | None = None) -> tuple[Decimal, bool]:
    price = (prices or PRICES).get(model)
    if price is None:
        return Decimal("0"), False
    inp, out = price.input, price.output
    prompt = usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens
    if price.long_prompt_threshold is not None and prompt > price.long_prompt_threshold:
        inp, out = price.long_input or inp, price.long_output or out
    usd = (
        usage.input_tokens * inp
        + usage.output_tokens * out
        + usage.cache_read_tokens * price.cache_read
        + usage.cache_write_tokens * price.cache_write
    ) / MTOK
    return usd.quantize(USD_QUANTUM), True
