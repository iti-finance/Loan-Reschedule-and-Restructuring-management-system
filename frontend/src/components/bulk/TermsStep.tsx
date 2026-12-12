import { Alert, Box, MenuItem, Paper, Stack, TextField, Typography, useTheme } from '@mui/material';
import type { BatchParams, MoratoriumEmiBasis, TenureMode } from '../../api/types';
import { inr } from '../../utils/format';

/** The terms as typed; `toParams` turns them into what the API takes (or null while incomplete). */
export interface TermsForm {
  mode: TenureMode | ''; addl: string; emiPct: string; redPct: string; redMonths: string; moraMonths: string;
  moraBasis: MoratoriumEmiBasis;
  /** Reduced EMI for a while: whether a moratorium (moraMonths, no EMI) comes before the reduced EMI. */
  redMora: 'NO' | 'YES';
  /** Reduced EMI for a while: the EMI after it (CUSTOM: emiPct; RECALCULATED: optional addl). */
  redBasis: MoratoriumEmiBasis;
}
export const EMPTY_TERMS: TermsForm = {
  mode: '', addl: '', emiPct: '', redPct: '', redMonths: '', moraMonths: '', moraBasis: 'RECALCULATED', redMora: 'NO',
  redBasis: 'CONTRACTUAL',
};

const INT = /^-?\d+$/;
const POS_INT = /^[1-9]\d*$/;
const PCT = /^\d+(\.\d{1,2})?$/;

export const TERM_MODES: { mode: TenureMode; title: string; text: string }[] = [
  { mode: 'ADDITIONAL_TENURE', title: 'Extend the tenure', text: 'Add the same number of months to every loan. The EMI is recalculated and usually comes down.' },
  { mode: 'PROPOSED_EMI', title: 'Lower the EMI', text: 'Set each loan\'s EMI to a share of its current EMI. The tenure is recalculated to fit.' },
  { mode: 'REDUCED_EMI_PERIOD', title: 'Reduced EMI for a while', text: 'A lower EMI for some months, then back to the current EMI.' },
  { mode: 'MORATORIUM', title: 'Payment holiday (moratorium)', text: 'No EMI for some months. Interest during it follows each scheme\'s policy.' },
];
const BASES: [MoratoriumEmiBasis, string][] = [
  ['RECALCULATED', 'Recalculated (auto)'], ['CONTRACTUAL', 'Same as the current EMI'], ['CUSTOM', 'A % of the current EMI'],
];

/** The same choices after a reduced EMI period; the current EMI comes first as it is the default there. */
const RED_BASES: [MoratoriumEmiBasis, string][] = [
  ['CONTRACTUAL', 'Back to the current EMI'], ['RECALCULATED', 'Recalculated (keeps the maturity)'], ['CUSTOM', 'A % of the current EMI'],
];

export function toParams(f: TermsForm): BatchParams | null {
  if (!f.mode) return null;
  if (f.mode === 'ADDITIONAL_TENURE') return INT.test(f.addl) ? { tenure_mode: f.mode, additional_tenure: Number(f.addl) } : null;
  if (f.mode === 'PROPOSED_EMI') return PCT.test(f.emiPct) && Number(f.emiPct) > 0 ? { tenure_mode: f.mode, proposed_emi_pct: f.emiPct } : null;
  if (f.mode === 'REDUCED_EMI_PERIOD') {
    const mora = f.redMora === 'YES';
    const ok = PCT.test(f.redPct) && Number(f.redPct) > 0 && Number(f.redPct) < 100 && POS_INT.test(f.redMonths)
      && (!mora || POS_INT.test(f.moraMonths))
      && (f.redBasis !== 'CUSTOM' || (PCT.test(f.emiPct) && Number(f.emiPct) > 0))
      && (f.redBasis !== 'RECALCULATED' || f.addl === '' || INT.test(f.addl));
    return ok ? {
      tenure_mode: f.mode, reduced_emi_pct: f.redPct, reduced_emi_months: Number(f.redMonths),
      moratorium_months: mora ? Number(f.moraMonths) : null, emi_after_basis: f.redBasis,
      additional_tenure: f.redBasis === 'RECALCULATED' && f.addl !== '' ? Number(f.addl) : null,
      proposed_emi_pct: f.redBasis === 'CUSTOM' ? f.emiPct : null,
    } : null;
  }
  if (!POS_INT.test(f.moraMonths) || (f.addl !== '' && !INT.test(f.addl))) return null;
  if (f.moraBasis === 'CUSTOM' && !(PCT.test(f.emiPct) && Number(f.emiPct) > 0)) return null;
  return {
    tenure_mode: 'MORATORIUM', moratorium_months: Number(f.moraMonths), moratorium_emi_basis: f.moraBasis,
    additional_tenure: f.moraBasis === 'RECALCULATED' && f.addl !== '' ? Number(f.addl) : null,
    proposed_emi_pct: f.moraBasis === 'CUSTOM' ? f.emiPct : null,
  };
}

