# Assumptions and open business questions

The specification asks that ambiguous business rules be documented and confirmed rather
than invented. Rules are configurable wherever possible. The items below need
confirmation from Credit, Risk and Compliance before go-live.

## A. Assumptions made in the implementation

| # | Assumption | Where | How to change |
|---|---|---|---|
| A1 | Interest is reducing-balance. The default day count is periodic (annual rate ÷ 12), the standard EMI basis. | Scheme config `day_count` | Choose ACTUAL_365 / ACTUAL_360 per scheme |
| A2 | The EMI is rounded to the nearest ₹1 (half-up), components to paise, and the last instalment absorbs the difference. | Scheme config `rounding` | Per scheme |
| A3 | Principal outstanding **excludes** overdue principal. Overdue principal is held as a separate overdue component, which is the common LMS convention. | Loan input | Confirm against your LMS extract |
| A4 | Rescheduling never capitalises overdues; they remain payable separately. | Engine + scheme validation | Policy decision |
| A5 | The revised schedule starts at the loan's *next due date* unless another first due date is supplied. | `ProposalParams.next_due_date` | Per simulation |
| A6 | No interest accrues between the data as-of date and the next due date beyond the regular period interest (no broken-period adjustment) unless ACTUAL day count and an interest start date are used. | Engine | Confirm |
| A7 | The processing fee (if configured) is payable separately and is not capitalised. GST or other tax on it is the configurable `processing_fee_tax_pct`, which defaults to 0. | Scheme config | Confirm the tax treatment |
| A8 | The approval authority limit is checked against the **revised principal**. Above the limit, the approver is blocked and must escalate. | Scheme config `approval_authority_limit` | Confirm the metric and hierarchy |
| A9 | Makers see only loans and proposals for their own branch. Other roles see all branches. | `branch_scope()` | Confirm the regional hierarchy |
| A10 | The administrator role holds every permission: it can enter and import loans, simulate, check, approve and record LMS implementation. Through `workflow:override_segregation` it may also act as maker, checker and approver on the same proposal; each such action is flagged `segregation_override: true` in the audit log. All other roles keep strict segregation: a proposal's maker can never check or approve it, and its checker cannot approve it. | Seeded role permissions; workflow rules; migration 0003 | Edit `scripts/seed.py` / roles |
| A11 | Floating-rate loans are simulated at the current rate; no future rate path is assumed. | Engine | Needs a policy decision |
| A12 | Only MONTHLY, QUARTERLY and HALF_YEARLY frequencies are supported. | Engine | Extend `Frequency` |

## B. Sample data is not policy

`scripts/seed.py` creates two schemes, **RESCH_SAMPLE** and **RESTR_SAMPLE**, so the
application can be tested. Their values are placeholders, not recommendations:
- maximum additional tenure of 24 or 36 months
- overdue principal and overdue interest as the eligible components

Replace them with approved schemes before go-live.

## C. Questions to confirm (not implemented as rules)

1. **Eligible components for capitalisation**: which of overdue principal, overdue interest, penal charges, bounce charges and other charges may be capitalised under each scheme? Compliance should confirm this against the RBI framework applicable to the company, including the guidance on penal charges and on restructuring and asset classification.
2. **Asset classification and provisioning** after restructuring: this is outside the scope of the simulator. Should the proposal display a classification impact?
3. **Interest rate after restructuring**: unchanged, a fixed revised rate, or a spread?
4. **Moratorium / step-up / step-down EMIs**: are these required in scheme variants? The engine supports irregular first and last instalments today.
5. **Eligibility rules**: the DPD bands, products, states, vintage, number of prior restructurings, and any minimum EMIs paid.
6. **Approval matrix**: are authority levels by amount, by branch, region or HO, or by scheme? Is a second approver needed above a threshold?
7. **Charges on rescheduling**: does any fee apply?
8. **Borrower communication**: which language(s) should explanations use? Explanations are English templates today; a Hindi or regional template can be added in `engine/explanation.py`.
9. **LMS integration**: what format does the implementation hand-off use (file or API)? The current release only records the LMS reference number.
10. **Four-eyes control on scheme changes**: should a second administrator approve activation of a scheme version?
11. **Data retention period** for simulations, proposals and audit logs.
