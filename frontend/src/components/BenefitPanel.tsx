import { Alert, Box, Paper, Typography } from '@mui/material';
import type { Benefit, Comparison } from '../api/types';
import { useChartColors } from '../chartColors';
import { inr, toNumber } from '../utils/format';

type Good = boolean | null | undefined;

/** KPI tile. State values are plain; `good` colours a change (green better / orange costlier) with a left accent. */
function Tile({ label, value, note, good }: { label: string; value: string; note?: string; good?: Good }) {
  const { benefit, cost } = useChartColors();
  const color = good === true ? benefit : good === false ? cost : undefined;
  return (
    <Paper sx={{ px: 1.25, py: 1.25, borderLeft: color ? `3px solid ${color}` : undefined, minWidth: 0, height: '100%' }}>
      <Typography variant="caption" color="text.secondary" noWrap component="div" title={label} sx={{ lineHeight: 1.4 }}>
        {label}
      </Typography>
      <Typography variant="subtitle1" fontWeight={600} noWrap sx={{ color, lineHeight: 1.3, fontVariantNumeric: 'tabular-nums' }}>
        {value}
      </Typography>
      {note && <Typography variant="caption" color="text.secondary" component="div" sx={{ lineHeight: 1.3 }}>{note}</Typography>}
    </Paper>
  );
}

/** One labelled row of exactly four columns, so every row's tiles line up. Empty slots keep the grid. */
function Row({ title, tiles }: { title: string; tiles: (JSX.Element | null)[] }) {
  return (
    <Box>
      <Typography variant="caption" fontWeight={600} color="text.secondary" component="div" sx={{ mb: 0.5, px: 0.25 }}>{title}</Typography>
      <Box sx={{ display: 'grid', gap: 1, gridTemplateColumns: { xs: '1fr 1fr', md: 'repeat(4, minmax(0, 1fr))' } }}>
        {tiles.map((t, i) => t ?? <Box key={`empty-${i}`} sx={{ display: { xs: 'none', md: 'block' } }} />)}
      </Box>
    </Box>
  );
}

/** +₹2,15,345.28 / −₹1,000.00 / No change */
const signed = (n: number) => (n === 0 ? 'No change' : `${n > 0 ? '+' : '−'}${inr(Math.abs(n), 2)}`);
const pctOf = (n: number, base: number) => (base ? `${n > 0 ? '+' : '−'}${Math.abs((n / base) * 100).toFixed(1)}%` : undefined);
/** Good when a cost goes down. */
const costGood = (n: number): Good => (n < 0 ? true : n > 0 ? false : null);