const months = (n: number) => `${n} month${Math.abs(n) === 1 ? '' : 's'}`;

/** A few words for the stepper and the summary, e.g. "Moratorium · 3 months". */
export function termsShort(p: BatchParams | null): string | null {
  if (!p) return null;
  switch (p.tenure_mode) {
    case 'ADDITIONAL_TENURE': return `Tenure ${p.additional_tenure! >= 0 ? '+' : ''}${months(p.additional_tenure!)}`;
    case 'PROPOSED_EMI': return `EMI at ${p.proposed_emi_pct}%`;
    case 'REDUCED_EMI_PERIOD': return `${p.moratorium_months ? `Moratorium ${months(p.moratorium_months)}, then ` : ''}${
      p.reduced_emi_pct}% EMI for ${months(p.reduced_emi_months!)}`;
    case 'MORATORIUM': return `Moratorium · ${months(p.moratorium_months!)}`;
    default: return null;
  }
}

/** The EMI after a reduced EMI period, in words. */
function afterReduced(p: BatchParams): string {
  return p.emi_after_basis === 'CUSTOM' ? `an EMI of ${p.proposed_emi_pct}% of the current EMI`
    : p.emi_after_basis === 'RECALCULATED'
      ? `a recalculated EMI${p.additional_tenure ? ` (tenure ${p.additional_tenure > 0 ? '+' : ''}${months(p.additional_tenure)})` : ''}`
      : 'back to the current EMI';
}

/** The terms as one plain sentence fragment, e.g. "a 3-month moratorium, then the EMI recalculated". */
export function termsSentence(p: BatchParams | null): string {
  if (!p) return '';
  switch (p.tenure_mode) {
    case 'ADDITIONAL_TENURE': {
      const n = p.additional_tenure!;
      return n >= 0 ? `the tenure extended by ${months(n)} and the EMI recalculated` : `the tenure shortened by ${months(-n)} and the EMI recalculated`;
    }
    case 'PROPOSED_EMI': return `the EMI set to ${p.proposed_emi_pct}% of the current EMI and the tenure recalculated`;
    case 'REDUCED_EMI_PERIOD': return `${p.moratorium_months ? `a ${p.moratorium_months}-month moratorium, then ` : ''}the EMI at ${
      p.reduced_emi_pct}% of the current EMI for ${months(p.reduced_emi_months!)}, then ${afterReduced(p)}`;
    case 'MORATORIUM': {
      const after = p.moratorium_emi_basis === 'CONTRACTUAL' ? 'the current EMI'
        : p.moratorium_emi_basis === 'CUSTOM' ? `an EMI of ${p.proposed_emi_pct}% of the current EMI`
          : `a recalculated EMI${p.additional_tenure ? ` (tenure ${p.additional_tenure > 0 ? '+' : ''}${months(p.additional_tenure)})` : ''}`;
      return `a ${p.moratorium_months}-month moratorium, then ${after}`;
    }
    default: return '';
  }
}

/** What the terms mean for one illustrative loan; amounts are exact only where they need no interest calculation. */
function example(f: TermsForm, p: BatchParams | null): string | null {
  if (!p) return null;
  const emi = 10000;
  const pct = (s?: string | null) => inr(Math.round((emi * Number(s)) / 100));
  switch (p.tenure_mode) {
    case 'ADDITIONAL_TENURE': {
      const n = p.additional_tenure!;
      return n === 0 ? 'Loans keep their tenure; the EMI is recalculated on the current terms.'
        : `A loan with 24 EMIs left would have ${24 + n}; its EMI ${n > 0 ? 'comes down' : 'goes up'} to fit.`;
    }
    case 'PROPOSED_EMI': return `A loan paying ${inr(emi)} a month would pay ${pct(p.proposed_emi_pct)}; the number of EMIs adjusts to fit.`;
    case 'REDUCED_EMI_PERIOD': return `A loan paying ${inr(emi)} a month would pay ${
      p.moratorium_months ? `nothing for ${months(p.moratorium_months)} (interest added to the loan, per scheme policy), then ` : ''}${
      pct(p.reduced_emi_pct)} for ${months(p.reduced_emi_months!)}, then ${
      p.emi_after_basis === 'CUSTOM' ? `${pct(p.proposed_emi_pct)} a month (more EMIs at the end if needed)`
        : p.emi_after_basis === 'RECALCULATED' ? 'a recalculated EMI that repays by the current maturity'
          : `${inr(emi)} again (more EMIs at the end)`}.`;
    case 'MORATORIUM': {
      const after = f.moraBasis === 'CONTRACTUAL' ? `${inr(emi)} again (more EMIs at the end)`
        : f.moraBasis === 'CUSTOM' ? `${pct(f.emiPct)} a month` : 'a recalculated EMI';
      return `A loan paying ${inr(emi)} a month would pay nothing for ${months(p.moratorium_months!)}, then ${after}.`;
    }
    default: return null;
  }
}

