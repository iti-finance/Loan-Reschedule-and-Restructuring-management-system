# Financial calculation methodology

All calculations run in the backend engine (`backend/app/engine/`), a pure-Python
package with no web or database dependency. It uses `decimal.Decimal` with 34-digit
working precision; binary floating point is never used for money or rates. The
frontend only displays values that the engine returns.

## 1. Rates and periods

| Item | Formula |
|---|---|
| Periodic rate `r` | annual rate % ÷ 100 ÷ periods per year (12 monthly, 4 quarterly, 2 half-yearly) |
| Interest method | Reducing balance on the opening principal of each period |

## 2. EMI (mode 1: EMI from principal, rate, tenure)

```
EMI = P · r · (1+r)^n / ((1+r)^n − 1)
EMI = P / n                      when r = 0
```

The exact EMI is then rounded according to the scheme's rounding rule:
`emi_unit` (₹0.01, ₹1, ₹10, ₹100) and `emi_mode` (HALF_UP, UP or DOWN).

Reference values verified in the unit tests:
- ₹1,00,000 at 12% for 12 months: ₹8,884.88
- ₹1,00,000 at 10% for 24 months: ₹4,614.49

## 3. Tenure (mode 2: tenure from principal, rate, EMI)

```
n = ln(EMI / (EMI − P·r)) / ln(1 + r)     → rounded up to a whole instalment
```

If the EMI is less than or equal to the first period's interest (`P·r`), the engine
rejects the input with `EMI_TOO_LOW`, because the loan would never be repaid
(negative amortisation). When `n` is fractional, the last instalment is smaller.

## 4. Amortisation schedule (mode 4)

For each instalment *i*:

```
interest_i  = round_paise(opening_i × r)                        PERIODIC_30_360
            = round_paise(opening_i × rate × days_i / 365)      ACTUAL_365
            = round_paise(opening_i × rate × days_i / 360)      ACTUAL_360
principal_i = EMI − interest_i
closing_i   = opening_i − principal_i
```

The following rules are enforced:
- **Final instalment**: principal = opening balance, so the
  closing balance is exactly ₹0.00. This absorbs all rounding differences.
- **Early close**: if a rounded-up EMI retires the loan before *n*, the schedule stops
  early and a note is recorded. The engine never produces negative balances.
- **Negative amortisation**: an EMI below the interest due raises an error.
- **Due dates**: the day of month is anchored (for example 31 Jan → 28/29 Feb → 31 Mar).
- **Irregular first instalment**: with ACTUAL day-count conventions and an
  `interest_start_date`, the first period's interest uses the actual number of days.
- **Invariants checked by tests**: Σprincipal = P; principal + interest = EMI for every row;
  opening(i) = closing(i−1); cumulative interest on the last row = total interest.

## 5. Interest from a schedule (mode 3) and comparison (mode 5)

Total future interest is the sum of the interest components of the schedule. When an
**actual schedule** has been uploaded for the loan (rows with status `FUTURE`), the
existing scenario uses it as provided and does not recompute it. Continuity problems
are reported as notes and are never corrected silently. These include
principal + interest ≠ EMI, opening ≠ previous closing, non-increasing due dates, and
a final closing balance that is not zero. Without an actual schedule, the existing
scenario is *projected* from principal outstanding, rate, EMI and pending EMIs. This is
labelled `COMPUTED`, and a warning is shown.

## 6. Rescheduling vs restructuring

| | Rescheduling | Restructuring |
|---|---|---|
| Starting principal | Principal outstanding (unchanged) | POS + **eligible** overdue components |
| Overdues | Not capitalised; remain payable separately | Eligible components capitalised; others remain payable |
| What changes | EMI and/or tenure/maturity | Principal, then EMI and/or tenure |
| Eligibility of components | n/a (config must be empty) | Per scheme version: `eligible_components` |
| Interest rate | Per scheme: existing / fixed / existing ± spread | Same |
| Fees | Not applied | Processing fee per scheme (payable separately, not capitalised) |

Revised principal (restructuring) = Existing principal outstanding + Σ eligible overdue components.

