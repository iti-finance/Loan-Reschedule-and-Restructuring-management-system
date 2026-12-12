"""Decimal helpers: context, rounding, conversion, date arithmetic."""
from __future__ import annotations

import calendar
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from typing import Any

from .types import EngineError, RoundingMode

PRECISION = 34  # digits of working precision for intermediate results
ZERO = Decimal("0")
ONE = Decimal("1")
PAISE = Decimal("0.01")
HUNDRED = Decimal("100")

_MODE_MAP = {
    RoundingMode.HALF_UP: ROUND_HALF_UP,
    RoundingMode.UP: ROUND_CEILING,
    RoundingMode.DOWN: ROUND_FLOOR,
}


def D(value: Any, field: str = "value") -> Decimal:
    """Convert to Decimal without going through float. Rejects None/NaN/inf."""
    if value is None or value == "":
        raise EngineError(f"{field} is required", code="MISSING_VALUE", field=field)
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, float):
        # floats are converted via repr to avoid binary expansion artefacts
        result = Decimal(repr(value))
    else:
        try:
            result = Decimal(str(value).replace(",", "").strip())
        except (InvalidOperation, ValueError):
            raise EngineError(f"{field} is not a valid number: {value!r}", code="INVALID_NUMBER", field=field)
    if not result.is_finite():
        raise EngineError(f"{field} must be a finite number", code="INVALID_NUMBER", field=field)
    return result


def round_to(value: Decimal, unit: Decimal, mode: RoundingMode = RoundingMode.HALF_UP) -> Decimal:
    """Round ``value`` to a multiple of ``unit`` using ``mode``.

    unit may be 0.01 (paise), 1 (rupee), 10, 100 etc.
    """
    if unit <= 0:
        raise EngineError("Rounding unit must be positive", code="INVALID_ROUNDING")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        quotient = (value / unit).quantize(ONE, rounding=_MODE_MAP[mode])
        result = quotient * unit
    # normalise to two decimals for presentation consistency
    return result.quantize(PAISE, rounding=ROUND_HALF_UP)


def money(value: Decimal) -> Decimal:
    """Round to paise, half-up."""
    return value.quantize(PAISE, rounding=ROUND_HALF_UP)


def format_inr(amount: Decimal | str | int, decimals: bool = False) -> str:
    """Indian digit grouping for text shown to people: 235000 -> ₹2,35,000."""
    amt = Decimal(str(amount))
    neg = amt < 0
    amt = abs(amt)
    q = amt.quantize(Decimal("0.01") if decimals else Decimal("1"), rounding=ROUND_HALF_UP)
    s = f"{q:f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    out = f"₹{whole}" + (f".{frac}" if decimals and frac else "")
    return f"-{out}" if neg else out


def add_months(d: date, months: int, anchor_day: int | None = None) -> date:
    """Add months keeping the anchor day-of-month, clamped to month end.

    ``anchor_day`` keeps a schedule on (e.g.) the 31st where possible instead of
    drifting to the 28th after February.
    """
    day = anchor_day or d.day
    total = d.month - 1 + months
    year = d.year + total // 12
    month = total % 12 + 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last))


def months_between(start: date, end: date) -> int:
    """Whole calendar months from start to end (end's day >= start's day counts)."""
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day and end.day != calendar.monthrange(end.year, end.month)[1]:
        months -= 1
    return months
