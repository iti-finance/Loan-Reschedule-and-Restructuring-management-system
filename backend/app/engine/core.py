"""Core amortisation mathematics.

Calculation modes supported (spec §5):
  1. EMI from principal, rate, tenure            -> calculate_emi
  2. Tenure from principal, rate, EMI            -> calculate_tenure
  3. Interest from a repayment schedule          -> summarise_rows / Schedule.summary
  4. Month-wise amortisation                     -> generate_schedule
  5. Compare existing vs proposed schedules      -> comparison.compare_schedules

Interest method: reducing balance. For PERIODIC_30_360 every instalment period
accrues opening_principal * annual_rate / periods_per_year. For ACTUAL day-count
conventions interest accrues on the actual number of days between due dates,
which naturally produces irregular (broken-period) first instalments.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from typing import Iterable, Optional

from .decimal_utils import ONE, PAISE, PRECISION, ZERO, HUNDRED, D, add_months, format_inr, money, round_to
from .policy import MORATORIUM_INTEREST_TREATMENTS
from .types import (
    DayCount,
    EngineError,
    Frequency,
    RoundingMode,
    RoundingRule,
    Schedule,
    ScheduleRow,
    ScheduleSummary,
)

# Tolerance used when checking schedule continuity of uploaded schedules.
CONTINUITY_TOLERANCE = Decimal("1.00")


def periodic_rate(annual_rate_pct: Decimal, frequency: Frequency = Frequency.MONTHLY) -> Decimal:
    """Annual nominal rate in percent -> periodic rate as a fraction."""
    annual_rate_pct = D(annual_rate_pct, "interest_rate")
    if annual_rate_pct < 0:
        raise EngineError("Interest rate cannot be negative", code="INVALID_RATE", field="interest_rate")
    if annual_rate_pct > 100:
        raise EngineError("Interest rate above 100% p.a. is not accepted", code="INVALID_RATE", field="interest_rate")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return annual_rate_pct / HUNDRED / Decimal(frequency.periods_per_year)


def _validate_principal(principal: Decimal) -> Decimal:
    principal = D(principal, "principal")
    if principal <= 0:
        raise EngineError("Principal outstanding must be greater than zero", code="INVALID_PRINCIPAL", field="principal")
    return principal


def calculate_emi_exact(principal: Decimal, annual_rate_pct: Decimal, n: int,
                        frequency: Frequency = Frequency.MONTHLY) -> Decimal:
    """Unrounded EMI.  EMI = P * r * (1+r)^n / ((1+r)^n - 1)."""
    principal = _validate_principal(principal)
    if not isinstance(n, int) or n <= 0:
        raise EngineError("Number of instalments must be a positive whole number", code="INVALID_TENURE", field="tenure")
    r = periodic_rate(annual_rate_pct, frequency)
    with localcontext() as ctx:
        ctx.prec = PRECISION
        if r == 0:
            return principal / Decimal(n)
        growth = (ONE + r) ** n
        return principal * growth * r / (growth - ONE)


def calculate_emi(principal: Decimal, annual_rate_pct: Decimal, n: int,
                  frequency: Frequency = Frequency.MONTHLY,
                  rounding: RoundingRule = RoundingRule()) -> Decimal:
    """EMI rounded per the rounding rule."""
    return round_to(calculate_emi_exact(principal, annual_rate_pct, n, frequency),
                    rounding.emi_unit, rounding.emi_mode)


@dataclass
class TenureResult:
    instalments: int            # whole instalments required (last may be smaller)
    exact: Decimal              # fractional tenure before ceiling


def calculate_tenure(principal: Decimal, annual_rate_pct: Decimal, emi: Decimal,
                     frequency: Frequency = Frequency.MONTHLY) -> TenureResult:
    """Number of instalments needed to repay ``principal`` with a fixed ``emi``.

    n = ln(EMI / (EMI - P r)) / ln(1 + r)
    Raises if the EMI does not even cover the first period's interest.
    """
    principal = _validate_principal(principal)
    emi = D(emi, "emi")
    if emi <= 0:
        raise EngineError("EMI must be greater than zero", code="INVALID_EMI", field="emi")
    r = periodic_rate(annual_rate_pct, frequency)
    with localcontext() as ctx:
        ctx.prec = PRECISION
        if r == 0:
            exact = principal / emi
        else:
            first_interest = principal * r
            if emi <= first_interest:
                raise EngineError(
                    f"EMI of {format_inr(money(emi), True)} does not cover the periodic interest of "
                    f"{format_inr(money(first_interest), True)}; the loan would never be repaid (negative amortisation).",
                    code="EMI_TOO_LOW", field="emi")
            exact = (emi / (emi - first_interest)).ln() / (ONE + r).ln()
        whole = exact.to_integral_value()
        # treat values within 1e-9 of an integer as that integer (rounding noise)
        if abs(exact - whole) < Decimal("1e-9"):
            n = int(whole)
        else:
            n = int(exact.to_integral_value(rounding="ROUND_CEILING"))
    if n <= 0:
        raise EngineError("Computed tenure is not positive", code="INVALID_TENURE")
    return TenureResult(instalments=n, exact=exact.quantize(Decimal("0.0001")))


def instalments_until(first_due: date, maturity: date, frequency: Frequency = Frequency.MONTHLY) -> int:
    """Number of instalments falling on or between first_due and maturity."""
    if maturity < first_due:
        raise EngineError("Maturity date cannot be before the next due date", code="INVALID_MATURITY", field="maturity_date")
    months = (maturity.year - first_due.year) * 12 + (maturity.month - first_due.month)
    return months // frequency.months + 1


def due_dates(first_due: date, n: int, frequency: Frequency = Frequency.MONTHLY) -> list[date]:
    anchor = first_due.day
    return [add_months(first_due, i * frequency.months, anchor) for i in range(n)]


def _interest_for_period(opening: Decimal, annual_rate_pct: Decimal, r_periodic: Decimal,
                         day_count: DayCount, start: date, end: date) -> tuple[Decimal, int]:
    days = (end - start).days
    with localcontext() as ctx:
        ctx.prec = PRECISION
        if day_count == DayCount.PERIODIC_30_360:
            raw = opening * r_periodic
        elif day_count == DayCount.ACTUAL_365:
            raw = opening * annual_rate_pct / HUNDRED * Decimal(days) / Decimal(365)
        elif day_count == DayCount.ACTUAL_360:
            raw = opening * annual_rate_pct / HUNDRED * Decimal(days) / Decimal(360)
        else:  # pragma: no cover
            raise EngineError(f"Unsupported day count {day_count}")
    return raw, days


def generate_schedule(principal: Decimal,
                      annual_rate_pct: Decimal,
                      n: int,
                      first_due_date: date,
                      frequency: Frequency = Frequency.MONTHLY,
                      emi: Optional[Decimal] = None,
                      rounding: RoundingRule = RoundingRule(),
                      day_count: DayCount = DayCount.PERIODIC_30_360,
                      interest_start_date: Optional[date] = None) -> Schedule:
    """Generate a reducing-balance amortisation schedule.

    * ``emi`` may be supplied (e.g. user-proposed EMI). If omitted it is computed.
    * The final instalment is always adjusted so that closing principal is exactly 0
      (it absorbs rounding differences).
    * If a rounded-up EMI would retire the loan early, the schedule ends early and a
      note is recorded rather than producing negative balances.
    * ``interest_start_date`` (for ACTUAL day counts) is the date from which interest
      accrues before the first instalment; a gap different from one period produces an
      irregular first instalment.
    """
    principal = _validate_principal(principal)
    annual_rate_pct = D(annual_rate_pct, "interest_rate")
    if not isinstance(n, int) or n <= 0:
        raise EngineError("Number of instalments must be a positive whole number", code="INVALID_TENURE", field="tenure")
    if n > 600:
        raise EngineError("Tenure above 600 instalments is not supported", code="INVALID_TENURE", field="tenure")
    r = periodic_rate(annual_rate_pct, frequency)
    if emi is None:
        emi = calculate_emi(principal, annual_rate_pct, n, frequency, rounding)
    emi = money(D(emi, "emi"))
    if emi <= 0:
        raise EngineError("EMI must be greater than zero", code="INVALID_EMI", field="emi")

    dates = due_dates(first_due_date, n, frequency)
    prev = interest_start_date or add_months(first_due_date, -frequency.months)
    notes: list[str] = []
    rows: list[ScheduleRow] = []
    opening = money(principal)
    cumulative = ZERO

    for i, due in enumerate(dates, start=1):
        raw_interest, days = _interest_for_period(opening, annual_rate_pct, r, day_count, prev, due)
        interest = round_to(raw_interest, rounding.component_unit, RoundingMode.HALF_UP)
        is_last = i == n
        principal_part = emi - interest
        if not is_last and principal_part < 0:
            raise EngineError(
                f"Instalment {i}: EMI {format_inr(emi, True)} is lower than interest {format_inr(interest, True)}; "
                "this would increase the outstanding (negative amortisation).",
                code="NEGATIVE_AMORTISATION", field="emi")
        closes_early = (not is_last) and (opening - principal_part) <= 0
        if is_last or closes_early:
            principal_part = opening
            payment = money(principal_part + interest)
            closing = ZERO
        else:
            payment = emi
            closing = money(opening - principal_part)
        cumulative = money(cumulative + interest)
        rows.append(ScheduleRow(
            instalment_no=i, due_date=due, opening_principal=opening, emi=payment,
            principal_component=money(principal_part), interest_component=interest,
            closing_principal=closing, cumulative_interest=cumulative, days=days,
        ))
        if closes_early:
            notes.append(f"Loan closes at instalment {i} of {n} because the rounded EMI repays it early.")
            break
        opening = closing
        prev = due

    if rows and rows[-1].emi > emi * 2:
        notes.append("Final instalment is significantly higher than the regular EMI; review the tenure/EMI inputs.")
    schedule = Schedule(rows=rows, basis="COMPUTED", notes=notes)
    schedule.summary = summarise_rows(rows, regular_emi=emi)
    return schedule


MAX_INSTALMENTS = 600


def generate_reduced_emi_schedule(principal: Decimal,
                                  annual_rate_pct: Decimal,
                                  first_due_date: date,
                                  reduced_emi: Decimal,
                                  reduced_instalments: int,
                                  regular_emi: Optional[Decimal],
                                  frequency: Frequency = Frequency.MONTHLY,
                                  rounding: RoundingRule = RoundingRule(),
                                  day_count: DayCount = DayCount.PERIODIC_30_360,
                                  moratorium_instalments: int = 0,
                                  interest_treatment: str = "CAPITALISE",
                                  repayment_instalments: Optional[int] = None,
                                  after_field: str = "emi") -> Schedule:
    """Stepped schedule: ``reduced_emi`` for the first ``reduced_instalments``, then ``regular_emi``
    until the loan is repaid. The tenure is whatever that takes; the last instalment absorbs the remainder.

    ``regular_emi`` None (a recalculated EMI after the period): the outstanding left after the period is repaid
    in ``repayment_instalments`` equal EMIs computed on it, as ``generate_schedule`` does.

    ``moratorium_instalments`` (optional) puts that many instalments with no EMI in front of the reduced period;
    their interest is treated per ``interest_treatment`` (CAPITALISE: added to the outstanding, as in
    ``generate_moratorium_schedule``). The reduced period is then instalments M+1 .. M+``reduced_instalments``.

    Negative amortisation is refused: a reduced instalment must at least cover its interest, and an
    instalment after the reduced period must exceed its interest (otherwise the loan never closes).
    ``after_field`` is the input an EMI-after-the-period error points at (``emi`` for the current EMI,
    ``proposed_emi`` for one the user entered).
    """
    principal = _validate_principal(principal)
    annual_rate_pct = D(annual_rate_pct, "interest_rate")
    reduced_emi = money(D(reduced_emi, "reduced_emi"))
    recalculate = regular_emi is None
    if recalculate:
        if not isinstance(repayment_instalments, int) or repayment_instalments <= 0:
            raise EngineError("At least one EMI must remain after the reduced EMI period; add months or shorten the period",
                              code="INVALID_TENURE", field="additional_tenure")
        regular_emi = money(ZERO)     # not used: the EMI after the period is computed
    else:
        regular_emi = money(D(regular_emi, after_field))
    if not isinstance(reduced_instalments, int) or reduced_instalments <= 0:
        raise EngineError("Reduced EMI period must be a positive whole number of instalments",
                          code="INVALID_PERIOD", field="reduced_emi_months")
    if not isinstance(moratorium_instalments, int) or moratorium_instalments < 0:
        raise EngineError("Moratorium period must be a whole number of months",
                          code="INVALID_PERIOD", field="moratorium_months")
    if moratorium_instalments and interest_treatment not in MORATORIUM_INTEREST_TREATMENTS:
        raise EngineError(f"Moratorium interest treatment must be one of {MORATORIUM_INTEREST_TREATMENTS}",
                          code="INVALID_SCHEME_CONFIG", field="moratorium_interest")
    if reduced_emi <= 0:
        raise EngineError("Reduced EMI must be greater than zero", code="INVALID_EMI", field="reduced_emi")
    if not recalculate and regular_emi <= 0:
        raise EngineError("EMI after the reduced period must be greater than zero", code="INVALID_EMI", field=after_field)
    end = moratorium_instalments + reduced_instalments          # last instalment of the relief period
    if recalculate and end + repayment_instalments > MAX_INSTALMENTS:  # type: ignore[operator]
        raise EngineError(f"Tenure above {MAX_INSTALMENTS} instalments is not supported",
                          code="INVALID_TENURE", field="additional_tenure")
    r = periodic_rate(annual_rate_pct, frequency)

    anchor = first_due_date.day
    prev = add_months(first_due_date, -frequency.months)
    rows: list[ScheduleRow] = []
    opening = money(principal)
    cumulative = ZERO
    i = 0
    # With a recalculated EMI only the relief period is built here; the repayment after it follows below.
    while opening > 0 and not (recalculate and i >= end):
        i += 1
        if i > MAX_INSTALMENTS:
            raise EngineError(f"The loan would need more than {MAX_INSTALMENTS} instalments to close; "
                              "increase the EMI after the reduced period or shorten the period.",
                              code="INVALID_TENURE", field="reduced_emi")
        due = add_months(first_due_date, (i - 1) * frequency.months, anchor)
        raw_interest, days = _interest_for_period(opening, annual_rate_pct, r, day_count, prev, due)
        interest = round_to(raw_interest, rounding.component_unit, RoundingMode.HALF_UP)
        if i <= moratorium_instalments:          # no EMI; CAPITALISE: interest added to the outstanding
            closing = money(opening + interest)
            cumulative = money(cumulative + interest)
            rows.append(ScheduleRow(
                instalment_no=i, due_date=due, opening_principal=opening, emi=money(ZERO),
                principal_component=money(-interest), interest_component=interest,
                closing_principal=closing, cumulative_interest=cumulative, days=days,
            ))
            opening, prev = closing, due
            continue
        in_period = i <= moratorium_instalments + reduced_instalments
        emi = reduced_emi if in_period else regular_emi
        if opening + interest <= emi:            # final instalment: pay off the balance
            principal_part, payment, closing = opening, money(opening + interest), ZERO
        else:
            principal_part = emi - interest
            if in_period and principal_part < 0:
                raise EngineError(
                    f"Instalment {i}: reduced EMI {format_inr(reduced_emi, True)} does not cover the interest of "
                    f"{format_inr(interest, True)}; the outstanding would increase (negative amortisation). "
                    f"Enter a reduced EMI of at least {format_inr(interest, True)}.",
                    code="REDUCED_EMI_TOO_LOW", field="reduced_emi", minimum=interest)
            if not in_period and principal_part <= 0:
                raise EngineError(
                    f"Instalment {i}: EMI {format_inr(regular_emi, True)} after the reduced period does not exceed the "
                    f"interest of {format_inr(interest, True)}; the loan would never be repaid.",
                    code="EMI_TOO_LOW", field=after_field, minimum=interest + Decimal("0.01"))
            payment, closing = emi, money(opening - principal_part)
        cumulative = money(cumulative + interest)
        rows.append(ScheduleRow(
            instalment_no=i, due_date=due, opening_principal=opening, emi=payment,
            principal_component=money(principal_part), interest_component=interest,
            closing_principal=closing, cumulative_interest=cumulative, days=days,
        ))
        opening, prev = closing, due

    notes: list[str] = []
    if recalculate and opening > 0:
        # Equal EMIs on what is left after the relief period, interest running from its last due date.
        repay = generate_schedule(opening, annual_rate_pct, repayment_instalments,  # type: ignore[arg-type]
                                  add_months(first_due_date, end * frequency.months, anchor), frequency,
                                  rounding=rounding, day_count=day_count, interest_start_date=prev)
        for row in repay.rows:
            cumulative = money(cumulative + row.interest_component)
            rows.append(ScheduleRow(
                instalment_no=row.instalment_no + end, due_date=row.due_date, opening_principal=row.opening_principal,
                emi=row.emi, principal_component=row.principal_component, interest_component=row.interest_component,
                closing_principal=row.closing_principal, cumulative_interest=cumulative, days=row.days,
            ))
        notes.extend(repay.notes)
    if len(rows) <= end:
        notes.append(f"The loan is fully repaid within the reduced-EMI period (instalment {len(rows)}).")
    schedule = Schedule(rows=rows, basis="COMPUTED", notes=notes)
    schedule.summary = summarise_rows(rows, regular_emi=reduced_emi)
    return schedule


def generate_moratorium_schedule(principal: Decimal,
                                 annual_rate_pct: Decimal,
                                 first_due_date: date,
                                 moratorium_instalments: int,
                                 repayment_instalments: int,
                                 frequency: Frequency = Frequency.MONTHLY,
                                 rounding: RoundingRule = RoundingRule(),
                                 day_count: DayCount = DayCount.PERIODIC_30_360,
                                 interest_treatment: str = "CAPITALISE",
                                 emi_after: Optional[Decimal] = None) -> tuple[Schedule, Decimal]:
    """Moratorium: no EMI for the first ``moratorium_instalments`` due dates, then ``repayment_instalments``
    EMIs that repay the loan. Returns (schedule, EMI after the moratorium).

    ``emi_after`` (optional) fixes the EMI after the moratorium (e.g. the contractual EMI or an EMI the user
    enters); ``repayment_instalments`` is then ignored and the tenure is whatever it takes to repay the
    capitalised outstanding at that EMI (the last instalment absorbs the remainder).

    Interest treatment during the moratorium (from the scheme policy):
      * CAPITALISE: each period's interest accrues and is added to the outstanding. A moratorium row has
        EMI 0, interest = the accrued interest and a negative principal component (the same layout as an
        LMS schedule), so closing = opening + interest. The EMI is then computed on the capitalised outstanding.
    """
    if emi_after is not None:
        emi_after = money(D(emi_after, "emi"))
        if emi_after <= 0:
            raise EngineError("EMI after the moratorium must be greater than zero", code="INVALID_EMI", field="proposed_emi")
        repayment_instalments = 1   # not used: the tenure follows from the fixed EMI
    principal = _validate_principal(principal)
    annual_rate_pct = D(annual_rate_pct, "interest_rate")
    if interest_treatment not in MORATORIUM_INTEREST_TREATMENTS:
        raise EngineError(f"Moratorium interest treatment must be one of {MORATORIUM_INTEREST_TREATMENTS}",
                          code="INVALID_SCHEME_CONFIG", field="moratorium_interest")
    if not isinstance(moratorium_instalments, int) or moratorium_instalments <= 0:
        raise EngineError("Moratorium period must be a positive whole number of months",
                          code="INVALID_PERIOD", field="moratorium_months")
    if not isinstance(repayment_instalments, int) or repayment_instalments <= 0:
        raise EngineError("At least one EMI must remain after the moratorium",
                          code="INVALID_TENURE", field="additional_tenure")
    if moratorium_instalments + repayment_instalments > MAX_INSTALMENTS:
        raise EngineError(f"Tenure above {MAX_INSTALMENTS} instalments is not supported",
                          code="INVALID_TENURE", field="moratorium_months")
    r = periodic_rate(annual_rate_pct, frequency)
    dates = due_dates(first_due_date, moratorium_instalments + 1, frequency)
    prev = add_months(first_due_date, -frequency.months)
    rows: list[ScheduleRow] = []
    opening = money(principal)
    cumulative = ZERO
    for i, due in enumerate(dates[:moratorium_instalments], start=1):
        raw_interest, days = _interest_for_period(opening, annual_rate_pct, r, day_count, prev, due)
        interest = round_to(raw_interest, rounding.component_unit, RoundingMode.HALF_UP)
        closing = money(opening + interest)          # CAPITALISE: interest added to the outstanding
        cumulative = money(cumulative + interest)
        rows.append(ScheduleRow(
            instalment_no=i, due_date=due, opening_principal=opening, emi=money(ZERO),
            principal_component=money(-interest), interest_component=interest,
            closing_principal=closing, cumulative_interest=cumulative, days=days,
        ))
        opening, prev = closing, due

    if emi_after is not None:
        return _fixed_emi_after_moratorium(rows, opening, prev, dates[moratorium_instalments], emi_after,
                                           annual_rate_pct, r, frequency, rounding, day_count, cumulative), emi_after

    repay = generate_schedule(opening, annual_rate_pct, repayment_instalments, dates[moratorium_instalments],
                              frequency, rounding=rounding, day_count=day_count, interest_start_date=prev)
    after = repay.summary.regular_emi  # type: ignore[union-attr]
    for row in repay.rows:
        cumulative = money(cumulative + row.interest_component)
        rows.append(ScheduleRow(
            instalment_no=row.instalment_no + moratorium_instalments, due_date=row.due_date,
            opening_principal=row.opening_principal, emi=row.emi, principal_component=row.principal_component,
            interest_component=row.interest_component, closing_principal=row.closing_principal,
            cumulative_interest=cumulative, days=row.days,
        ))
    schedule = Schedule(rows=rows, basis="COMPUTED", notes=list(repay.notes))
    schedule.summary = summarise_rows(rows, regular_emi=money(ZERO))   # the EMI during the moratorium
    return schedule, after


def _fixed_emi_after_moratorium(rows: list[ScheduleRow], opening: Decimal, prev: date, first_due: date,
                                emi: Decimal, annual_rate_pct: Decimal, r: Decimal, frequency: Frequency,
                                rounding: RoundingRule, day_count: DayCount, cumulative: Decimal) -> Schedule:
    """Append instalments of a fixed ``emi`` to the moratorium ``rows`` until the loan is repaid."""
    k = len(rows)
    anchor = first_due.day
    i = 0
    while opening > 0:
        i += 1
        if k + i > MAX_INSTALMENTS:
            raise EngineError(f"The loan would need more than {MAX_INSTALMENTS} instalments to close; "
                              "increase the EMI after the moratorium.", code="INVALID_TENURE", field="proposed_emi")
        due = add_months(first_due, (i - 1) * frequency.months, anchor)
        raw_interest, days = _interest_for_period(opening, annual_rate_pct, r, day_count, prev, due)
        interest = round_to(raw_interest, rounding.component_unit, RoundingMode.HALF_UP)
        if opening + interest <= emi:            # final instalment: pay off the balance
            principal_part, payment, closing = opening, money(opening + interest), ZERO
        else:
            principal_part = emi - interest
            if principal_part <= 0:
                raise EngineError(
                    f"Instalment {k + i}: EMI {format_inr(emi, True)} after the moratorium does not exceed the interest of "
                    f"{format_inr(interest, True)}; the loan would never be repaid. Enter an EMI above {format_inr(interest, True)}.",
                    code="EMI_TOO_LOW", field="proposed_emi")
            payment, closing = emi, money(opening - principal_part)
        cumulative = money(cumulative + interest)
        rows.append(ScheduleRow(
            instalment_no=k + i, due_date=due, opening_principal=opening, emi=payment,
            principal_component=money(principal_part), interest_component=interest,
            closing_principal=closing, cumulative_interest=cumulative, days=days,
        ))
        opening, prev = closing, due
    schedule = Schedule(rows=rows, basis="COMPUTED", notes=[])
    schedule.summary = summarise_rows(rows, regular_emi=money(ZERO))   # the EMI during the moratorium
    return schedule


def summarise_rows(rows: list[ScheduleRow], regular_emi: Optional[Decimal] = None) -> ScheduleSummary:
    if not rows:
        return ScheduleSummary(0, ZERO, ZERO, ZERO, None, None, regular_emi or ZERO, ZERO)
    total_p = money(sum((r.principal_component for r in rows), ZERO))
    total_i = money(sum((r.interest_component for r in rows), ZERO))
    total = money(sum((r.emi for r in rows), ZERO))
    return ScheduleSummary(
        instalments=len(rows), total_principal=total_p, total_interest=total_i, total_payment=total,
        first_due_date=rows[0].due_date, maturity_date=rows[-1].due_date,
        regular_emi=regular_emi if regular_emi is not None else rows[0].emi,
        last_instalment=rows[-1].emi,
    )


def schedule_from_actual(rows: Iterable[dict]) -> Schedule:
    """Build a Schedule from an actual (uploaded/entered) pending repayment schedule.

    Required keys per row: instalment_no, due_date, emi, principal_component,
    interest_component. opening/closing are optional and are validated if present.
    Continuity problems are reported in ``notes`` (never silently fixed).
    """
    parsed: list[ScheduleRow] = []
    notes: list[str] = []
    cumulative = ZERO
    for raw in sorted(rows, key=lambda x: int(x["instalment_no"])):
        no = int(raw["instalment_no"])
        due = raw["due_date"] if isinstance(raw["due_date"], date) else date.fromisoformat(str(raw["due_date"]))
        emi = money(D(raw["emi"], f"emi (instalment {no})"))
        p = money(D(raw["principal_component"], f"principal_component (instalment {no})"))
        i = money(D(raw["interest_component"], f"interest_component (instalment {no})"))
        if abs((p + i) - emi) > CONTINUITY_TOLERANCE:
            notes.append(f"Instalment {no}: principal + interest ({p + i}) differs from EMI ({emi}).")
        opening = money(D(raw["opening_principal"])) if raw.get("opening_principal") not in (None, "") else None
        closing = money(D(raw["closing_principal"])) if raw.get("closing_principal") not in (None, "") else None
        if parsed:
            prev = parsed[-1]
            if opening is None:
                opening = prev.closing_principal
            elif abs(opening - prev.closing_principal) > CONTINUITY_TOLERANCE:
                notes.append(f"Instalment {no}: opening principal {opening} does not match previous closing {prev.closing_principal}.")
            if due <= prev.due_date:
                notes.append(f"Instalment {no}: due date {due} is not after previous due date {prev.due_date}.")
        if opening is None:
            opening = money(p + (closing if closing is not None else ZERO))
        if closing is None:
            closing = money(opening - p)
        elif abs(closing - (opening - p)) > CONTINUITY_TOLERANCE:
            notes.append(f"Instalment {no}: closing {closing} != opening {opening} - principal {p}.")
        cumulative = money(cumulative + i)
        parsed.append(ScheduleRow(no, due, opening, emi, p, i, closing, cumulative))
    if not parsed:
        raise EngineError("Actual schedule has no rows", code="EMPTY_SCHEDULE")
    if parsed[-1].closing_principal > CONTINUITY_TOLERANCE:
        notes.append(f"Uploaded schedule does not close to zero (final closing {parsed[-1].closing_principal}).")
    regular = max((r.emi for r in parsed), default=ZERO) if len(parsed) == 1 else parsed[0].emi
    sched = Schedule(rows=parsed, basis="ACTUAL_UPLOADED", notes=notes)
    sched.summary = summarise_rows(parsed, regular_emi=regular)
    return sched


@dataclass
class PartPaymentResult:
    revised_principal: Decimal
    mode: str
    revised_emi: Decimal
    revised_instalments: int


def part_payment_adjustment(principal: Decimal, part_payment: Decimal, annual_rate_pct: Decimal,
                            current_emi: Decimal, remaining_instalments: int, mode: str,
                            frequency: Frequency = Frequency.MONTHLY,
                            rounding: RoundingRule = RoundingRule()) -> PartPaymentResult:
    """Apply a part-prepayment and recompute either EMI (keep tenure) or tenure (keep EMI)."""
    principal = _validate_principal(principal)
    part_payment = D(part_payment, "part_payment")
    if part_payment <= 0 or part_payment >= principal:
        raise EngineError("Part payment must be positive and less than principal outstanding",
                          code="INVALID_PART_PAYMENT", field="part_payment")
    revised = money(principal - part_payment)
    if mode == "REDUCE_EMI":
        emi = calculate_emi(revised, annual_rate_pct, remaining_instalments, frequency, rounding)
        return PartPaymentResult(revised, mode, emi, remaining_instalments)
    if mode == "REDUCE_TENURE":
        t = calculate_tenure(revised, annual_rate_pct, current_emi, frequency)
        return PartPaymentResult(revised, mode, money(D(current_emi)), t.instalments)
    raise EngineError("mode must be REDUCE_EMI or REDUCE_TENURE", code="INVALID_MODE", field="mode")