/** A small picture of the EMI pattern a mode produces. The dashed line is the current EMI. */
export function EmiSketch({ mode, active }: { mode: TenureMode; active: boolean }) {
  const t = useTheme();
  const W = 132, H = 44, base = 40, cur = 28;       // `cur` = height of the current EMI
  const n = 14, gap = 2, bw = (W - gap * (n - 1)) / n;
  const heights: number[] = Array.from({ length: n }, (_, i) => {
    if (mode === 'ADDITIONAL_TENURE') return cur * 0.7;
    if (mode === 'PROPOSED_EMI') return i < 11 ? cur * 0.6 : 0;
    if (mode === 'REDUCED_EMI_PERIOD') return i < 4 ? cur * 0.45 : i < 11 ? cur : 0;
    return i < 3 ? 0 : i < 13 ? cur * 1.15 : 0;     // moratorium
  });
  const ink = active ? t.palette.primary.main : t.palette.text.disabled;
  const extra = mode === 'ADDITIONAL_TENURE';       // the added months, lighter
  return (
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} aria-hidden>
      {heights.map((h, i) => {
        const x = i * (bw + gap);
        if (h === 0) {
          return mode === 'MORATORIUM' && i < 3
            ? <rect key={i} x={x} y={base - 2} width={bw} height={2} rx={1} fill={ink} opacity={0.35} /> : null;
        }
        return <rect key={i} x={x} y={base - h} width={bw} height={h} rx={2} fill={ink}
          opacity={extra && i >= 10 ? 0.4 : 0.85} />;
      })}
      <line x1={0} x2={W} y1={base - cur} y2={base - cur} stroke={t.palette.text.secondary} strokeDasharray="3 3" strokeWidth={1} />
      <line x1={0} x2={W} y1={base + 0.5} y2={base + 0.5} stroke={t.palette.divider} strokeWidth={1} />
    </svg>
  );
}

