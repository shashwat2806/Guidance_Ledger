from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

SCALE_NAMES = {10**12: " trillion", 10**9: " billion", 10**6: " million", 10**3: " thousand", 1: ""}


@dataclass(frozen=True)
class Interval:
    low: Optional[Decimal]
    high: Optional[Decimal]

    def contains(self, value):
        value = Decimal(str(value))
        if self.low is not None and value < self.low:
            return False
        if self.high is not None and value > self.high:
            return False
        return True

    def gap(self, value):
        value = Decimal(str(value))
        if self.low is not None and value < self.low:
            return self.low - value
        if self.high is not None and value > self.high:
            return value - self.high
        return Decimal(0)


def claim_interval(low, high):
    if low is None and high is None:
        raise ValueError("a claim interval needs at least one stated number")
    if low is not None and high is not None and low != high:
        return Interval(low.value - low.half_unit(), high.value + high.half_unit())
    token = low if low is not None else high
    if low is not None and high is not None:
        if token.qualifier == "lower_bound":
            return Interval(token.value, None)
        if token.qualifier == "upper_bound":
            return Interval(None, token.value)
        return Interval(token.value - token.half_unit(), token.value + token.half_unit())
    if low is not None:
        return Interval(low.value, None)
    return Interval(None, high.value)


def precision_text(token):
    step = Decimal(1).scaleb(-token.decimals)
    shown = f"{step:f}"
    if token.kind == "percent":
        return f"to the nearest {shown}%"
    return f"to the nearest ${shown}{SCALE_NAMES.get(token.scale, '')}"