Tenure modes, available to both schemes (the simulator offers Additional tenure, Proposed EMI,
Reduced EMI for a period and Moratorium):
- `ADDITIONAL_TENURE`: n = existing remaining instalments + k; the EMI is computed.
- `PROPOSED_EMI`: the tenure is computed from the EMI, and the last instalment may be smaller.
- `MATURITY_DATE`: n = number of instalments from the next due date to that date; the EMI is computed.
- `KEEP_TENURE`: n = existing remaining instalments; the EMI is computed.
- `REDUCED_EMI_PERIOD`: the borrower pays `reduced_emi` for the first `reduced_emi_months`
  instalments, then the **existing EMI** until the loan is repaid. The tenure is not fixed in
  advance: the schedule runs until the balance is zero, and the last instalment may be smaller.
  - A reduced instalment must at least cover its interest (interest-only is allowed); anything
    lower is refused as negative amortisation (`REDUCED_EMI_TOO_LOW`). After the period, the EMI
    must exceed the interest, otherwise the loan would never close (`EMI_TOO_LOW`).
  - Scheme rules: `allow_reduced_emi` must be on (`REDUCED_EMI_NOT_PERMITTED`),
    `max_reduced_emi_months` (`REDUCED_PERIOD_ABOVE_MAX`) and `min_reduced_emi`
    (`REDUCED_EMI_BELOW_MIN`). The scheme's min/max EMI apply to the EMI after the period, and the
    additional-tenure limits apply to the resulting extension.
  - The scenario's `emi` is the reduced EMI; `emi_after_period` and `reduced_emi_months` describe
    the step. The comparison adds an "EMI after reduced period" metric, and the borrower
    explanation states both EMIs and the dates on which each applies.
  - `emi_after_basis` sets the EMI after the reduced period (the same choices as `moratorium_emi_basis`):
    - `CONTRACTUAL` (default, and what proposals saved before this option used): the loan's current EMI,
      as described above.
    - `RECALCULATED`: equal EMIs computed on the outstanding left after the period, over
      n = existing remaining instalments + `additional_tenure` (optional, blank = 0) − `reduced_emi_months`.
      The reduced instalments count towards today's remaining EMIs, so with no additional months the loan
      ends on its current maturity (shifted by any moratorium months below). n ≤ 0 is refused
      (`INVALID_TENURE`, field `additional_tenure`).
    - `CUSTOM`: the EMI entered in `proposed_emi`; the tenure extends until repaid.

    With `CONTRACTUAL` or `CUSTOM`, `additional_tenure` is ignored. A fixed EMI that does not exceed the
    period's interest is refused (`EMI_TOO_LOW`, with the minimum in the error details).
  - **Moratorium first (optional).** With `moratorium_months` = M, the first M due dates have no
    EMI, then come the `reduced_emi_months` = N reduced instalments (M+1 to M+N), then the existing
    EMI until repaid. The moratorium rows are built exactly as in `MORATORIUM` below: interest per
    the scheme's `moratorium_interest` (`CAPITALISE`: added to the outstanding, EMI 0, negative
    principal component). The reduced EMI must then cover the interest on the capitalised outstanding.
    Blank or 0 means no moratorium, and the schedule is the one described above.
    - Scheme rules: the reduced-period rules above, plus `allow_moratorium`
      (`MORATORIUM_NOT_PERMITTED`) and `max_moratorium_months` (`MORATORIUM_ABOVE_MAX`). The
      additional-tenure limits apply to the whole extension, moratorium included.
    - The scenario's `pre_moratorium_months` = M; `emi`, `reduced_emi_months` and
      `emi_after_period` describe the reduced period that follows. `moratorium_months` stays 0 (it
      marks the `MORATORIUM` mode), and `moratorium_interest_amount` is the interest capitalised in
      the M months.
    - Near-term cash-flow relief = overdue capitalised + M × existing EMI + N × (existing EMI −
      reduced EMI).
    - Bulk simulation offers the same choice under "Reduced EMI for a while" (moratorium months
      in months; the reduced EMI as a % of each loan's current EMI).
- `MORATORIUM`: no EMI for the first `moratorium_months` due dates, then n = existing remaining
  instalments + `additional_tenure` (optional, blank = 0) EMIs; the EMI is computed.
  - Interest during the moratorium follows the scheme's `moratorium_interest`. The only treatment
    today is `CAPITALISE`: each moratorium period's interest (reducing balance, scheme day count)
    is added to the outstanding, so closing = opening + interest. A moratorium row has EMI 0,
    interest = the accrued interest and a negative principal component, which is the layout an LMS
    schedule uses. The EMI after the moratorium is computed on the capitalised outstanding.
  - Total future interest includes the moratorium interest. Principal components net to the
    starting principal.
  - Scheme rules: `allow_moratorium` must be on (`MORATORIUM_NOT_PERMITTED`) and
    `max_moratorium_months` (`MORATORIUM_ABOVE_MAX`). The scheme's min/max EMI apply to the EMI after
    the moratorium, and the additional-tenure limits apply to the whole extension (moratorium months
    plus any additional months).
  - The scenario's `emi` is 0 for `reduced_emi_months` (= `moratorium_months`) instalments, and
    `emi_after_period` is the EMI after it. `moratorium_interest_amount` is the interest capitalised.
  - `moratorium_emi_basis` sets the EMI after the moratorium:
    - `RECALCULATED` (default): computed as above.
    - `CONTRACTUAL`: the loan's current EMI continues.
    - `CUSTOM`: the EMI entered in `proposed_emi`.

    With `CONTRACTUAL` or `CUSTOM` the EMI is fixed, so `additional_tenure` is ignored and the tenure is
    however many instalments it takes to repay the capitalised outstanding (the last one absorbs the
    remainder). An EMI that does not exceed the period's interest is refused (`EMI_TOO_LOW`).

## 7. Comparable totals

To compare the schemes fairly, every scenario reports the **total future repayment** on
the same basis:

```
total_future_repayment = Σ scheduled instalments + overdue payable separately + fees
```

The existing loan includes its full overdue amount. A rescheduled loan includes its full
overdue amount, because nothing is capitalised. A restructured loan includes only the
non-eligible components plus fees.

## 8. Benefit classification

Each metric is classified as BENEFIT (green), COST (orange) or NEUTRAL. The overall
verdict weighs monthly relief against total cost:

| EMI lower? | Total repayment higher? | Verdict code |
|---|---|---|
| yes | yes | `RELIEF_AT_HIGHER_TOTAL_COST`: "improves affordability; does not save money" |
| yes | no | `RELIEF_WITHOUT_HIGHER_TOTAL_COST` |
| no | yes | `NO_RELIEF_HIGHER_COST` |
| no | lower | `HIGHER_EMI_LOWER_TOTAL_COST` |

The borrower explanation is generated only from these results. It describes an increase
in interest as an increase and never calls it a saving.

## 9. Reproducibility and audit

Each saved simulation stores:
- a frozen `input_snapshot` (the loan data, any actual schedule rows, and the parameters)
- the exact `scheme_version_id`, which is immutable once active
- the `engine_version`
- the full results and both schedules

`GET /simulations/{id}/verify` re-runs the engine from the snapshot and reports any
difference. Engine tests: `pytest tests/engine`.
