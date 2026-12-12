import {
  Alert, Box, Button, Chip, Collapse, InputAdornment, LinearProgress, MenuItem, Paper, Stack, Tab, Table, TableBody, TableCell, TableHead,
  TableRow, Tabs, TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography,
} from '@mui/material';
import SaveIcon from '@mui/icons-material/Save';
import PdfIcon from '@mui/icons-material/PictureAsPdf';
import XlsIcon from '@mui/icons-material/GridOn';
import ExpandLessIcon from '@mui/icons-material/ExpandLess';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import ErrorIcon from '@mui/icons-material/Error';
import type { AxiosError } from 'axios';
import { ReactNode, useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { api, downloadPost, errorMessage } from '../api/client';
import type {
  ActiveVersion, Comparison, Loan, MetricDelta, MoratoriumEmiBasis, PreviewResponse, ProposalParams, Scenario, SchemeResult, TenureMode,
} from '../api/types';
import BenefitPanel from '../components/BenefitPanel';
import { ErrorAlert, PageHeader } from '../components/common';
import ScheduleView, { NamedSchedule, reliefPeriod } from '../components/ScheduleView';
import { alpha, Theme } from '@mui/material/styles';
import TuneIcon from '@mui/icons-material/Tune';
import { useChartColors } from '../chartColors';
import { fmtDate, groupIndian, inr, ungroup } from '../utils/format';

type Kind = 'rescheduling' | 'restructuring';

interface Params {
  versionId: number | ''; mode: TenureMode | ''; emi: string; addl: string;
  redEmi: string; redMonths: string; moraMonths: string;
  /** Moratorium: how the EMI after it is set; moraEmi is the EMI entered for CUSTOM. */
  moraBasis: MoratoriumEmiBasis; moraEmi: string;
  /** Reduced EMI period: whether a moratorium (moraMonths, no EMI) comes before the reduced EMI. */
  redMora: 'NO' | 'YES';
  /** Reduced EMI period: how the EMI after it is set; redAfterEmi is the EMI entered for CUSTOM
   * (RECALCULATED takes optional additional months in addl). */
  redBasis: MoratoriumEmiBasis; redAfterEmi: string;
}

/** Nothing is pre-filled: every field starts empty and shows a watermark (placeholder). The EMI after a
 * moratorium defaults to the automatic (recalculated) one; after a reduced EMI period, to the current EMI. */
const DEFAULT: Params = {
  versionId: '', mode: '', emi: '', addl: '', redEmi: '', redMonths: '', moraMonths: '',
  moraBasis: 'RECALCULATED', moraEmi: '', redMora: 'NO', redBasis: 'CONTRACTUAL', redAfterEmi: '',
};

/** How the EMI after a moratorium is set (descriptions: basisDesc in ParamPanel). */
const MORA_BASES: [MoratoriumEmiBasis, string][] = [
  ['RECALCULATED', 'Recalculated (auto)'],
  ['CONTRACTUAL', 'Contractual EMI'],
  ['CUSTOM', 'Custom EMI'],
];

/** Shows the label above the box so the placeholder (watermark) is visible while empty. */
const SHRINK = { InputLabelProps: { shrink: true } };

/** Select that shows a grey watermark while nothing is chosen. */
const watermark = (text: string, label: (v: unknown) => ReactNode) => ({
  displayEmpty: true,
  renderValue: (sel: unknown) => (sel === '' ? <Typography color="text.secondary">{text}</Typography> : label(sel)),
});

/** An empty field the user still has to fill: primary-coloured outline and a light tint so it stands out. */
const NEEDED = {
  '& .MuiOutlinedInput-root': {
    bgcolor: (t: Theme) => alpha(t.palette.primary.main, 0.05),
    '& fieldset': { borderColor: 'primary.main', borderWidth: 2 },
  },
  '& .MuiInputLabel-root': { color: 'primary.main', fontWeight: 600 },
  '& .MuiFormHelperText-root': { color: 'primary.main' },
};

// "Additional tenure" is no longer offered here (still accepted by the API, and used by bulk simulation)
const MODES: [TenureMode, string][] = [
  ['PROPOSED_EMI', 'Proposed EMI (whole loan)'],
  ['REDUCED_EMI_PERIOD', 'Reduced EMI for a period'],
  ['MORATORIUM', 'Moratorium'],
];

/** Scheme policy wording for the interest accrued during a moratorium. */
const MORA_INTEREST: Record<string, string> = { CAPITALISE: 'Capitalised – added to the loan outstanding' };

const AMOUNT = /^\d+(\.\d{1,2})?$/;

/** An input the engine refused: which panel, which field (engine name, e.g. reduced_emi) and its minimum if known. */
interface FieldError { scheme: Kind; field: string; minimum: string | null }

/** Props that mark a box as refused by the calculation: red outline and a red exclamation icon inside it. */
const refusedProps = (on: boolean) => (on ? {
  error: true,
  InputProps: { endAdornment: <InputAdornment position="end"><ErrorIcon color="error" /></InputAdornment> },
} : {});

function toApi(p: Params): ProposalParams | null {
  if (!p.versionId || !p.mode) return null;
  if (p.mode === 'PROPOSED_EMI' && !AMOUNT.test(p.emi)) return null;
  if (p.mode === 'ADDITIONAL_TENURE' && !/^-?\d+$/.test(p.addl)) return null;
  if (p.mode === 'REDUCED_EMI_PERIOD' && (!AMOUNT.test(p.redEmi) || Number(p.redEmi) <= 0 || !/^[1-9]\d*$/.test(p.redMonths))) return null;
  // reduced EMI period with a moratorium first: its months are needed
  const redMora = p.mode === 'REDUCED_EMI_PERIOD' && p.redMora === 'YES';
  if (redMora && !/^[1-9]\d*$/.test(p.moraMonths)) return null;
  // reduced EMI period: the EMI after it (CUSTOM needs the amount; RECALCULATED takes optional months)
  const red = p.mode === 'REDUCED_EMI_PERIOD';
  if (red && p.redBasis === 'CUSTOM' && (!AMOUNT.test(p.redAfterEmi) || Number(p.redAfterEmi) <= 0)) return null;
  if (red && p.redBasis === 'RECALCULATED' && !/^(-?\d+)?$/.test(p.addl)) return null;
  // moratorium: months without EMI, plus optional additional months after it (blank = 0)
  if (p.mode === 'MORATORIUM' && (!/^[1-9]\d*$/.test(p.moraMonths) || !/^(-?\d+)?$/.test(p.addl))) return null;
  if (p.mode === 'MORATORIUM' && p.moraBasis === 'CUSTOM' && (!AMOUNT.test(p.moraEmi) || Number(p.moraEmi) <= 0)) return null;
  const stepped = p.mode === 'REDUCED_EMI_PERIOD';
  const mora = p.mode === 'MORATORIUM';
  // additional months after a moratorium apply only to the recalculated EMI (a fixed EMI sets the tenure)
  const optionalAddl = ((mora && p.moraBasis === 'RECALCULATED') || (red && p.redBasis === 'RECALCULATED')) && p.addl !== '';
  return {
    tenure_mode: p.mode,
    proposed_emi: p.mode === 'PROPOSED_EMI' ? p.emi : mora && p.moraBasis === 'CUSTOM' ? p.moraEmi
      : red && p.redBasis === 'CUSTOM' ? p.redAfterEmi : null,
    moratorium_emi_basis: mora ? p.moraBasis : null,
    emi_after_basis: red ? p.redBasis : null,
    additional_tenure: p.mode === 'ADDITIONAL_TENURE' || optionalAddl ? Number(p.addl) : null,
    moratorium_months: mora || redMora ? Number(p.moraMonths) : null,
    proposed_maturity_date: null,
    reduced_emi: stepped ? p.redEmi : null,
    reduced_emi_months: stepped ? Number(p.redMonths) : null,
  };
}

const MODE_HINT: Partial<Record<TenureMode, string>> = {
  PROPOSED_EMI: 'User enters the affordable EMI. System calculates the revised tenure.',
  REDUCED_EMI_PERIOD: 'Lower EMI for the first few instalments, then the EMI set by the calculation basis below',
  MORATORIUM: 'No EMI for a specified period. Interest treatment must follow scheme policy.',
};

function ParamPanel({ title, kind, versions, value, onChange, currentEmi, loanPos, loanEmisPending, wide = false, fieldError }: {
  title: string; kind: Kind; versions: ActiveVersion[]; value: Params; onChange: (p: Params) => void; currentEmi: string;
  /** An input of this panel the calculation refused (from the engine), to flag that box. */
  fieldError?: FieldError | null;
  /** This loan's POS incl. overdue principal, and future EMIs: compared with the scheme's minimums. */
  loanPos: number; loanEmisPending: number;
  /** Only this panel is shown (full width): related fields sit side by side. */
  wide?: boolean;
}) {
  const list = versions.filter((v) => v.scheme_type === kind.toUpperCase());
  const v = list.find((x) => x.id === value.versionId);
  const cfg = v?.config;
  const redMonthsErr = value.redMonths !== '' && !/^[1-9]\d*$/.test(value.redMonths);
  const redEmiErr = value.redEmi !== '' && (!AMOUNT.test(value.redEmi) || Number(value.redEmi) <= 0);
  const moraMonthsErr = value.moraMonths !== '' && !/^[1-9]\d*$/.test(value.moraMonths);
  const redMora = value.mode === 'REDUCED_EMI_PERIOD' && value.redMora === 'YES';
  // The calculation refused this field (e.g. a reduced EMI that does not cover the interest).
  const refused = (field: string) => fieldError?.field === field;
  const minNote = fieldError?.minimum ? `Too low: must be at least ${inr(fieldError.minimum, 2)} to cover the interest` : null;
  const moraAddlErr = value.mode === 'MORATORIUM' && !/^(-?\d+)?$/.test(value.addl);
  const moraEmiErr = value.moraEmi !== '' && (!AMOUNT.test(value.moraEmi) || Number(value.moraEmi) <= 0);
  /** One-line description of each basis, shown in the dropdown options and under the field. */
  const basisDesc = (b: MoratoriumEmiBasis) => b === 'RECALCULATED'
    ? 'EMI recalculated to repay over the same number of EMIs as today'
    : b === 'CONTRACTUAL' ? `Keeps the current ${inr(currentEmi)} EMI; tenure extends`
      : 'Enter the EMI after the moratorium; tenure extends';
  /** The same choices for the EMI after a reduced EMI period. */
  const redBasisDesc = (b: MoratoriumEmiBasis) => b === 'RECALCULATED'
    ? `EMI recalculated to repay by the current maturity${redMora ? ' (plus the moratorium months)' : ''}`
    : b === 'CONTRACTUAL' ? `Back to the current ${inr(currentEmi)} EMI; tenure extends`
      : 'Enter the EMI after the reduced period; tenure extends';
  const redAddlErr = value.mode === 'REDUCED_EMI_PERIOD' && !/^(-?\d+)?$/.test(value.addl);
  const redAfterEmiErr = value.redAfterEmi !== '' && (!AMOUNT.test(value.redAfterEmi) || Number(value.redAfterEmi) <= 0);
  const thenText = value.redBasis === 'RECALCULATED' ? 'Then a recalculated EMI'
    : value.redBasis === 'CUSTOM' ? `Then ${value.redAfterEmi && !redAfterEmiErr ? inr(value.redAfterEmi) : 'the EMI entered'} until repaid`
      : `Then back to ${inr(currentEmi)} until repaid`;
  const unused = !value.versionId;
  // The scheme's minimums next to this loan's own figures (the engine enforces them; this shows why up front).
  const minimums = [
    cfg?.min_pos != null && { label: `Minimum POS (incl. OD) ${inr(cfg.min_pos)}`, loan: inr(loanPos), ok: loanPos >= Number(cfg.min_pos) },
    cfg?.min_emis_pending != null && { label: `Minimum EMIs pending ${cfg.min_emis_pending}`, loan: String(loanEmisPending), ok: loanEmisPending >= cfg.min_emis_pending },
  ].filter(Boolean) as { label: string; loan: string; ok: boolean }[];
  // Example amounts based on this loan, so the watermark is realistic (e.g. 70% of the current EMI).
  const eg = (share: number) => `e.g. ${Math.max(1, Math.round(Number(currentEmi) * share / 100) * 100).toLocaleString('en-IN')}`;
  // Fields that sit in one row when the panel is full width, and stack otherwise.
  const pair = wide ? { xs: 'column', md: 'row' } as const : 'column' as const;
  // The third moratorium field (depends on how the EMI after it is set).
  const moraThirdSx = { flex: 1, minWidth: 0 };
  const moraThird = value.moraBasis === 'RECALCULATED' ? (
    <Tooltip arrow placement="top-start" title="Optional. Months added after the moratorium to lower the EMI. Blank = the same number of EMIs as today, starting after the moratorium.">
      <TextField label="Additional months after" value={value.addl} error={moraAddlErr} sx={moraThirdSx}
        placeholder="Optional – blank = 0" {...SHRINK}
        onChange={(e) => onChange({ ...value, addl: e.target.value.trim() })}
        helperText={moraAddlErr ? 'Enter whole months, e.g. 6'
          : cfg?.max_additional_tenure != null ? `Scheme maximum (incl. moratorium): ${cfg.max_additional_tenure} months` : 'No maximum configured'} />
    </Tooltip>
  ) : value.moraBasis === 'CONTRACTUAL' ? null   // nothing to enter: the amount is in the outcome below
  : (
    <Tooltip arrow placement="top-start" title="EMI the borrower pays from the first instalment after the moratorium. It must exceed the monthly interest on the capitalised outstanding; the tenure extends until the loan is repaid.">
      <TextField label="Post-moratorium EMI amount (₹)" value={groupIndian(value.moraEmi)} error={moraEmiErr} sx={moraThirdSx}
        placeholder={eg(1)} {...SHRINK} {...refusedProps(moraEmiErr || refused('proposed_emi'))}
        onChange={(e) => onChange({ ...value, moraEmi: ungroup(e.target.value) })}
        helperText={moraEmiErr ? 'Enter an amount in ₹, e.g. 20000' : `Current EMI: ${inr(currentEmi)}`} />
    </Tooltip>
  );
  // In a side-by-side comparison a panel with no scheme is left out: shown muted until a scheme is picked.
  const muted = unused && !wide;
  return (
    <Paper sx={{
      p: 2, transition: 'opacity .15s',      ...(muted ? { opacity: 0.75, borderStyle: 'dashed', bgcolor: 'transparent' } : {}),
    }} variant={muted ? 'outlined' : 'elevation'}>
      <Typography variant="subtitle1" gutterBottom>{title}</Typography>
      {wide && (unused || !value.mode) && list.length > 0 && (
        <Alert severity="info" sx={{ mb: 2 }}>
          <b>Start here:</b> {unused ? 'pick a scheme, then choose how to calculate.' : 'now choose how to calculate.'} Results appear below as soon as both are set.
        </Alert>
      )}
      <Stack gap={2}>
        <Stack direction={pair} gap={2} sx={{ '& > *': { flex: 1, minWidth: 0 } }}>
        <TextField select label="Scheme (active version)" value={value.versionId}
          error={list.length === 0} sx={wide && unused && list.length > 0 ? NEEDED : undefined}
          SelectProps={watermark(`Select a ${kind} scheme`, (sel) => {
            const x = list.find((y) => y.id === sel);
            return x ? `${x.scheme_name} v${x.version_no}` : '';
          })}
          {...SHRINK}
          helperText={list.length === 0 ? `No active ${kind} scheme. Ask an admin to create and activate one under Scheme configuration.`
            : unused ? (wide ? `Pick a ${kind} scheme to simulate` : 'Not used – pick a scheme to include it in the comparison')
              : minimums.length ? <>{minimums.map((m) => (
                <Box component="span" key={m.label} sx={{ color: m.ok ? 'success.main' : 'error.main', display: 'block' }}>
                  {m.ok ? '✓' : '✗'} {m.label}: this loan {m.loan}
                </Box>))}</> : undefined}
          onChange={(e) => onChange({ ...value, versionId: e.target.value === '' ? '' : Number(e.target.value) })}>
          <MenuItem value=""><em>Not used</em></MenuItem>
          {list.map((x) => (
            <MenuItem key={x.id} value={x.id} disabled={!x.currently_valid}>
              {x.scheme_name} v{x.version_no}{x.currently_valid ? '' : ' (outside validity)'}
            </MenuItem>
          ))}
        </TextField>
        <TextField select label="Calculate using" value={value.mode}
          helperText={value.mode ? MODE_HINT[value.mode] : (wide || !unused) ? 'Choose how the new EMI / tenure is worked out' : undefined}
          sx={!value.mode && (wide || !unused) ? NEEDED : undefined}
          SelectProps={watermark('Select how to calculate', (sel) => MODES.find(([m]) => m === sel)?.[1] || '')}
          {...SHRINK}
          onChange={(e) => onChange({ ...value, mode: e.target.value as TenureMode | '' })}>
          {MODES.map(([m, l]) => <MenuItem key={m} value={m}>{l}</MenuItem>)}
        </TextField>
        </Stack>
        {value.mode === 'REDUCED_EMI_PERIOD' && (
          <>
            {cfg && !cfg.allow_reduced_emi && (
              <Alert severity="warning" sx={{ py: 0 }}>
                This scheme does not allow a reduced EMI period. Enable it in Scheme configuration (new version) to save such a proposal.
              </Alert>
            )}
            {redMora && cfg && !cfg.allow_moratorium && (
              <Alert severity="warning" sx={{ py: 0 }}>
                This scheme does not allow a moratorium. Enable it in Scheme configuration (new version) to save such a proposal.
              </Alert>
            )}
            {/* EMI calculation basis first, right under "Calculate using"; its own field (if any) beside it */}
            <Stack direction="row" gap={1.5} alignItems="flex-start">
              <TextField select label="EMI calculation basis (after the reduced period)" value={value.redBasis}
                sx={{ flex: 1, minWidth: 0 }} {...SHRINK} helperText={redBasisDesc(value.redBasis)}
                SelectProps={{ renderValue: (sel) => MORA_BASES.find(([b]) => b === sel)?.[1] }}
                onChange={(e) => onChange({ ...value, redBasis: e.target.value as MoratoriumEmiBasis })}>
                {MORA_BASES.map(([b, l]) => (
                  <MenuItem key={b} value={b} sx={{ display: 'block', py: 1 }}>
                    <Typography variant="body2">{l}</Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ whiteSpace: 'normal' }}>{redBasisDesc(b)}</Typography>
                  </MenuItem>
                ))}
              </TextField>
              {value.redBasis === 'RECALCULATED' ? (
                <Tooltip arrow placement="top-start" title="Optional. Months added at the end to lower the EMI after the reduced period. Blank = the loan ends on its current maturity (plus any moratorium months).">
                  <TextField label="Additional months" value={value.addl} sx={{ flex: 1, minWidth: 0 }}
                    placeholder="Optional – blank = 0" {...SHRINK} {...refusedProps(redAddlErr || refused('additional_tenure'))}
                    onChange={(e) => onChange({ ...value, addl: e.target.value.trim() })}
                    helperText={redAddlErr ? 'Enter whole months, e.g. 6'
                      : refused('additional_tenure') ? 'Too few EMIs left after the reduced period – add months'
                      : cfg?.max_additional_tenure != null ? `Scheme maximum (incl. moratorium): ${cfg.max_additional_tenure} months` : 'No maximum configured'} />
                </Tooltip>
              ) : value.redBasis === 'CUSTOM' ? (
                <Tooltip arrow placement="top-start" title="EMI the borrower pays from the first instalment after the reduced period. It must exceed the monthly interest; the tenure extends until the loan is repaid.">
                  <TextField label="EMI after the reduced period (₹)" value={groupIndian(value.redAfterEmi)} sx={{ flex: 1, minWidth: 0 }}
                    placeholder={eg(1)} {...SHRINK} {...refusedProps(redAfterEmiErr || refused('proposed_emi'))}
                    onChange={(e) => onChange({ ...value, redAfterEmi: ungroup(e.target.value) })}
                    helperText={redAfterEmiErr ? 'Enter an amount in ₹, e.g. 20000'
                      : refused('proposed_emi') && minNote ? minNote : `Current EMI: ${inr(currentEmi)}`} />
                </Tooltip>
              ) : <Box sx={{ flex: 1 }} />}
            </Stack>
            <Stack direction="row" gap={1.5} alignItems="flex-start">
              <TextField select label="Moratorium" value={value.redMora} sx={{ flex: 1, minWidth: 0 }} {...SHRINK}
                helperText={redMora
                  ? `No EMI first; interest ${(MORA_INTEREST[cfg?.moratorium_interest || 'CAPITALISE'] || '').toLowerCase()}`
                  : 'No moratorium – the reduced EMI starts from the next due date'}
                onChange={(e) => onChange({ ...value, redMora: e.target.value as Params['redMora'] })}>
                <MenuItem value="NO">No</MenuItem>
                <MenuItem value="YES">Yes</MenuItem>
              </TextField>
              {redMora ? (
                <Tooltip arrow placement="top-start" title="Number of instalments, starting from the next due date, with no EMI. The reduced EMI period starts after this.">
                  <TextField label="Moratorium period (months)" value={value.moraMonths} error={moraMonthsErr} sx={{ flex: 1, minWidth: 0 }}
                    placeholder="e.g. 3" {...SHRINK}
                    onChange={(e) => onChange({ ...value, moraMonths: e.target.value.trim() })}
                    helperText={moraMonthsErr ? 'Enter whole months, e.g. 3 or 6'
                      : cfg?.max_moratorium_months != null ? `Scheme maximum: ${cfg.max_moratorium_months} months` : 'No maximum configured'} />
                </Tooltip>
              ) : <Box sx={{ flex: 1 }} />}
            </Stack>
            <Stack direction="row" gap={1.5} alignItems="flex-start">
            <Tooltip arrow placement="top-start" title={`Number of instalments at the reduced EMI, starting ${redMora ? 'right after the moratorium' : 'from the next due date'}. The EMI after this follows the EMI calculation basis above.`}>
              <TextField label={redMora ? 'Reduced EMI period after moratorium (months)' : 'Reduced EMI period (months)'}
                value={value.redMonths} error={redMonthsErr} sx={{ flex: 1, minWidth: 0 }}
                placeholder="e.g. 3" {...SHRINK} {...refusedProps(redMonthsErr || refused('reduced_emi_months'))}
                onChange={(e) => onChange({ ...value, redMonths: e.target.value.trim() })}
                helperText={redMonthsErr ? 'Enter whole months, e.g. 3 or 6'
                  : cfg?.max_reduced_emi_months != null ? `Scheme maximum: ${cfg.max_reduced_emi_months} months` : 'No maximum configured'} />
            </Tooltip>
            <Tooltip arrow placement="top-start" title="EMI the borrower pays during the reduced period. It must at least cover the monthly interest; otherwise the outstanding would grow and the simulation is refused.">
              <TextField label={redMora ? 'Reduced EMI after moratorium (₹)' : 'Reduced EMI (₹)'} value={groupIndian(value.redEmi)} error={redEmiErr} sx={{ flex: 1, minWidth: 0 }}
                placeholder={eg(0.5)} {...SHRINK} {...refusedProps(redEmiErr || refused('reduced_emi'))}
                onChange={(e) => onChange({ ...value, redEmi: ungroup(e.target.value) })}
                helperText={redEmiErr ? 'Enter an amount in ₹, e.g. 2000'
                  : refused('reduced_emi') && minNote ? minNote
                  : `${cfg?.min_reduced_emi ? `Scheme minimum: ${inr(cfg.min_reduced_emi)}. ` : ''}${thenText}`} />
            </Tooltip>
            </Stack>
          </>
        )}
        {value.mode === 'MORATORIUM' && (
          <>
            {cfg && !cfg.allow_moratorium && (
              <Alert severity="warning" sx={{ py: 0 }}>
                This scheme does not allow a moratorium. Enable it in Scheme configuration (new version) to save such a proposal.
              </Alert>
            )}
            {/* scheme rule for the moratorium, grouped with the scheme choice and never covered by a dropdown */}
            {cfg && (
              <Alert severity="info" variant="outlined" sx={{ py: 0, '& .MuiAlert-message': { py: 0.75 } }}>
                Interest during the moratorium (scheme policy): {MORA_INTEREST[cfg.moratorium_interest || 'CAPITALISE']}
              </Alert>
            )}
            {/* EMI calculation basis first, right under "Calculate using"; its own field (if any) beside it */}
            <Stack direction="row" gap={1.5} alignItems="flex-start">
              <TextField select label="EMI calculation basis" value={value.moraBasis} sx={{ flex: 1, minWidth: 0 }} {...SHRINK}
                helperText={basisDesc(value.moraBasis)}
                SelectProps={{ renderValue: (sel) => MORA_BASES.find(([b]) => b === sel)?.[1] }}
                onChange={(e) => onChange({ ...value, moraBasis: e.target.value as MoratoriumEmiBasis })}>
                {MORA_BASES.map(([b, l]) => (
                  <MenuItem key={b} value={b} sx={{ display: 'block', py: 1 }}>
                    <Typography variant="body2">{l}</Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ whiteSpace: 'normal' }}>{basisDesc(b)}</Typography>
                  </MenuItem>
                ))}
              </TextField>
              {moraThird ?? <Box sx={{ flex: 1 }} />}
            </Stack>
            <Stack direction="row" gap={1.5} alignItems="flex-start">
              <Tooltip arrow placement="top-start" title="Number of instalments, starting from the next due date, with no EMI. The remaining EMIs start after this.">
                <TextField label="Moratorium period (months)" value={value.moraMonths} error={moraMonthsErr} sx={{ flex: 1, minWidth: 0 }}
                  placeholder="e.g. 3" {...SHRINK}
                  onChange={(e) => onChange({ ...value, moraMonths: e.target.value.trim() })}
                  helperText={moraMonthsErr ? 'Enter whole months, e.g. 3 or 6'
                    : cfg?.max_moratorium_months != null ? `Scheme maximum: ${cfg.max_moratorium_months} months` : 'No maximum configured'} />
              </Tooltip>
              <Box sx={{ flex: 1 }} />
            </Stack>
          </>
        )}
        {value.mode === 'PROPOSED_EMI' && (
          <TextField label="Proposed EMI (₹)" value={groupIndian(value.emi)} onChange={(e) => onChange({ ...value, emi: ungroup(e.target.value) })}
            placeholder={eg(0.7)} {...SHRINK} {...refusedProps(refused('proposed_emi') || refused('emi'))}
            helperText={`Current EMI: ${inr(currentEmi)}. The last instalment may be smaller.`} />
        )}
      </Stack>
    </Paper>
  );
}