/** Step 3: how every loan's EMI changes. */
export default function TermsStep({ value, onChange }: { value: TermsForm; onChange: (f: TermsForm) => void }) {
  const f = value;
  const set = (k: keyof TermsForm) => (e: React.ChangeEvent<HTMLInputElement>) => onChange({ ...f, [k]: e.target.value.trim() });
  const params = toParams(f);
  const ex = example(f, params);

  return (
    <Stack gap={2}>
      <Paper sx={{ p: 2 }}>
        <Typography variant="subtitle1">How should the EMI change?</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          The same terms apply to every loan. The dashed line in each picture is today's EMI.
        </Typography>
        <Box sx={{ display: 'grid', gap: 1.5, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', lg: 'repeat(4, 1fr)' } }}>
          {TERM_MODES.map((m) => {
            const on = f.mode === m.mode;
            return (
              <Paper key={m.mode} variant="outlined" role="radio" aria-checked={on} tabIndex={0}
                onClick={() => onChange({ ...f, mode: m.mode })}
                onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onChange({ ...f, mode: m.mode }); } }}
                sx={{
                  p: 1.5, cursor: 'pointer', borderWidth: 2, borderColor: on ? 'primary.main' : 'divider',
                  bgcolor: on ? 'action.selected' : undefined, transition: 'border-color .15s, background-color .15s',
                  '&:hover': { borderColor: on ? 'primary.main' : 'text.secondary' },
                  '&:focus-visible': { outline: '2px solid', outlineColor: 'primary.main', outlineOffset: 2 },
                }}>
                <EmiSketch mode={m.mode} active={on} />
                <Typography variant="body1" fontWeight={600} sx={{ mt: 1 }}>{m.title}</Typography>
                <Typography variant="body2" color="text.secondary">{m.text}</Typography>
              </Paper>
            );
          })}
        </Box>
      </Paper>

      {f.mode && (
        <Paper sx={{ p: 2 }}>
          <Typography variant="subtitle1" gutterBottom>{TERM_MODES.find((m) => m.mode === f.mode)?.title}</Typography>
          <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: 'repeat(3, 1fr)' }, alignItems: 'start' }}>
            {f.mode === 'ADDITIONAL_TENURE' && (
              <TextField label="Months to add" value={f.addl} onChange={set('addl')} placeholder="e.g. 12" autoFocus
                error={f.addl !== '' && !INT.test(f.addl)}
                helperText="Each scheme's maximum still applies; loans above it are shown as not eligible" />
            )}
            {f.mode === 'PROPOSED_EMI' && (
              <TextField label="New EMI as % of current EMI" value={f.emiPct} onChange={set('emiPct')} placeholder="e.g. 75" autoFocus
                error={f.emiPct !== '' && !PCT.test(f.emiPct)} helperText="75 = three quarters of each loan's EMI, rounded to the rupee" />
            )}
            {f.mode === 'REDUCED_EMI_PERIOD' && (
              <>
                <Stack direction="row" gap={1.5}>
                  <TextField select label="Moratorium first?" value={f.redMora} sx={{ flex: 1, minWidth: 0 }}
                    onChange={(e) => onChange({ ...f, redMora: e.target.value as TermsForm['redMora'] })}
                    helperText={f.redMora === 'YES' ? 'No EMI first; each scheme must allow a moratorium' : undefined}>
                    <MenuItem value="NO">No</MenuItem>
                    <MenuItem value="YES">Yes</MenuItem>
                  </TextField>
                  {f.redMora === 'YES' && (
                    <TextField label="Months without EMI" value={f.moraMonths} onChange={set('moraMonths')} placeholder="e.g. 3"
                      sx={{ flex: 1, minWidth: 0 }} error={f.moraMonths !== '' && !POS_INT.test(f.moraMonths)} />
                  )}
                </Stack>
                <TextField label={f.redMora === 'YES' ? 'Reduced EMI after moratorium, % of current' : 'Reduced EMI as % of current EMI'}
                  value={f.redPct} onChange={set('redPct')} placeholder="e.g. 50" autoFocus
                  error={f.redPct !== '' && !(PCT.test(f.redPct) && Number(f.redPct) < 100)} helperText="Less than 100" />
                <TextField label={f.redMora === 'YES' ? 'For how many months after the moratorium' : 'For how many months'}
                  value={f.redMonths} onChange={set('redMonths')} placeholder="e.g. 6"
                  error={f.redMonths !== '' && !POS_INT.test(f.redMonths)} />
                <TextField select label="EMI after the reduced period" value={f.redBasis}
                  onChange={(e) => onChange({ ...f, redBasis: e.target.value as MoratoriumEmiBasis })}>
                  {RED_BASES.map(([b, l]) => <MenuItem key={b} value={b}>{l}</MenuItem>)}
                </TextField>
                {f.redBasis === 'RECALCULATED' && (
                  <TextField label="Extra months at the end (optional)" value={f.addl} onChange={set('addl')} placeholder="blank = 0"
                    error={f.addl !== '' && !INT.test(f.addl)} />
                )}
                {f.redBasis === 'CUSTOM' && (
                  <TextField label="EMI after, as % of current EMI" value={f.emiPct} onChange={set('emiPct')} placeholder="e.g. 110"
                    error={f.emiPct !== '' && !PCT.test(f.emiPct)} />
                )}
              </>
            )}
            {f.mode === 'MORATORIUM' && (
              <>
                <TextField label="Months without EMI" value={f.moraMonths} onChange={set('moraMonths')} placeholder="e.g. 3" autoFocus
                  error={f.moraMonths !== '' && !POS_INT.test(f.moraMonths)} />
                <TextField select label="EMI after the moratorium" value={f.moraBasis}
                  onChange={(e) => onChange({ ...f, moraBasis: e.target.value as MoratoriumEmiBasis })}>
                  {BASES.map(([b, l]) => <MenuItem key={b} value={b}>{l}</MenuItem>)}
                </TextField>
                {f.moraBasis === 'RECALCULATED' && (
                  <TextField label="Extra months after (optional)" value={f.addl} onChange={set('addl')} placeholder="blank = 0"
                    error={f.addl !== '' && !INT.test(f.addl)} />
                )}
                {f.moraBasis === 'CUSTOM' && (
                  <TextField label="EMI after, as % of current EMI" value={f.emiPct} onChange={set('emiPct')} placeholder="e.g. 110"
                    error={f.emiPct !== '' && !PCT.test(f.emiPct)} />
                )}
              </>
            )}
          </Box>
          {ex
            ? <Alert severity="success" icon={false} sx={{ mt: 2 }}><b>For example:</b> {ex}</Alert>
            : <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>Fill in the values above to see an example.</Typography>}
        </Paper>
      )}
    </Stack>
  );
}
