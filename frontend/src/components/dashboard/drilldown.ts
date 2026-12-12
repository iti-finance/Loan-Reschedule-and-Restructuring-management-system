/** Links from dashboard panels to the Proposals list, carrying the dashboard's filters. */

export const ATTENTION_LABELS: Record<string, string> = {
  stale_approvals: 'Awaiting approval for more than 7 days',
  awaiting_signed_copy: 'Signed copy pending',
  ready_to_implement: 'Ready for LMS implementation',
  lms_mismatch: 'LMS maturity differs from the approved maturity',
  drafts_with_violations: 'Drafts with blocking policy violations',
};

/** Filters the Proposals list understands, in the order they are shown. */
export const LIST_FILTERS = [
  'attention', 'status', 'scheme_type', 'dpd_bucket', 'date_from', 'date_to', 'state', 'branch_id', 'product_id',
] as const;

export function proposalsLink(
  dashboardParams: Record<string, string>,
  extra: Record<string, string>,
  { withDates = true }: { withDates?: boolean } = {},
): string {
  const p = new URLSearchParams();
  Object.entries({ ...dashboardParams, ...extra }).forEach(([k, v]) => {
    if (!v || (!withDates && (k === 'date_from' || k === 'date_to'))) return;
    if ((LIST_FILTERS as readonly string[]).includes(k)) p.set(k, v);
  });
  const qs = p.toString();
  return `/simulations${qs ? `?${qs}` : ''}`;
}