/** Borrower Benefit Dashboard. Values and conclusions come from the backend; the UI only lays them out and colours them. */
export default function BenefitPanel({ benefit, comparison }: { benefit: Benefit; comparison: Comparison }) {
  const cur = toNumber(benefit.current_emi);
  const prop = toNumber(benefit.proposed_emi);
  const saving = toNumber(benefit.monthly_saving);
  const after = benefit.emi_after_period;
  const k = benefit.reduced_emi_months || 0;
  const mora = Boolean(benefit.moratorium_months);  // moratorium: no EMI for the first k instalments
  const pre = benefit.pre_moratorium_months || 0;   // a moratorium ahead of the reduced EMI period
  const exInt = toNumber(benefit.existing_future_interest);
  const addInt = toNumber(benefit.proposed_future_interest) - exInt;
  const exRep = toNumber(benefit.existing_future_repayment);
  const addRep = toNumber(comparison.total_repayment_difference);
  const capitalised = toNumber(comparison.overdue_capitalised);
  const tenure = comparison.metrics.find((m) => m.metric === 'remaining_tenure');
  const addTen = benefit.additional_repayment_period;
  const nearTerm = benefit.near_term_relief != null ? toNumber(benefit.near_term_relief) : null;
  const severity = comparison.verdict_code === 'RELIEF_WITHOUT_HIGHER_TOTAL_COST' ? 'success'
    : comparison.verdict_code.startsWith('RELIEF') ? 'warning' : comparison.verdict_code === 'NO_RELIEF_HIGHER_COST' ? 'error' : 'info';

  const reliefNote = saving > 0 ? `${benefit.emi_reduction_pct}% lower · ${inr(saving, 2)} less per instalment` : undefined;
  const emiTiles = [
    <Tile key="cur" label="Current EMI" value={inr(cur, 2)} />,
    pre > 0 && after != null
      ? <Tile key="pre" label={`Moratorium EMI (${pre} month${pre === 1 ? '' : 's'})`} value={inr(0, 2)} good={true} />
      : null,
    <Tile key="prop" label={mora ? `Moratorium EMI (${k} months)` : after ? `Reduced EMI (${k} months)` : 'Proposed EMI'}
      value={inr(prop, 2)} note={reliefNote} good={prop < cur ? true : prop > cur ? false : null} />,
    after != null
      ? <Tile key="after" label={mora ? 'EMI after moratorium' : 'EMI after reduced period'} value={inr(after, 2)}
          good={toNumber(after) < cur ? true : toNumber(after) > cur ? false : null} />
      : null,
    nearTerm != null
      ? <Tile key="near" label="Near-term cash-flow relief" value={inr(nearTerm, 2)} good={true}
          note={[capitalised > 0 && `${inr(capitalised, 2)} overdue`, after != null && pre > 0 && `${pre} × ${inr(cur, 2)} EMI`,
            after != null && saving > 0 && `${k} × ${inr(saving, 2)} EMI`]
            .filter(Boolean).join(' + ') || undefined} />
      : null,
  ];

  return (
    <Box>
      <Box sx={{ display: 'grid', gap: 1.5 }}>
        <Row title="EMI relief" tiles={emiTiles} />
        <Row title="Interest" tiles={[
          <Tile key="e" label="Existing future interest" value={inr(exInt, 2)} />,
          <Tile key="p" label="Proposed future interest" value={inr(benefit.proposed_future_interest, 2)} />,
          <Tile key="d" label="Interest change" value={signed(addInt)} note={pctOf(addInt, exInt)} good={costGood(addInt)} />,
          null,
        ]} />
        <Row title="Total repayment" tiles={[
          <Tile key="e" label="Existing future repayment" value={inr(exRep, 2)} />,
          <Tile key="p" label="Proposed future repayment" value={inr(benefit.proposed_future_repayment, 2)} />,
          <Tile key="d" label="Repayment change" value={signed(addRep)} note={pctOf(addRep, exRep)} good={costGood(addRep)} />,
          null,
        ]} />
        <Row title="Tenure" tiles={[
          <Tile key="e" label="Existing remaining instalments" value={tenure?.existing ?? '-'} />,
          <Tile key="p" label="Proposed remaining instalments" value={tenure?.proposed ?? '-'} />,
          <Tile key="d" label="Additional period" value={addTen ? `${addTen > 0 ? '+' : '−'}${Math.abs(addTen)} months` : 'No change'}
            good={costGood(addTen)} />,
          null,
        ]} />
      </Box>

      <Alert severity={severity} sx={{ mt: 2 }}>
        <Typography variant="subtitle2">
          Overall financial impact{benefit.headline && <>: {benefit.headline}</>}
        </Typography>
        {benefit.takeaways?.length ? (
          <Box component="dl" sx={{ m: 0, mt: 0.75, display: 'grid', gridTemplateColumns: { sm: 'max-content 1fr' }, columnGap: 2, rowGap: 0.5 }}>
            {benefit.takeaways.map((t) => (
              <Box key={t.label} sx={{ display: 'contents' }}>
                <Typography component="dt" variant="body2" fontWeight={600}>{t.label}</Typography>
                <Typography component="dd" variant="body2" sx={{ m: 0 }}>{t.text}</Typography>
              </Box>
            ))}
          </Box>
        ) : (
          // Proposals saved before takeaways existed: the original verdict and conclusions.
          <>
            <Typography variant="body2">{benefit.conclusions.overall}</Typography>
            <Box component="ul" sx={{ m: 0, mt: 1, pl: 2.5 }}>
              <li><Typography variant="body2">Monthly affordability: {benefit.conclusions.monthly_affordability}</Typography></li>
              <li><Typography variant="body2">Total interest: {benefit.conclusions.total_interest}</Typography></li>
              <li><Typography variant="body2">Repayment period: {benefit.conclusions.repayment_period}</Typography></li>
            </Box>
          </>
        )}
      </Alert>
    </Box>
  );
}