function Cell({ value, dir }: { value: ReactNode; dir?: MetricDelta['direction'] }) {
  const { benefit, cost } = useChartColors();
  const color = dir === 'BENEFIT' ? benefit : dir === 'COST' ? cost : undefined;
  return (
    <TableCell align="right" sx={{ color, fontWeight: color ? 600 : 400, bgcolor: color ? alpha(color, 0.08) : undefined }}>
      {value}
    </TableCell>
  );
}

const dirOf = (c: Comparison | undefined, metric: string) => c?.metrics.find((m) => m.metric === metric)?.direction;

function ComparisonTable({ existing, resch, restr, show }: {
  existing: Scenario; resch: SchemeResult | null; restr: SchemeResult | null;
  /** Which proposed columns to show (the selected type, or both when comparing). */
  show: Kind[];
}) {
  const { benefit, cost } = useChartColors();   // the colours the cells use, for the key below
  const cols: { title: string; s: Scenario | null; c?: Comparison }[] = [
    ...(show.includes('rescheduling') ? [{ title: 'Rescheduled loan', s: resch?.proposed || null, c: resch?.comparison }] : []),
    ...(show.includes('restructuring') ? [{ title: 'Restructured loan', s: restr?.proposed || null, c: restr?.comparison }] : []),
  ];
  const rows: [string, string, (s: Scenario) => ReactNode][] = [
    ['Principal outstanding', 'principal_outstanding', (s) => inr(s.principal_outstanding)],
    ['Overdue capitalised', '', (s) => inr(s.overdue_capitalised)],
    ['Overdue payable separately', 'overdue_payable_separately', (s) => inr(s.overdue_payable_separately)],
    ['EMI', 'emi', (s) => (!s.emi_after_period ? inr(s.emi)
      : s.pre_moratorium_months ? `${inr(0)} × ${s.pre_moratorium_months}, then ${inr(s.emi)} × ${s.reduced_emi_months}`
        : `${inr(s.emi)} × ${s.reduced_emi_months}`)],
    ...(cols.some((c) => c.s?.emi_after_period) ? [[
      cols.some((c) => c.s?.moratorium_months) ? 'EMI after moratorium / reduced period' : 'EMI after reduced period',
      'emi_after_period', (s: Scenario) => (s.emi_after_period ? inr(s.emi_after_period) : '–'),
    ] as [string, string, (s: Scenario) => ReactNode]] : []),
    ...(cols.some((c) => c.s?.moratorium_months || c.s?.pre_moratorium_months) ? [[
      'Moratorium interest capitalised', '', (s: Scenario) => (s.moratorium_months || s.pre_moratorium_months
        ? inr(s.moratorium_interest_amount ?? 0) : '–'),
    ] as [string, string, (s: Scenario) => ReactNode]] : []),
    ['Interest rate', 'interest_rate', (s) => `${Number(s.interest_rate).toFixed(2)}%`],
    ['Remaining tenure', 'remaining_tenure', (s) => `${s.remaining_tenure} instalments`],
    ['Total future interest', 'total_future_interest', (s) => inr(s.total_future_interest)],
    ['Processing fee', '', (s) => inr(s.processing_fee)],
    ['Total future repayment', 'total_future_repayment', (s) => inr(s.total_future_repayment)],
    ['Maturity date', 'maturity_date', (s) => fmtDate(s.maturity_date)],
  ];
  return (
    <Paper sx={{ mb: 2 }}>
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell>Metric</TableCell>
            <TableCell align="right">Existing loan</TableCell>
            {cols.map((col) => <TableCell key={col.title} align="right">{col.title}</TableCell>)}
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map(([label, metric, f]) => (
            <TableRow key={label}>
              <TableCell>{label}</TableCell>
              <TableCell align="right">{f(existing)}</TableCell>
              {cols.map((col, i) => col.s ? <Cell key={i} value={f(col.s)} dir={metric ? dirOf(col.c, metric) : undefined} /> : <TableCell key={i} align="right">–</TableCell>)}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <Typography variant="caption" sx={{ p: 1.5, display: 'block' }} color="text.secondary">
        <Box component="span" sx={{ color: benefit, fontWeight: 600 }}>Green</Box> = favourable to the borrower,{' '}
        <Box component="span" sx={{ color: cost, fontWeight: 600 }}>purple</Box> = additional cost. A lower EMI alone does not make a scheme beneficial — see total repayment.
        Total future repayment = scheduled instalments + overdue payable separately + fees.
      </Typography>
    </Paper>
  );
}

/** One-line description of a parameter panel, shown while the parameters are hidden. */
function paramSummary(p: Params, versions: ActiveVersion[]): string {
  const v = versions.find((x) => x.id === p.versionId);
  if (!v) return 'not used';
  const how = !p.mode ? 'calculation not selected'
    : p.mode === 'ADDITIONAL_TENURE' ? `+${p.addl || '–'} months`
      : p.mode === 'PROPOSED_EMI' ? `EMI ${p.emi ? inr(p.emi) : '–'}`
        : p.mode === 'MORATORIUM' ? `Moratorium ${p.moraMonths || '–'} months, then ${
          p.moraBasis === 'CONTRACTUAL' ? 'contractual EMI'
            : p.moraBasis === 'CUSTOM' ? `EMI ${p.moraEmi ? inr(p.moraEmi) : '–'}`
              : `recalculated EMI${p.addl ? ` (+${p.addl} months)` : ''}`}`
          : `${p.redMora === 'YES' ? `Moratorium ${p.moraMonths || '–'} months, then r` : 'R'}educed EMI ${
            p.redEmi ? inr(p.redEmi) : '–'} × ${p.redMonths || '–'}, then ${
            p.redBasis === 'CUSTOM' ? `EMI ${p.redAfterEmi ? inr(p.redAfterEmi) : '–'}`
              : p.redBasis === 'RECALCULATED' ? `recalculated EMI${p.addl ? ` (+${p.addl} months)` : ''}` : 'contractual EMI'}`;
  return `${v.scheme_name} v${v.version_no} · ${how}`;
}

const errorCount = (r: SchemeResult | null | undefined) =>
  r ? r.proposed.violations.filter((v) => v.severity === 'ERROR').length : 0;

/** Tab label with a red count of blocking problems, so they are visible from any tab. */
function Labelled({ text, errors }: { text: string; errors: number }) {
  return (
    <Stack direction="row" alignItems="center" gap={0.75}>
      {text}
      {errors > 0 && (
        <Tooltip arrow title={`${errors} policy ${errors === 1 ? 'issue blocks' : 'issues block'} saving – see Borrower view`}>
          <Chip size="small" color="error" label={errors} aria-label={`${errors} blocking policy issue(s)`} sx={{ height: 18, fontSize: 11 }} />
        </Tooltip>
      )}
    </Stack>
  );
}

type Section = 'summary' | 'borrower' | 'schedule' | 'save';
/** What the maker simulates: one type, or both side by side. */
type View = Kind | 'compare';
const VIEWS: [View, string][] = [['rescheduling', 'Rescheduling'], ['restructuring', 'Restructuring'], ['compare', 'Compare both']];
const VIEW_KEY = 'lrrms.simulator.view';
const KIND_LABEL: Record<Kind, string> = { rescheduling: 'Rescheduling', restructuring: 'Restructuring' };
const SECTION_KEY = 'lrrms.simulator.section';
const PARAMS_KEY = 'lrrms.simulator.showParams';
const SECTIONS: Section[] = ['summary', 'borrower', 'schedule', 'save'];

/** Compact figure for the header; `warn` gives it a warning accent (e.g. DPD above 0, overdue present). */
function Kpi({ label, value, warn }: { label: string; value: string; warn?: boolean }) {
  return (
    <Box sx={(t) => ({
      px: 1.25, py: 0.5, borderRadius: 2, border: 1, lineHeight: 1.2, textAlign: 'right',
      borderColor: warn ? alpha(t.palette.warning.main, 0.5) : 'divider',
      bgcolor: warn ? alpha(t.palette.warning.main, 0.08) : 'background.paper',
    })}>
      <Typography variant="caption" color="text.secondary" component="div">{label}</Typography>
      <Typography variant="body2" fontWeight={600} component="div" sx={{ color: warn ? 'warning.dark' : 'text.primary', fontVariantNumeric: 'tabular-nums' }}>
        {value}
      </Typography>
    </Box>
  );
}

function Messages({ r }: { r: SchemeResult | null }) {
  if (!r) return null;
  return (
    <Stack gap={1} sx={{ mb: 1 }}>
      {r.proposed.violations.map((v) => (
        <Alert key={v.code} severity={v.severity === 'ERROR' ? 'error' : 'warning'}>{v.message}</Alert>
      ))}
      {r.proposed.notes.map((n) => <Alert key={n} severity="info">{n}</Alert>)}
    </Stack>
  );
}

export default function SimulatorPage() {
  const { loanId } = useParams();
  const nav = useNavigate();
  const [loan, setLoan] = useState<Loan | null>(null);
  const [versions, setVersions] = useState<ActiveVersion[]>([]);
  const [resch, setResch] = useState<Params>(DEFAULT);
  const [restr, setRestr] = useState<Params>(DEFAULT);
  const [result, setResult] = useState<PreviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The input the engine refused (e.g. a reduced EMI below the interest), to flag that box in its panel.
  const [fieldError, setFieldError] = useState<FieldError | null>(null);
  // Rescheduling / Restructuring / Compare both: remembered; Rescheduling the first time.
  const [view, setViewState] = useState<View>(() => {
    const s = localStorage.getItem(VIEW_KEY) as View | null;
    return s && VIEWS.some(([x]) => x === s) ? s : 'rescheduling';
  });
  const setView = (v: View) => { setViewState(v); localStorage.setItem(VIEW_KEY, v); };
  const kinds: Kind[] = view === 'compare' ? ['rescheduling', 'restructuring'] : [view];
  // Scheme shown in the Borrower view and saved: the selected type, or the switch's choice when comparing.
  const [tab, setTab] = useState<Kind>('rescheduling');
  const active: Kind = view === 'compare' ? tab : view;
  const [section, setSectionState] = useState<Section>(() => {
    const s = localStorage.getItem(SECTION_KEY) as Section | null;
    return s && SECTIONS.includes(s) ? s : 'borrower';
  });
  const setSection = (s: Section) => { setSectionState(s); localStorage.setItem(SECTION_KEY, s); };
  const [showParams, setShowParamsState] = useState(() => localStorage.getItem(PARAMS_KEY) !== 'hidden');
  const toggleParams = () => {
    setShowParamsState((v) => { localStorage.setItem(PARAMS_KEY, v ? 'hidden' : 'shown'); return !v; });
  };
  const [explanations, setExplanations] = useState<Record<Kind, string>>({ rescheduling: '', restructuring: '' });
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api.get<Loan>(`/loans/${loanId}`).then((r) => setLoan(r.data)).catch((e) => setError(errorMessage(e)));
    // No scheme is pre-selected: the maker picks the scheme(s) to simulate.
    api.get<ActiveVersion[]>('/schemes/active-versions').then((r) => setVersions(r.data))
      .catch((e) => setError(errorMessage(e)));
  }, [loanId]);

  /** Request for the current parameters (used by the preview and the schedule download). */
  const previewBody = () => {
    // Only the selected type is calculated; the other panel's entries are kept for when it is selected again.
    const a = kinds.includes('rescheduling') ? toApi(resch) : null;
    const b = kinds.includes('restructuring') ? toApi(restr) : null;
    return {
      loan_account_id: Number(loanId),
      rescheduling_scheme_version_id: a ? resch.versionId : null, rescheduling: a,
      restructuring_scheme_version_id: b ? restr.versionId : null, restructuring: b,
    };
  };

  const [exporting, setExporting] = useState<'xlsx' | 'pdf' | null>(null);
  const exportSchedules = async (fmt: 'xlsx' | 'pdf') => {
    setExporting(fmt);
    try {
      await downloadPost(`/simulations/preview/schedules.${fmt}`, previewBody(),
        `${loan?.loan_account_number || 'loan'}_simulated_schedules.${fmt}`);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setExporting(null);
    }
  };

  // Debounced backend recalculation whenever parameters change.
  useEffect(() => {
    if (!loanId) return;
    const t = setTimeout(async () => {
      setLoading(true);
      setError(null);
      try {
        const { data } = await api.post<PreviewResponse>('/simulations/preview', previewBody());
        setResult(data);
        setFieldError(null);
        setExplanations({ rescheduling: data.rescheduling?.explanation || '', restructuring: data.restructuring?.explanation || '' });
      } catch (e) {
        setError(errorMessage(e));
        const d = (e as AxiosError<{ error?: { details?: Partial<FieldError> & { scheme?: Kind | null } } }>)
          .response?.data?.error?.details;
        setFieldError(d?.field && d.scheme ? { scheme: d.scheme, field: d.field, minimum: d.minimum ?? null } : null);
      } finally {
        setLoading(false);
      }
    }, 400);
    return () => clearTimeout(t);
  }, [loanId, resch, restr, view]);

  // Results of the selected type(s) only, so a result left over from before a switch is never shown.
  const shown = useMemo(() => ({
    rescheduling: view !== 'restructuring' ? result?.rescheduling ?? null : null,
    restructuring: view !== 'rescheduling' ? result?.restructuring ?? null : null,
  }), [result, view]);

  const cc = useChartColors();
  const schedules = useMemo(() => {
    if (!result) return [];
    const s: NamedSchedule[] = [{ name: 'Existing', rows: result.existing.schedule || [], color: cc.existing }];
    if (shown.rescheduling) s.push({ name: 'Rescheduled', rows: shown.rescheduling.proposed.schedule || [], color: cc.resch,
      period: reliefPeriod(shown.rescheduling.proposed) });
    if (shown.restructuring) s.push({ name: 'Restructured', rows: shown.restructuring.proposed.schedule || [], color: cc.restr,
      period: reliefPeriod(shown.restructuring.proposed) });
    return s;
  }, [result, shown, cc.existing, cc.resch, cc.restr]);

  // When comparing and only one scheme has a result, show that one.
  useEffect(() => {
    if (view !== 'compare') return;
    const other: Kind = tab === 'rescheduling' ? 'restructuring' : 'rescheduling';
    if (!shown[tab] && shown[other]) setTab(other);
  }, [shown, tab, view]);

  const save = async () => {
    const p = active === 'rescheduling' ? resch : restr;
    const params = toApi(p);
    if (!params) return;
    setSaving(true);
    try {
      const { data } = await api.post('/simulations', {
        loan_account_id: Number(loanId), scheme_version_id: p.versionId, params, explanation_text: explanations[active],
      });
      nav(`/simulations/${data.id}`);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  if (!loan) return error ? <ErrorAlert error={error} /> : <LinearProgress />;
  if (loan.restructure_status !== 'NORMAL') return (
    <Box>
      <PageHeader back={`/loans/${loanId}`} title="Scheme simulation" subtitle={`${loan.loan_account_number} · ${loan.customer_name}`} />
      <Alert severity="warning">
        This loan was already {loan.restructure_status === 'RESTRUCTURED' ? 'restructured' : 'rescheduled'}
        {loan.restructured_on && <> on {fmtDate(loan.restructured_on)}</>} under proposal {loan.restructure_ref}.
        Relief is allowed only once per loan, so it cannot be simulated again.
      </Alert>
    </Box>
  );
  const current = shown[active];
  const blocked = errorCount(current) > 0;
  const currentErrors = errorCount(current);
  const hasResult = Boolean(shown.rescheduling || shown.restructuring);

  /** When comparing: which scheme the Borrower view and Explanation & save tabs show. */
  const schemeSwitch = view === 'compare' && result && (
    <ToggleButtonGroup size="small" exclusive value={tab} onChange={(_, v) => v && setTab(v)} sx={{ mb: 2 }}>
      {kinds.map((k) => (
        <ToggleButton key={k} value={k} disabled={!shown[k]} sx={{ textTransform: 'none', px: 2 }}>
          <Labelled text={KIND_LABEL[k]} errors={errorCount(shown[k])} />
        </ToggleButton>
      ))}
    </ToggleButtonGroup>
  );
  // POS incl. overdue principal, as the scheme minimum counts it
  const loanPos = Number(loan.principal_outstanding)
    + Number(loan.overdue_components.find((o) => o.component_code === 'OVERDUE_PRINCIPAL')?.amount ?? 0);
  const facts = { currentEmi: loan.emi_amount, loanPos, loanEmisPending: loan.emis_pending, wide: view !== 'compare' };
  const panel = (k: Kind) => k === 'rescheduling'
    ? <ParamPanel key={k} title="Rescheduling (EMI / tenure change, no capitalisation)" kind="rescheduling" versions={versions} value={resch} onChange={setResch}
      fieldError={fieldError?.scheme === k ? fieldError : null} {...facts} />
    : <ParamPanel key={k} title="Restructuring (capitalise eligible overdues)" kind="restructuring" versions={versions} value={restr} onChange={setRestr}
      fieldError={fieldError?.scheme === k ? fieldError : null} {...facts} />;
  const resetSelected = () => {
    if (kinds.includes('rescheduling')) setResch(DEFAULT);
    if (kinds.includes('restructuring')) setRestr(DEFAULT);
  };
  const canReset = kinds.some((k) => { const p = k === 'rescheduling' ? resch : restr; return Boolean(p.versionId || p.mode); });

  return (
    <Box>
      <PageHeader back={`/loans/${loanId}`} title="Scheme simulation"
        subtitle={`${loan.loan_account_number} · ${loan.customer_name}`}
        actions={<>
          <Kpi label="POS" value={inr(loan.principal_outstanding)} />
          <Kpi label="Current EMI" value={inr(loan.emi_amount)} />
          <Kpi label="DPD" value={String(loan.current_dpd)} warn={loan.current_dpd > 0} />
          <Kpi label="Overdue" value={inr(loan.total_overdue)} warn={Number(loan.total_overdue) > 0} />
        </>} />
      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: -1.5, mb: 1.5 }}>
        Figures are calculated by the backend engine; simulation does not change the live loan account.
        {result?.existing.schedule_basis === 'COMPUTED' && ' No actual LMS schedule is loaded: the existing schedule is projected.'}
      </Typography>

      <Paper variant="outlined" sx={{
        mb: 2, p: showParams ? 1.5 : 1, bgcolor: 'background.paper',
        borderColor: 'primary.main', borderWidth: 2, borderLeftWidth: 6,
      }}>
        <Stack direction="row" alignItems="center" gap={1} sx={{ mb: showParams ? 1.5 : 0, px: 0.5 }}>
          <TuneIcon color="primary" sx={{ flexShrink: 0 }} />
          <Typography variant="subtitle1" fontWeight={700} color="primary.main" sx={{ flexShrink: 0 }}>Parameters</Typography>
          <ToggleButtonGroup size="small" exclusive value={view} onChange={(_, v) => v && setView(v)}
            aria-label="What to simulate" sx={{ flexShrink: 0 }}>
            {VIEWS.map(([v, l]) => (
              <ToggleButton key={v} value={v} sx={{
                textTransform: 'none', px: 1.5, py: 0.25, fontWeight: 600,
                '&.Mui-selected': { bgcolor: 'primary.main', color: 'primary.contrastText', '&:hover': { bgcolor: 'primary.dark' } },
              }}>
                {v === 'compare' ? l : <Labelled text={l} errors={errorCount(shown[v])} />}
              </ToggleButton>
            ))}
          </ToggleButtonGroup>
          {!showParams && (
            <Typography variant="body2" color="text.secondary" noWrap sx={{ flex: 1, minWidth: 0 }}>
              {kinds.map((k, i) => (
                <span key={k}>{i > 0 && <>&nbsp;|&nbsp; </>}<b>{KIND_LABEL[k]}:</b> {paramSummary(k === 'rescheduling' ? resch : restr, versions)}</span>
              ))}
            </Typography>
          )}
          {showParams && (
            <Typography variant="body2" color="text.secondary" sx={{ flex: 1, minWidth: 0 }}>
              {view === 'compare' && 'Fill both to compare them side by side. Results update automatically as you type.'}
            </Typography>
          )}
          {/* auto-calculation status, in place of a Run button */}
          <Typography variant="caption" color="text.secondary" sx={{ flexShrink: 0, whiteSpace: 'nowrap' }}>
            {loading ? 'Calculating…' : hasResult ? 'Results up to date' : ''}
          </Typography>
          {showParams && (
            <Button size="small" color="inherit" onClick={resetSelected} disabled={!canReset} sx={{ flexShrink: 0 }}>
              Reset
            </Button>
          )}
          <Button size="small" onClick={toggleParams} startIcon={showParams ? <ExpandLessIcon /> : <ExpandMoreIcon />} sx={{ flexShrink: 0 }}>
            {showParams ? 'Hide parameters' : 'Show parameters'}
          </Button>
        </Stack>
        <Collapse in={showParams}>
          <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { md: view === 'compare' ? '1fr 1fr' : '1fr' } }}>
            {kinds.map(panel)}
          </Box>
        </Collapse>
      </Paper>

      {loading && <LinearProgress sx={{ mb: 1 }} />}
      <ErrorAlert error={error} />
      {result && (
        <Paper sx={{ p: 2 }}>
          <Tabs value={section} onChange={(_, v) => setSection(v)} variant="scrollable" sx={{ mb: 2, borderBottom: 1, borderColor: 'divider' }}>
            <Tab value="summary" label="Summary" />
            <Tab value="borrower" label={<Labelled text="Borrower view" errors={currentErrors} />} />
            <Tab value="schedule" label="Repayment schedule" />
            <Tab value="save" label={<Labelled text="Explanation & save" errors={currentErrors} />} />
          </Tabs>

          {section === 'summary' && (
          <>
          <ComparisonTable existing={result.existing} resch={shown.rescheduling} restr={shown.restructuring} show={kinds} />
          {shown.restructuring && result.restructuring && (
            <Paper variant="outlined" sx={{ p: 2 }}>
              <Typography variant="subtitle1" gutterBottom>Restructuring – overdue capitalisation</Typography>
              <Table size="small">
                <TableHead><TableRow><TableCell>Component</TableCell><TableCell align="right">Amount</TableCell><TableCell>Eligible</TableCell><TableCell align="right">Capitalised</TableCell><TableCell align="right">Payable separately</TableCell></TableRow></TableHead>
                <TableBody>
                  {result.restructuring.proposed.component_breakdown.map((c) => (
                    <TableRow key={c.component}>
                      <TableCell>{c.label}</TableCell><TableCell align="right">{inr(c.amount, 2)}</TableCell>
                      <TableCell>{c.eligible ? <Chip size="small" color="primary" label="Yes" /> : <Chip size="small" label="No" />}</TableCell>
                      <TableCell align="right">{inr(c.capitalised, 2)}</TableCell><TableCell align="right">{inr(c.payable_separately, 2)}</TableCell>
                    </TableRow>
                  ))}
                  <TableRow>
                    <TableCell><b>Revised principal</b></TableCell>
                    <TableCell colSpan={2}>{inr(result.existing.principal_outstanding, 2)} + {inr(result.restructuring.proposed.overdue_capitalised, 2)}</TableCell>
                    <TableCell align="right" colSpan={2}><b>{inr(result.restructuring.proposed.principal_outstanding, 2)}</b></TableCell>
                  </TableRow>
                </TableBody>
              </Table>
            </Paper>
          )}
          </>
          )}

          {section === 'borrower' && (
            <>
              {schemeSwitch}
              {current ? (
                <>
                  <Messages r={current} />
                  <BenefitPanel benefit={current.benefit} comparison={current.comparison} />
                </>
              ) : <Alert severity="info">Select a {active} scheme and parameters to see the borrower view.</Alert>}
            </>
          )}

          {section === 'schedule' && (
            <ScheduleView schedules={schedules} actions={
              <Stack direction="row" gap={1}>
                <Button size="small" variant="outlined" startIcon={<XlsIcon />} disabled={exporting !== null || loading}
                  onClick={() => exportSchedules('xlsx')}>
                  {exporting === 'xlsx' ? 'Preparing…' : 'Export Excel'}
                </Button>
                <Button size="small" variant="outlined" startIcon={<PdfIcon />} disabled={exporting !== null || loading}
                  onClick={() => exportSchedules('pdf')}>
                  {exporting === 'pdf' ? 'Preparing…' : 'Export PDF'}
                </Button>
              </Stack>
            } />
          )}

          {section === 'save' && (
            <>
              {schemeSwitch}
              {current ? (
                <>
                  <Messages r={current} />
                  <Typography variant="subtitle1" sx={{ mb: 1 }}>Borrower explanation (editable before saving)</Typography>
                  <TextField multiline fullWidth minRows={10} value={explanations[active]}
                    onChange={(e) => setExplanations({ ...explanations, [active]: e.target.value })}
                    helperText="Generated from the calculation results. Edits are recorded in the audit trail; do not change figures." />
                  <Stack direction="row" gap={1} sx={{ mt: 2 }}>
                    <Button variant="contained" startIcon={<SaveIcon />} onClick={save} disabled={saving || blocked}>
                      Save as {active} proposal (Draft)
                    </Button>
                    {blocked && <Alert severity="error" sx={{ py: 0 }}>Resolve policy violations before saving.</Alert>}
                  </Stack>
                </>
              ) : <Alert severity="info">Select a scheme and parameters to write the explanation.</Alert>}
            </>
          )}
        </Paper>
      )}
    </Box>
  );
}
