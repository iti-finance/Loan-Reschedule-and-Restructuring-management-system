import { Box, Paper, Typography } from '@mui/material';
import type { Theme } from '@mui/material/styles';
import type { ReactNode } from 'react';
import { costColor } from '../theme';
import { fmtDate, inrCompact, toNumber } from '../utils/format';
import { GridBox } from './common';

/** POST /simulations/selection-summary: totals over the proposals ticked for a bulk approval. */
export interface SelectionSummary {
  count: number;
  not_found: number;
  will_approve: number;
  skipped: { key: string; label: string; count: number }[];
  principal_existing: string; principal_proposed: string; principal_max: string;
  overdue_capitalised: string; moratorium_interest_capitalised: string; interest_capitalised: string;
  additional_interest: string; additional_interest_max: string; additional_interest_avg: string;
  max_tenure: number; max_extension: number; avg_extension: number;
  latest_maturity: string | null; latest_maturity_ref: string | null; maturity_pushed_later: number;
  latest_maturity_existing: string | null; latest_maturity_existing_ref: string | null;
  emi_existing: string; emi_proposed: string; emi_first_instalment: string;
  in_relief: number; min_relief_months: number; max_relief_months: number;
  rescheduling: number; restructuring: number;
  with_moratorium: number; max_moratorium_months: number; with_reduced_emi: number;
}

const n = (v: number) => v.toLocaleString('en-IN');
const plural = (v: number, word: string) => `${n(v)} ${word}${v === 1 ? '' : 's'}`;
const signedMonths = (v: number) => `${v > 0 ? '+' : ''}${v.toLocaleString('en-IN', { maximumFractionDigits: 1 })} m`;
const cost = (t: Theme) => costColor(t.palette.mode);

function Kpi({ label, value, hint, color }: { label: string; value: ReactNode; hint?: ReactNode; color?: (t: Theme) => string }) {
  return (
    <Paper variant="outlined" sx={{ p: 1.5, height: '100%' }}>
      <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 600 }}>{label}</Typography>
      <Typography variant="h6" sx={(t) => ({ lineHeight: 1.3, mt: 0.25, color: color ? color(t) : undefined })}>{value}</Typography>
      {hint && <Typography variant="caption" color="text.secondary" component="div" sx={{ lineHeight: 1.35 }}>{hint}</Typography>}
    </Paper>
  );
}

/** One line for the selection bar while proposals are being ticked. */
export function selectionLine(s: SelectionSummary): string {
  return [
    `${inrCompact(s.principal_proposed)} principal after relief`,
    `max tenure ${n(s.max_tenure)} m`,
    `${inrCompact(s.interest_capitalised)} interest capitalised`,
    s.will_approve < s.count ? `${n(s.count - s.will_approve)} will be skipped` : null,
  ].filter(Boolean).join(' · ');
}

export default function SelectionKpis({ s }: { s: SelectionSummary }) {
  const skippedCount = s.count - s.will_approve;
  const emiNow = toNumber(s.emi_existing);
  const pctChange = (to: string) => {
    const p = emiNow ? Math.round(((toNumber(to) - emiNow) / emiNow) * 1000) / 10 : 0;
    return p < 0 ? `${-p}% lower` : p > 0 ? `${p}% higher` : 'no change';
  };
  // With a moratorium / reduced-EMI period the collection drops during that period; lead with that.
  const reliefEmi = s.in_relief > 0 && toNumber(s.emi_first_instalment) !== toNumber(s.emi_proposed);
  const reliefSpan = s.min_relief_months === s.max_relief_months
    ? `${n(s.max_relief_months)} months` : `${n(s.min_relief_months)}–${n(s.max_relief_months)} months`;
  const principalAdded = toNumber(s.principal_proposed) - toNumber(s.principal_existing);
  const capitalised = toNumber(s.interest_capitalised);
  return (
    <GridBox cols={4} gap={1.5}>
      <Kpi label="Will be approved" value={`${n(s.will_approve)} of ${n(s.count)}`}
        color={skippedCount ? (t) => t.palette.warning.main : (t) => t.palette.success.main}
        hint={skippedCount
          ? <>Skipped: {s.skipped.map((x) => `${x.label.toLowerCase()} (${n(x.count)})`).join('; ')}</>
          : 'None will be skipped'} />
      <Kpi label="Principal outstanding" value={<>{inrCompact(s.principal_existing)} → {inrCompact(s.principal_proposed)}</>}
        hint={`${principalAdded > 0 ? `${inrCompact(principalAdded)} added by capitalisation` : 'Unchanged: nothing added to principal'}`
          + ` · largest loan ${inrCompact(s.principal_max)}`} />
      <Kpi label="Interest capitalised" value={inrCompact(s.interest_capitalised)} color={capitalised ? cost : undefined}
        hint={capitalised
          ? `Overdue ${inrCompact(s.overdue_capitalised)} · moratorium interest ${inrCompact(s.moratorium_interest_capitalised)}`
          : 'None: no overdue or moratorium interest is capitalised in these proposals'} />
      <Kpi label="Additional interest cost" value={inrCompact(s.additional_interest)} color={cost}
        hint={`Highest loan ${inrCompact(s.additional_interest_max)} · average ${inrCompact(s.additional_interest_avg)}`} />
      <Kpi label="Max tenure after relief" value={`${n(s.max_tenure)} months`}
        hint={`Largest extension ${signedMonths(s.max_extension)} · average ${signedMonths(s.avg_extension)}`} />
      <Kpi label="Latest maturity" value={<>{fmtDate(s.latest_maturity_existing)} → {fmtDate(s.latest_maturity)}</>}
        hint={<>
          {s.latest_maturity_ref && <>After relief: {s.latest_maturity_ref}</>}
          {s.latest_maturity_existing_ref && s.latest_maturity_existing_ref !== s.latest_maturity_ref
            && <> (today: {s.latest_maturity_existing_ref})</>}
          {s.latest_maturity_ref && ' · '}{plural(s.maturity_pushed_later, 'loan')} now mature later
        </>} />
      {reliefEmi ? (
        <Kpi label="Monthly EMI collection (relief period)"
          value={<>{inrCompact(s.emi_existing)} → {inrCompact(s.emi_first_instalment)}</>}
          hint={`${pctChange(s.emi_first_instalment)} for ${reliefSpan} (${plural(s.in_relief, 'loan')}), then `
            + (pctChange(s.emi_proposed) === 'no change'
              ? `back to ${inrCompact(s.emi_proposed)} a month`
              : `${inrCompact(s.emi_proposed)} a month (${pctChange(s.emi_proposed)} than today)`)} />
      ) : (
        <Kpi label="Monthly EMI collection" value={<>{inrCompact(s.emi_existing)} → {inrCompact(s.emi_proposed)}</>}
          hint={pctChange(s.emi_proposed).replace(/^n/, 'N')} />
      )}
      <Kpi label="Relief mix" value={<>{n(s.rescheduling)} resch. · {n(s.restructuring)} restr.</>}
        hint={<Box component="span">
          {s.with_moratorium ? `${plural(s.with_moratorium, 'loan')} with a moratorium (max ${n(s.max_moratorium_months)} m)` : 'No moratoriums'}
          {' · '}{s.with_reduced_emi ? `${plural(s.with_reduced_emi, 'loan')} with a reduced-EMI period` : 'no reduced-EMI periods'}
        </Box>} />
    </GridBox>
  );
}
