import {
  Accordion, AccordionDetails, AccordionSummary, Alert, Box, Button, Chip, Dialog, DialogActions,
  DialogContent, DialogTitle, MenuItem, Paper, Stack, Switch, Table, TableBody, TableCell,
  TableHead, TableRow, TextField, Tooltip, Typography,
} from '@mui/material';
import CheckIcon from '@mui/icons-material/Check';
import EditIcon from '@mui/icons-material/Edit';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import InfoOutlinedIcon from '@mui/icons-material/InfoOutlined';
import AddIcon from '@mui/icons-material/Add';
import { ReactNode, useCallback, useEffect, useState } from 'react';
import { Controller, RegisterOptions, useForm } from 'react-hook-form';
import { api, errorMessage } from '../api/client';
import type { Branch, Product, Scheme, SchemeConfig, SchemeVersion, State } from '../api/types';
import MultiPick from '../components/bulk/MultiPick';
import { ErrorAlert, PageHeader, StatusChip } from '../components/common';
import { fmtDate, placeName, titleCase } from '../utils/format';
import { branchLabel } from '../utils/branches';

const COMPONENTS = [
  ['OVERDUE_PRINCIPAL', 'Overdue principal'], ['OVERDUE_INTEREST', 'Overdue interest'],
  ['PENAL_INTEREST', 'Penal interest / charges'], ['BOUNCE_CHARGES', 'Bounce charges'], ['OTHER_CHARGES', 'Other charges'],
];

interface FormValues {
  code: string; name: string; scheme_type: 'RESCHEDULING' | 'RESTRUCTURING'; description: string; change_note: string;
  min_additional_tenure: string; max_additional_tenure: string; max_total_remaining_tenure: string;
  min_emi: string; max_emi: string; eligible_components: string[]; interest_rate_mode: string; interest_rate_value: string;
  day_count: string;
  emi_unit: string; emi_mode: string; component_unit: string; dpd_min: string; dpd_max: string;
  min_pos: string; min_emis_pending: string;
  eligible_products: string[]; eligible_states: string[]; eligible_branches: string[]; valid_from: string; valid_to: string;
  allow_reduced_emi: boolean; max_reduced_emi_months: string; min_reduced_emi: string;
  allow_moratorium: boolean; max_moratorium_months: string; moratorium_interest: string;
  review_sla_hours: string;
}

type Field = keyof FormValues;

/** Hint = short text under the field; tip = fuller explanation on hover. */
const HELP: Partial<Record<Field | 'eligible_components', { hint: string; tip: string }>> = {
  code: { hint: 'Capitals, digits and _ only, e.g. RESCH_COVID', tip: 'Permanent identifier. It cannot be changed after the scheme is created.' },
  name: { hint: 'Shown in the simulator dropdown', tip: 'Display name used on screens, reports and borrower documents. Can be edited later.' },
  scheme_type: { hint: 'Cannot be changed later', tip: 'Rescheduling changes EMI/tenure only. Restructuring also capitalises eligible overdue amounts into the principal.' },
  description: { hint: 'Optional', tip: 'Internal notes on the purpose of the scheme.' },
  min_additional_tenure: { hint: 'Months. Blank = no minimum', tip: 'Smallest extension allowed, in months, over the current remaining tenure. Example: 3 means the revised loan must run at least 3 months longer.' },
  max_additional_tenure: { hint: 'Months (0–240). Blank = no maximum', tip: 'Largest extension allowed, in months. Example: 6 means at most 6 extra months. Checked in every calculation mode, including Proposed EMI.' },
  max_total_remaining_tenure: { hint: 'Instalments. Blank = no cap', tip: 'Cap on the total number of instalments left after the change, however many months are added. Example: 60.' },
  min_emi: { hint: 'Rupee amount, not months. Blank = no minimum', tip: 'Lowest monthly instalment allowed after the change, in ₹. Example: 2000.' },
  max_emi: { hint: 'Rupee amount, not months. Blank = no maximum', tip: 'Highest monthly instalment allowed after the change, in ₹. Example: 15000.' },
  eligible_components: { hint: 'Ticked components are added to the principal', tip: 'Overdue components that may be capitalised. Unticked components stay payable separately by the borrower.' },
  interest_rate_mode: { hint: 'Rate on the revised loan', tip: 'Same as existing: keep the loan rate. Fixed: use the rate entered. Existing ± spread: add (or subtract) percentage points to the loan rate.' },
  interest_rate_value: { hint: '', tip: 'Fixed: annual rate in %, e.g. 14.5. Spread: percentage points added to the existing rate; use a minus sign to reduce it, e.g. -1.' },
  day_count: { hint: 'How interest is calculated', tip: '30/360: every month counts as 30 days of a 360-day year, so interest = principal × annual rate ÷ 12, the same every month. Actual/365 and Actual/360: interest by the actual days between due dates, divided by 365 or 360.' },
  emi_unit: { hint: 'EMI is a multiple of this', tip: 'EMI is rounded to a multiple of this amount, e.g. ₹10 gives EMIs like 7,510.' },
  emi_mode: { hint: 'Direction of rounding', tip: 'Nearest: normal rounding. Always up: never below the exact EMI. Always down: never above it (the last instalment absorbs the difference).' },
  allow_reduced_emi: { hint: '', tip: 'Lets the simulator offer a lower EMI for the first few instalments (e.g. ₹2,000 for 3 months). After that the EMI returns to the borrower\'s current EMI and the tenure extends until the loan is repaid. The reduced EMI must at least cover the monthly interest.' },
  max_reduced_emi_months: { hint: 'Months. Blank = no maximum', tip: 'Longest reduced-EMI period allowed, in instalments. Example: 6 means the reduced EMI can apply to at most the next 6 instalments.' },
  allow_moratorium: { hint: '', tip: 'Lets the simulator offer a moratorium: no EMI for a number of months from the next due date. The EMIs left today start after the moratorium (the maker can add more months after it), so the maturity date moves out. Interest for the moratorium months is treated as this scheme sets.' },
  max_moratorium_months: { hint: 'Months (1–60). Blank = no maximum', tip: 'Longest moratorium allowed, in instalments. Example: 6 means no EMI for at most the next 6 instalments. The moratorium months also count towards the Extra tenure limit.' },
  moratorium_interest: { hint: 'Interest for the moratorium months', tip: 'Capitalise: interest keeps accruing every month of the moratorium and is added to the loan outstanding; the EMI after the moratorium is calculated on that higher outstanding.' },
  min_reduced_emi: { hint: '₹. Blank = no minimum', tip: 'Lowest EMI allowed during the reduced period, in ₹. The engine also refuses any reduced EMI below the monthly interest.' },
  dpd_min: { hint: 'Days past due. Blank = no minimum', tip: 'Loan is eligible only if its current DPD is at least this value.' },
  dpd_max: { hint: 'Days past due. Blank = no maximum', tip: 'Loan is eligible only if its current DPD is at most this value.' },
  min_pos: { hint: '₹, incl. overdue principal. Blank = no minimum', tip: 'Loan is eligible only if its POS (future principal + overdue principal) is at least this amount. Example: 50000.' },
  min_emis_pending: { hint: 'Future EMIs. Blank = no minimum', tip: 'Loan is eligible only if it has at least this many future EMIs left. Example: 12.' },
  valid_from: { hint: 'Blank = open start', tip: 'First date on which the scheme can be used for new simulations.' },
  valid_to: { hint: 'Blank = no end date', tip: 'Last date on which the scheme can be used for new simulations.' },
  eligible_products: { hint: 'None selected = all products', tip: 'Only loans of the selected products are eligible.' },
  eligible_states: { hint: 'None selected = all states', tip: 'Only loans whose branch is in one of the selected states are eligible. States are maintained under Settings.' },
  eligible_branches: { hint: 'None selected = all branches', tip: 'Only loans of the selected hub branches are eligible. When states are also selected, a loan must match both.' },
  review_sla_hours: { hint: 'Hours (1–720). Blank = no target', tip: 'Target time from submission to the approve/reject decision. The proposal page shows the due time and flags proposals that are past it. Example: 48.' },
  change_note: { hint: 'Required, at least 3 characters', tip: 'Why this version is being created or changed. Stored in the audit trail.' },
};

/** Names used when listing fields that stop the form from saving. */
const FIELD_LABEL: Partial<Record<Field, string>> = {
  code: 'Scheme code', name: 'Scheme name', min_additional_tenure: 'Additional tenure (minimum)',
  max_additional_tenure: 'Additional tenure (maximum)', max_total_remaining_tenure: 'Total remaining tenure',
  min_emi: 'EMI (minimum)', max_emi: 'EMI (maximum)', interest_rate_value: 'Interest rate value',
  max_reduced_emi_months: 'Reduced EMI – max months',
  min_reduced_emi: 'Reduced EMI – min ₹', max_moratorium_months: 'Moratorium – max months', dpd_min: 'DPD (minimum)', dpd_max: 'DPD (maximum)',
  min_pos: 'Minimum POS (incl. overdue)', min_emis_pending: 'Minimum EMIs pending',
  valid_from: 'Valid from', valid_to: 'Valid to', review_sla_hours: 'Review SLA (hours)', change_note: 'Change note',
};

const s = (v: unknown) => (v === null || v === undefined ? '' : String(v));

function toForm(c?: SchemeConfig): Partial<FormValues> {
  return {
    min_additional_tenure: s(c?.min_additional_tenure), max_additional_tenure: s(c?.max_additional_tenure),
    max_total_remaining_tenure: s(c?.max_total_remaining_tenure), min_emi: s(c?.min_emi), max_emi: s(c?.max_emi),
    eligible_components: c?.eligible_components || [], interest_rate_mode: c?.interest_rate_mode || 'EXISTING',
    interest_rate_value: s(c?.interest_rate_value),
    day_count: c?.day_count || 'PERIODIC_30_360',
    emi_unit: c?.rounding?.emi_unit || '1', emi_mode: c?.rounding?.emi_mode || 'HALF_UP', component_unit: c?.rounding?.component_unit || '0.01',
    dpd_min: s(c?.dpd_min), dpd_max: s(c?.dpd_max), eligible_products: c?.eligible_products || [],
    min_pos: s(c?.min_pos), min_emis_pending: s(c?.min_emis_pending),
    eligible_states: c?.eligible_states || [], eligible_branches: c?.eligible_branches || [], valid_from: s(c?.valid_from), valid_to: s(c?.valid_to),
    allow_reduced_emi: Boolean(c?.allow_reduced_emi), max_reduced_emi_months: s(c?.max_reduced_emi_months),
    min_reduced_emi: s(c?.min_reduced_emi),
    allow_moratorium: Boolean(c?.allow_moratorium), max_moratorium_months: s(c?.max_moratorium_months),
    moratorium_interest: c?.moratorium_interest || 'CAPITALISE',
    review_sla_hours: s(c?.review_sla_hours),
  };
}

function toConfig(f: FormValues): SchemeConfig {
  const n = (v: string) => (v.trim() === '' ? null : Number(v));
  const m = (v: string) => (v.trim() === '' ? null : v.trim());
  return {
    min_additional_tenure: n(f.min_additional_tenure), max_additional_tenure: n(f.max_additional_tenure),
    max_total_remaining_tenure: n(f.max_total_remaining_tenure),
    // EMI amount limits are no longer set on this form: a version saved here carries none.
    min_emi: null, max_emi: null,
    min_pos: m(f.min_pos.replace(/,/g, '')), min_emis_pending: n(f.min_emis_pending),
    eligible_components: f.scheme_type === 'RESCHEDULING' ? [] : f.eligible_components,
    interest_rate_mode: f.interest_rate_mode as SchemeConfig['interest_rate_mode'],
    interest_rate_value: f.interest_rate_mode === 'EXISTING' ? null : m(f.interest_rate_value),
    // Processing fees are not used: every saved version carries no fee.
    processing_fee_pct: '0', processing_fee_flat: '0', processing_fee_min: null, processing_fee_max: null,
    processing_fee_tax_pct: '0',
    day_count: f.day_count as SchemeConfig['day_count'],
    rounding: { emi_unit: f.emi_unit, emi_mode: f.emi_mode, component_unit: f.component_unit },
    dpd_min: n(f.dpd_min), dpd_max: n(f.dpd_max), eligible_products: f.eligible_products,
    eligible_states: f.eligible_states,
    eligible_branches: f.eligible_branches,
    // Approver limit is not used: every saved version carries no limit.
    valid_from: m(f.valid_from), valid_to: m(f.valid_to), approval_authority_limit: null,
    allow_reduced_emi: f.allow_reduced_emi,
    max_reduced_emi_months: f.allow_reduced_emi ? n(f.max_reduced_emi_months) : null,
    min_reduced_emi: f.allow_reduced_emi ? m(f.min_reduced_emi) : null,
    allow_moratorium: f.allow_moratorium,
    max_moratorium_months: f.allow_moratorium ? n(f.max_moratorium_months) : null,
    moratorium_interest: (f.moratorium_interest || 'CAPITALISE') as SchemeConfig['moratorium_interest'],
    review_sla_hours: n(f.review_sla_hours),
  };
}

// ---- validation (mirrors the backend rules so problems show next to the field before saving)

const INT = /^\d+$/;
const AMOUNT = /^\d+(\.\d{1,2})?$/;
const SIGNED = /^-?\d+(\.\d{1,2})?$/;
const str = (v: unknown) => (typeof v === 'string' ? v : '');
const blank = (v: unknown) => str(v).trim() === '';

type Check = (v: unknown) => true | string;

function fmt(re: RegExp, msg: string, lo?: number, hi?: number, loExclusive = false): Check {
  return (v) => {
    if (blank(v)) return true;
    if (!re.test(str(v).trim())) return msg;
    const x = Number(v);
    if (lo !== undefined && (loExclusive ? x <= lo : x < lo)) return loExclusive ? `Must be more than ${lo}` : `Must be at least ${lo}`;
    if (hi !== undefined && x > hi) return `Must not exceed ${hi}`;
    return true;
  };
}
const months = (hi?: number, positive = false) => fmt(INT, 'Enter whole months, e.g. 6', 0, hi, positive);
const rupees = (positive = false) => fmt(AMOUNT, 'Enter an amount in ₹, e.g. 2500 or 2500.50', 0, undefined, positive);
const days = fmt(INT, 'Enter whole days, e.g. 90');
const notBelow = (min: string, what: string): Check => (v) =>
  blank(v) || blank(min) || Number.isNaN(Number(v)) || Number.isNaN(Number(min)) || Number(v) >= Number(min) || `Must not be less than the ${what} (${min})`;

// ---- compact layout building blocks

const tip = (...names: (keyof typeof HELP)[]) => names.map((n) => HELP[n]?.tip).filter(Boolean).join(' ');

/** Tooltip text for each labelled row (min–max pairs share one explanation). */
const ROW_TIP = {
  tenure: 'Extra months allowed on top of the current remaining tenure, as minimum – maximum (e.g. 3 – 6). Checked in every calculation mode, including Proposed EMI and Reduced EMI period. Blank = no limit.',
  total: `${HELP.max_total_remaining_tenure?.tip} Blank = no cap.`,
  emi: 'Lowest – highest monthly EMI allowed after the change, in ₹ (an amount, not months). With a reduced EMI period these apply to the EMI after the period. Blank = no limit.',
  rate: tip('interest_rate_mode', 'interest_rate_value'),
  dayCount: tip('day_count'),
  rounding: tip('emi_unit', 'emi_mode'),
  reduced: `${HELP.allow_reduced_emi?.tip} Limits: maximum period in months and minimum reduced EMI in ₹; blank = no limit.`,
  moratorium: `${HELP.allow_moratorium?.tip} ${HELP.max_moratorium_months?.tip} Interest: ${HELP.moratorium_interest?.tip}`,
  dpd: 'Loan is eligible only if its current days past due is within minimum – maximum. Blank = no limit. 0 – 0 means only loans with no overdue days.',
  valid: 'The scheme can be used for new simulations only between these dates. Blank = open-ended.',
  products: `${HELP.eligible_products?.tip} None selected = all products.`,
  states: `${HELP.eligible_states?.tip} None selected = all states.`,
  branches: `${HELP.eligible_branches?.tip} None selected = all branches.`,
  components: tip('eligible_components'),
};

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Paper variant="outlined" sx={{ px: 1.5, pt: 1, pb: 1.25 }}>
      <Typography variant="subtitle2" sx={{ mb: 0.5 }}>{title}</Typography>
      <Stack gap={1}>{children}</Stack>
    </Paper>
  );
}

/** One labelled line: label (with tooltip) on the left, compact inputs on the right. */
function Row({ label, help, children }: { label: string; help?: string; children: ReactNode }) {
  const text = (
    <Typography variant="body2" color="text.secondary"
      sx={{ pt: 1, display: 'inline-flex', alignItems: 'center', gap: 0.5, width: 'fit-content', cursor: help ? 'help' : undefined }}>
      {label}{help && <InfoOutlinedIcon sx={{ fontSize: 14, opacity: 0.6 }} />}
    </Typography>
  );
  return (
    <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '150px 1fr' }, columnGap: 1.5, alignItems: 'start' }}>
      {help ? <Tooltip title={help} placement="top-start" arrow enterDelay={300}>{text}</Tooltip> : text}
      <Stack direction="row" gap={1} alignItems="flex-start" sx={{ minWidth: 0 }}>{children}</Stack>
    </Box>
  );
}

/** An on/off option: label and switch on one line, its limits underneath when switched on. */
function Option({ label, help, toggle, children }: { label: string; help: string; toggle: ReactNode; children?: ReactNode }) {
  const kids = (Array.isArray(children) ? children : [children]).filter(Boolean);
  return (
    <Box sx={{ minWidth: 0 }}>
      <Stack direction="row" alignItems="center" gap={1}>
        <Tooltip title={help} placement="top-start" arrow enterDelay={300}>
          <Typography variant="body2" color="text.secondary"
            sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5, cursor: 'help' }}>
            {label}<InfoOutlinedIcon sx={{ fontSize: 14, opacity: 0.6 }} />
          </Typography>
        </Tooltip>
        <Box sx={{ ml: 'auto', mt: -0.5 }}>{toggle}</Box>
      </Stack>
      {kids.length > 0 && <Stack direction="row" gap={1} alignItems="flex-start" sx={{ mt: 0.5 }}>{kids}</Stack>}
    </Box>
  );
}

const Dash = () => <Typography sx={{ pt: 1, color: 'text.secondary' }}>–</Typography>;

/** Settings spelling for each value, ignoring case and spacing; drops duplicates such as MAHARASHTRA + Maharashtra. */
function canon(values: string[], master: string[]): string[] {
  const key = (x: string) => x.trim().replace(/\s+/g, ' ').toLowerCase();
  const byKey = new Map(master.map((m) => [key(m), m]));
  const out = new Map<string, string>();
  for (const v of values || []) {
    const k = key(v);
    if (k && !out.has(k)) out.set(k, byKey.get(k) ?? v.trim());
  }
  return [...out.values()];
}

type Mode = { kind: 'new' } | { kind: 'version'; scheme: Scheme; base?: SchemeVersion }
  | { kind: 'edit'; scheme: Scheme; version: SchemeVersion } | { kind: 'view'; scheme: Scheme; version: SchemeVersion };

function SchemeDialog({ mode, products, states, branches, onClose, onSaved }: {
  mode: Mode; products: Product[]; states: State[]; branches: Branch[]; onClose: () => void; onSaved: () => void;
}) {
  const view = mode.kind === 'view';
  const base = mode.kind === 'edit' || mode.kind === 'view' ? mode.version.config : mode.kind === 'version' ? mode.base?.config : undefined;
  const { register, handleSubmit, control, watch, getValues, formState: { errors, isSubmitting } } = useForm<FormValues>({
    disabled: view,
    mode: 'onTouched',
    defaultValues: {
      code: view ? mode.scheme.code : '', name: view ? mode.scheme.name : '',
      scheme_type: mode.kind === 'new' ? 'RESCHEDULING' : mode.scheme.scheme_type, description: view ? mode.scheme.description || '' : '',
      change_note: mode.kind === 'edit' || mode.kind === 'view' ? mode.version.change_note || '' : '', ...toForm(base),
    } as FormValues,
  });
  const [error, setError] = useState<string | null>(null);
  const type = watch('scheme_type');
  const rateMode = watch('interest_rate_mode');
  const reduced = watch('allow_reduced_emi');
  const moratorium = watch('allow_moratorium');

  const RULES: Partial<Record<Field, RegisterOptions<FormValues, Field>>> = {
    code: { required: 'Scheme code is required', pattern: { value: /^[A-Z0-9_]{2,30}$/, message: '2–30 characters: capitals, digits and _ only' } },
    name: { required: 'Scheme name is required', minLength: { value: 3, message: 'At least 3 characters' }, maxLength: { value: 150, message: 'At most 150 characters' } },
    min_additional_tenure: { validate: months(), deps: ['max_additional_tenure'] },
    max_additional_tenure: { validate: { fmt: months(240), order: (v) => notBelow(getValues('min_additional_tenure'), 'minimum')(v) } },
    max_total_remaining_tenure: { validate: months(600, true) },
    min_emi: { validate: rupees(), deps: ['max_emi'] },
    max_emi: { validate: { fmt: rupees(true), order: (v) => notBelow(getValues('min_emi'), 'minimum')(v) } },
    interest_rate_value: {
      validate: (v) => {
        const m = getValues('interest_rate_mode');
        if (m === 'EXISTING') return true;
        if (blank(v)) return m === 'FIXED' ? 'Enter the fixed rate' : 'Enter the spread';
        return m === 'FIXED' ? fmt(AMOUNT, 'Enter a rate, e.g. 14.5', 0, 100)(v) : fmt(SIGNED, 'Enter points, e.g. 1 or -0.5')(v);
      },
    },
    max_reduced_emi_months: { validate: months(120, true) },
    min_reduced_emi: { validate: rupees() },
    max_moratorium_months: { validate: months(60, true) },
    review_sla_hours: { validate: fmt(INT, 'Enter whole hours, e.g. 48', 0, 720, true) },
    min_pos: { validate: (v) => rupees()(String(v ?? '').replace(/,/g, '')) },
    min_emis_pending: { validate: fmt(INT, 'Enter whole EMIs, e.g. 12', 0, 600) },
    dpd_min: { validate: days, deps: ['dpd_max'] },
    dpd_max: { validate: { fmt: days, order: (v) => notBelow(getValues('dpd_min'), 'minimum')(v) } },
    valid_from: { deps: ['valid_to'] },
    valid_to: { validate: (v) => blank(v) || blank(getValues('valid_from')) || str(v) >= getValues('valid_from') || 'Must be on or after the start date' },
    // A new scheme's first version needs no note (saved as "Initial version"); later versions do.
    change_note: view || mode.kind === 'new' ? {} : { required: 'Enter a change note: it is recorded in the audit trail', minLength: { value: 3, message: 'At least 3 characters' } },
  };

  const submit = async (f: FormValues) => {
    setError(null);
    try {
      const config = toConfig(f);
      config.eligible_states = canon(config.eligible_states, states.map((x) => x.name));
      config.eligible_products = canon(config.eligible_products, products.map((p) => p.code));
      if (mode.kind === 'new') await api.post('/schemes', { code: f.code.trim(), name: f.name.trim(), scheme_type: f.scheme_type, description: f.description, config, change_note: f.change_note.trim() || null });
      else if (mode.kind === 'version') await api.post(`/schemes/${mode.scheme.id}/versions`, { config, change_note: f.change_note.trim() });
      else await api.put(`/schemes/versions/${mode.version.id}`, { config, change_note: f.change_note.trim() });
      onSaved();
    } catch (e) {
      setError(errorMessage(e));
    }
  };
  const invalid = (errs: typeof errors) => {
    const names = Object.keys(errs).map((k) => FIELD_LABEL[k as Field] || k);
    const n = names.length;
    setError(`Cannot save yet: fix the ${n} highlighted field${n === 1 ? '' : 's'}: ${names.join(', ')}.`);
  };

  const errOf = (name: Field) => errors[name]?.message as string | undefined;

  /** Compact text input. Text below the field appears only for an error. */
  const F = (name: Field, extra: Record<string, unknown> = {}) => (
    <TextField size="small" {...register(name, RULES[name])} error={Boolean(errors[name])} helperText={errOf(name)}
      sx={{ flex: 1, minWidth: 0 }} {...extra} />
  );

  /** Compact dropdown. */
  const Sel = (name: Field, items: [string, string][], width: number | string, label?: string) => (
    <Controller name={name} control={control} render={({ field }) => (
      <TextField select size="small" label={label} {...field} error={Boolean(errors[name])} helperText={errOf(name)}
        sx={{ width, flexShrink: 0 }}>
        {items.map(([v, l]) => <MenuItem key={v} value={v}>{l}</MenuItem>)}
      </TextField>)} />
  );

  /** Multi-select from a settings master (products by code, states by name). Empty = all. */
  const Pick = (name: 'eligible_products' | 'eligible_states', items: [string, string][], empty: string) => (
    <Controller name={name} control={control} render={({ field }) => {
      const master = items.map(([v]) => v);
      const value = canon(field.value as string[], master);
      // keep values saved before they were removed from Settings visible and removable
      const options: [string, string][] = [...items,
        ...value.filter((v) => !master.includes(v)).map((v) => [v, `${v} (not in Settings)`] as [string, string])];
      return (
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <MultiPick label="" options={options} value={options.filter(([v]) => value.includes(v))}
            getLabel={([, l]) => l} getKey={([v]) => v}
            onChange={(sel) => field.onChange(canon(sel.map(([v]) => v), master))}
            empty={empty} disabled={view} />
        </Box>);
    }} />
  );

  /** Switch that turns an option on/off, sitting at the start of its row. */
  const TOGGLE_LABEL = { allow_reduced_emi: 'Allow reduced EMI period', allow_moratorium: 'Allow moratorium' };
  const Toggle = (name: keyof typeof TOGGLE_LABEL) => (
    <Controller name={name} control={control} render={({ field }) => (
      <Switch size="small" checked={field.value} disabled={view} onChange={(e) => field.onChange(e.target.checked)}
        inputProps={{ 'aria-label': TOGGLE_LABEL[name] }} sx={{ mt: 0.5 }} />)} />
  );

  const noLimit = (p: string) => ({ placeholder: p });
  const date = { type: 'date', inputProps: { 'aria-label': 'date' } };

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="lg" scroll="paper"
      // Use nearly the full screen height (MUI's default leaves 32px above and below).
      PaperProps={{ sx: { m: 1.5, height: 'calc(100% - 24px)', maxHeight: 'calc(100% - 24px)' } }}>
      <DialogTitle sx={{ py: 1.5 }}>
        {mode.kind === 'new' ? 'New scheme' : mode.kind === 'version' ? `New version – ${mode.scheme.name}`
          : mode.kind === 'view' ? <>View v{mode.version.version_no} – {mode.scheme.name} <StatusChip status={mode.version.status} /></>
          : `Edit draft v${mode.version.version_no} – ${mode.scheme.name}`}
      </DialogTitle>
      <DialogContent dividers sx={{
        py: 1.5,
        ...(view ? {
          // Read-only view: keep values fully legible instead of MUI's faded disabled look.
          '& .MuiInputBase-input.Mui-disabled, & .MuiSelect-select.Mui-disabled': { WebkitTextFillColor: 'var(--lrrms-text-primary)' },
          '& .MuiInputLabel-root.Mui-disabled': { color: 'text.secondary' },
        } : {}),
      }}>
        <Alert severity="info" sx={{ mb: 1.5, py: 0 }}>
          {view
            ? `Read-only. Blank = not configured. To change the rules, ${mode.version.status === 'DRAFT' ? 'edit the draft or ' : ''}create a new version.`
            : 'Blank = no limit. Results outside these limits are flagged in the simulator and cannot be saved as a proposal.'}
          {' '}Hover a label (<InfoOutlinedIcon sx={{ fontSize: 13, verticalAlign: 'middle' }} />) for details.
        </Alert>

        {(mode.kind === 'new' || view) && (
          <Box sx={{ mb: 1.5 }}>
            <Section title="Scheme details">
              <Box sx={{ display: 'grid', gap: 1, gridTemplateColumns: { xs: '1fr', md: '180px 1fr 170px 1.4fr' } }}>
                <Tooltip title={HELP.code?.tip} placement="top-start" arrow enterDelay={300}>
                  {F('code', { label: 'Scheme code', placeholder: 'e.g. RESCH_COVID', inputProps: { style: { textTransform: 'uppercase' } } })}
                </Tooltip>
                {F('name', { label: 'Scheme name' })}
                <Tooltip title={HELP.scheme_type?.tip} placement="top-start" arrow enterDelay={300}>
                  <Box>{Sel('scheme_type', [['RESCHEDULING', 'Rescheduling'], ['RESTRUCTURING', 'Restructuring']], '100%', 'Type')}</Box>
                </Tooltip>
                {F('description', { label: 'Description (optional)' })}
              </Box>
            </Section>
          </Box>
        )}

        <Box sx={{ display: 'grid', gap: 1.5, gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, alignItems: 'start' }}>
          {/* left column */}
          <Stack gap={1.5}>
            <Section title="Tenure & EMI limits">
              <Row label="Extra tenure (months)" help={ROW_TIP.tenure}>
                {F('min_additional_tenure', { ...noLimit('No min'), inputProps: { 'aria-label': 'Minimum additional tenure', inputMode: 'numeric' } })}
                <Dash />
                {F('max_additional_tenure', { ...noLimit('No max'), inputProps: { 'aria-label': 'Maximum additional tenure', inputMode: 'numeric' } })}
              </Row>
              <Row label="Max total tenure" help={ROW_TIP.total}>
                {F('max_total_remaining_tenure', { ...noLimit('No cap (instalments)'), inputProps: { 'aria-label': 'Maximum revised remaining tenure', inputMode: 'numeric' } })}
              </Row>
            </Section>

            <Section title="Interest & calculation">
              <Row label="Interest rate" help={ROW_TIP.rate}>
                {Sel('interest_rate_mode', [['EXISTING', 'Same as existing'], ['FIXED', 'Fixed rate'], ['SPREAD', 'Existing ± spread']], 190)}
                {rateMode !== 'EXISTING' && F('interest_rate_value', {
                  placeholder: rateMode === 'FIXED' ? '% p.a.' : '± points',
                  inputProps: { 'aria-label': rateMode === 'FIXED' ? 'Fixed rate' : 'Spread', inputMode: 'decimal' },
                })}
              </Row>
              <Row label="Day count" help={ROW_TIP.dayCount}>
                {Sel('day_count', [['PERIODIC_30_360', '30/360 (rate ÷ 12)'], ['ACTUAL_365', 'Actual/365'], ['ACTUAL_360', 'Actual/360']], 190)}
              </Row>
              <Row label="EMI rounding" help={ROW_TIP.rounding}>
                {Sel('emi_unit', ['0.01', '1', '5', '10', '20', '30', '40', '50', '100'].map((u) => [u, `₹${u}`]), 100)}
                {Sel('emi_mode', [['HALF_UP', 'Nearest'], ['UP', 'Always up'], ['DOWN', 'Always down']], 150)}
              </Row>
            </Section>
          </Stack>

          {/* right column */}
          <Stack gap={1.5}>
            {type === 'RESTRUCTURING' && (
              <Section title="Capitalise overdue components">
                <Row label="Add to principal" help={ROW_TIP.components}>
                  <Controller name="eligible_components" control={control} render={({ field }) => (
                    <Stack direction="row" gap={0.75} flexWrap="wrap" sx={{ pt: 0.5 }}>
                      {COMPONENTS.map(([c, l]) => {
                        const on = field.value.includes(c);
                        return (
                          <Chip key={c} size="small" label={l} color={on ? 'primary' : 'default'} variant={on ? 'filled' : 'outlined'}
                            icon={on ? <CheckIcon /> : undefined} clickable={!view}
                            onClick={view ? undefined : () => field.onChange(on ? field.value.filter((x) => x !== c) : [...field.value, c])} />
                        );
                      })}
                    </Stack>)} />
                </Row>
              </Section>
            )}

            <Section title="Eligibility & validity">
              <Row label="DPD (days)" help={ROW_TIP.dpd}>
                {F('dpd_min', { ...noLimit('No min'), inputProps: { 'aria-label': 'Minimum DPD', inputMode: 'numeric' } })}
                <Dash />
                {F('dpd_max', { ...noLimit('No max'), inputProps: { 'aria-label': 'Maximum DPD', inputMode: 'numeric' } })}
              </Row>
              <Row label="Minimum POS (incl. overdue)" help={HELP.min_pos?.tip}>
                {F('min_pos', { ...noLimit('No minimum (₹)'), inputProps: { 'aria-label': 'Minimum POS including overdue principal', inputMode: 'decimal' } })}
              </Row>
              <Row label="Minimum EMIs pending" help={HELP.min_emis_pending?.tip}>
                {F('min_emis_pending', { ...noLimit('No minimum (EMIs)'), inputProps: { 'aria-label': 'Minimum EMIs pending', inputMode: 'numeric' } })}
              </Row>
              <Row label="Valid" help={ROW_TIP.valid}>
                {F('valid_from', { ...date, inputProps: { 'aria-label': 'Valid from' } })}
                <Dash />
                {F('valid_to', { ...date, inputProps: { 'aria-label': 'Valid to' } })}
              </Row>
              <Row label="Products" help={ROW_TIP.products}>
                {Pick('eligible_products', products.map((p) => [p.code, titleCase(p.name)]), 'All products')}
              </Row>
              <Row label="States" help={ROW_TIP.states}>
                {Pick('eligible_states', states.map((x) => [x.name, placeName(x.name)]), 'All states')}
              </Row>
              <Row label="Hub branches" help={ROW_TIP.branches}>
                <Controller name="eligible_branches" control={control} render={({ field }) => {
                  // only branches in the chosen states are offered; codes saved earlier stay listed
                  const picked = field.value as string[];
                  const st = watch('eligible_states');
                  const offered = branches.filter((b) => !st.length || st.includes(b.state) || picked.includes(b.code));
                  const known = new Set(branches.map((b) => b.code));
                  const options = [...offered, ...picked.filter((c) => !known.has(c))
                    .map((c) => ({ id: -1, code: c, name: `${c} (not in Settings)`, state: '' } as Branch))];
                  return (
                    <Box sx={{ flex: 1, minWidth: 0 }}>
                      <MultiPick label="" options={options} value={options.filter((b) => picked.includes(b.code))}
                        getLabel={(b) => (b.id === -1 ? b.name : branchLabel(b))} getKey={(b) => b.code}
                        onChange={(v) => field.onChange(v.map((b) => b.code))} empty="All branches" disabled={view} />
                    </Box>
                  );
                }} />
              </Row>
            </Section>

            <Section title="Approval">
              <Row label="Review SLA (hours)" help={HELP.review_sla_hours?.tip}>
                {F('review_sla_hours', { ...noLimit('No target'), inputProps: { 'aria-label': 'Review SLA in hours', inputMode: 'numeric' } })}
              </Row>
            </Section>

            <Section title="Options">
              <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, columnGap: 2, rowGap: 1 }}>
                <Option label="Reduced EMI period" help={ROW_TIP.reduced} toggle={Toggle('allow_reduced_emi')}>
                  {reduced && F('max_reduced_emi_months', { ...noLimit('Max months'), inputProps: { 'aria-label': 'Maximum reduced EMI period in months', inputMode: 'numeric' } })}
                  {reduced && F('min_reduced_emi', { ...noLimit('Min ₹'), inputProps: { 'aria-label': 'Minimum reduced EMI', inputMode: 'decimal' } })}
                </Option>
                <Option label="Moratorium" help={ROW_TIP.moratorium} toggle={Toggle('allow_moratorium')}>
                  {moratorium && F('max_moratorium_months', { ...noLimit('Max months'), inputProps: { 'aria-label': 'Maximum moratorium in months', inputMode: 'numeric' } })}
                  {moratorium && Sel('moratorium_interest', [['CAPITALISE', 'Interest: capitalise']], 170)}
                </Option>
              </Box>
            </Section>
          </Stack>
        </Box>
      </DialogContent>

      <DialogActions disableSpacing sx={{ flexDirection: 'column', alignItems: 'stretch', gap: 1, px: 3, py: 1.5 }}>
        {error && <Alert severity="error" sx={{ py: 0 }} onClose={() => setError(null)}>{error}</Alert>}
        <Stack direction={{ xs: 'column', sm: 'row' }} gap={1} alignItems={{ sm: 'flex-start' }}>
          <Tooltip title={HELP.change_note?.tip} placement="top-start" arrow enterDelay={300}>
            {F('change_note', mode.kind === 'new'
              ? { label: 'Change note (optional)', placeholder: 'Leave blank to record "Initial version"' }
              : { label: view ? 'Change note' : 'Change note *', placeholder: view ? '' : 'Why is this version being created? e.g. Limit extension to 3–6 months' })}
          </Tooltip>
          <Stack direction="row" gap={1} sx={{ pt: 0.25, flexShrink: 0, justifyContent: 'flex-end' }}>
            {view
              ? <Button variant="outlined" onClick={onClose}>Close</Button>
              : <><Button onClick={onClose}>Cancel</Button>
                <Button variant="contained" onClick={handleSubmit(submit, invalid)} disabled={isSubmitting}>
                  {isSubmitting ? 'Saving…' : 'Save as draft'}
                </Button></>}
          </Stack>
        </Stack>
      </DialogActions>
    </Dialog>
  );
}

function DetailsDialog({ scheme, onClose, onSaved }: { scheme: Scheme; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(scheme.name);
  const [description, setDescription] = useState(scheme.description || '');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      await api.put(`/schemes/${scheme.id}`, { name, description });
      onSaved();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>Edit scheme details</DialogTitle>
      <DialogContent dividers>
        <ErrorAlert error={error} />
        <Stack gap={2}>
          <TextField label="Scheme code" value={scheme.code} disabled helperText="Code and type cannot be changed" />
          <TextField label="Scheme type" value={scheme.scheme_type} disabled />
          <Tooltip title={HELP.name?.tip} placement="top-start" arrow enterDelay={300}>
            <TextField label="Scheme name" value={name} onChange={(e) => setName(e.target.value)} required
              error={name.trim().length < 3} helperText={name.trim().length < 3 ? 'At least 3 characters' : HELP.name?.hint} />
          </Tooltip>
          <Tooltip title={HELP.description?.tip} placement="top-start" arrow enterDelay={300}>
            <TextField label="Description" value={description} onChange={(e) => setDescription(e.target.value)} multiline minRows={2}
              helperText="Optional" />
          </Tooltip>
          <Typography variant="caption" color="text.secondary">
            To change the scheme rules, close this and use Edit on a version.
          </Typography>
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" onClick={save} disabled={saving || name.trim().length < 3}>Save</Button>
      </DialogActions>
    </Dialog>
  );
}

export default function SchemesPage() {
  const [schemes, setSchemes] = useState<Scheme[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [states, setStates] = useState<State[]>([]);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [mode, setMode] = useState<Mode | null>(null);
  const [details, setDetails] = useState<Scheme | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.get<Scheme[]>('/schemes').then((r) => setSchemes(r.data)).catch((e) => setError(errorMessage(e)));
  }, []);
  useEffect(() => {
    load();
    api.get<Product[]>('/masters/products').then((r) => setProducts(r.data));
    api.get<State[]>('/masters/states').then((r) => setStates(r.data));
    api.get<Branch[]>('/masters/branches').then((r) => setBranches(r.data)).catch(() => undefined);
  }, [load]);

  const activate = async (v: SchemeVersion) => {
    if (!window.confirm(`Activate version ${v.version_no}? The current active version will be retired. Existing proposals keep their original version.`)) return;
    try { await api.post(`/schemes/versions/${v.id}/activate`); load(); } catch (e) { setError(errorMessage(e)); }
  };
  const toggle = async (sc: Scheme) => {
    try { await api.post(`/schemes/${sc.id}/status`, { is_active: !sc.is_active }); load(); } catch (e) { setError(errorMessage(e)); }
  };
  const remove = async (sc: Scheme) => {
    if (!window.confirm(`Delete scheme "${sc.name}" (${sc.code})? It will no longer be available for new simulations. Saved simulations keep their original rules.`)) return;
    try { await api.delete(`/schemes/${sc.id}`); setError(null); load(); } catch (e) { setError(errorMessage(e)); }
  };

  return (
    <Box>
      <PageHeader title="Scheme configuration" subtitle="Version-controlled business rules. Active versions are immutable."
        actions={<Button variant="contained" startIcon={<AddIcon />} onClick={() => setMode({ kind: 'new' })}>New scheme</Button>} />
      <ErrorAlert error={error} />
      {schemes.map((sc) => {
        const active = sc.versions.find((v) => v.status === 'ACTIVE');
        const draft = sc.versions.find((v) => v.status === 'DRAFT');
        return (
          <Accordion key={sc.id} disableGutters>
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Stack direction="row" gap={1} alignItems="center" sx={{ width: '100%' }}>
                <Typography sx={{ fontWeight: 600 }}>{sc.name}</Typography>
                <Chip size="small" label={sc.scheme_type} color={sc.scheme_type === 'RESCHEDULING' ? 'primary' : 'secondary'} />
                <Chip size="small" label={sc.is_active ? 'Enabled' : 'Disabled'} color={sc.is_active ? 'success' : 'default'} />
                {active && <Typography variant="caption" color="text.secondary">Active v{active.version_no}</Typography>}
                {draft && <Chip size="small" variant="outlined" label={`Draft v${draft.version_no} pending activation`} />}
              </Stack>
            </AccordionSummary>
            <AccordionDetails>
              {sc.description && <Typography variant="body2" sx={{ mb: 1 }}>{sc.description}</Typography>}
              <Stack direction="row" gap={1} sx={{ mb: 1 }}>
                {!draft && (
                  <Tooltip title="Create a new draft version, pre-filled with the active rules" arrow>
                    <Button size="small" variant="outlined" onClick={() => setMode({ kind: 'version', scheme: sc, base: active })}>New version</Button>
                  </Tooltip>)}
                {draft && <Button size="small" variant="outlined" onClick={() => setMode({ kind: 'edit', scheme: sc, version: draft })}>Edit draft v{draft.version_no}</Button>}
                {draft && (
                  <Tooltip title="Make this draft the version used for new simulations. The current active version is retired." arrow>
                    <Button size="small" variant="outlined" onClick={() => activate(draft)}>Activate v{draft.version_no}</Button>
                  </Tooltip>)}
                <Tooltip title="Change the scheme name and description" arrow>
                  <Button size="small" startIcon={<EditIcon />} onClick={() => setDetails(sc)}>Edit details</Button>
                </Tooltip>
                <Tooltip title={sc.is_active ? 'Hide this scheme from the simulator' : 'Make this scheme available in the simulator'} arrow>
                  <Button size="small" onClick={() => toggle(sc)}>{sc.is_active ? 'Disable scheme' : 'Enable scheme'}</Button>
                </Tooltip>
                <Button size="small" color="error" sx={{ ml: 'auto' }} onClick={() => remove(sc)}>Delete scheme</Button>
              </Stack>
              {draft && (
                <Alert severity="warning" sx={{ mb: 1, py: 0 }}>
                  Draft v{draft.version_no} is saved but not in use. Click <b>Activate v{draft.version_no}</b> to apply it to new simulations.
                </Alert>
              )}
              <Paper variant="outlined">
                <Table size="small">
                  <TableHead><TableRow><TableCell>Version</TableCell><TableCell>Status</TableCell><TableCell>Created</TableCell><TableCell>Activated</TableCell><TableCell>Change note</TableCell><TableCell>Key rules</TableCell><TableCell /></TableRow></TableHead>
                  <TableBody>
                    {[...sc.versions].reverse().map((v) => (
                      <TableRow key={v.id}>
                        <TableCell>v{v.version_no}</TableCell>
                        <TableCell><StatusChip status={v.status} /></TableCell>
                        <TableCell>{fmtDate(v.created_at)}</TableCell>
                        <TableCell>{fmtDate(v.activated_at)}</TableCell>
                        <TableCell>{v.change_note}</TableCell>
                        <TableCell sx={{ fontSize: 12 }}>
                          Addl. tenure: {v.config.min_additional_tenure ?? '—'}–{v.config.max_additional_tenure ?? '—'} months
                          {(v.config.min_emi || v.config.max_emi) && ` · EMI ₹${v.config.min_emi ?? '—'}–₹${v.config.max_emi ?? '—'}`}
                          {' · '}Rate: {v.config.interest_rate_mode}
                          {v.config.interest_rate_value ? ` ${v.config.interest_rate_value}` : ''}
                          {sc.scheme_type === 'RESTRUCTURING' && ` · Capitalise: ${v.config.eligible_components.join(', ') || 'none'}`}
                          {v.config.dpd_max != null && ` · DPD ≤ ${v.config.dpd_max}`}
                          {v.config.allow_reduced_emi && ` · Reduced EMI ≤ ${v.config.max_reduced_emi_months ?? '—'} months`}
                          {v.config.allow_moratorium && ` · Moratorium ≤ ${v.config.max_moratorium_months ?? '—'} months (interest capitalised)`}
                          {v.config.review_sla_hours != null && ` · Review SLA ${v.config.review_sla_hours} h`}
                        </TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>
                          <Button size="small" onClick={() => setMode({ kind: 'view', scheme: sc, version: v })}>View</Button>
                          {v.status === 'DRAFT' ? (
                            <Button size="small" startIcon={<EditIcon />} onClick={() => setMode({ kind: 'edit', scheme: sc, version: v })}>Edit</Button>
                          ) : (
                            <Tooltip title={draft ? `Finish or activate draft v${draft.version_no} first` : 'Active and retired versions are immutable: this opens a new draft version pre-filled with these rules'}>
                              <span>
                                <Button size="small" startIcon={<EditIcon />} disabled={Boolean(draft)}
                                  onClick={() => setMode({ kind: 'version', scheme: sc, base: v })}>Edit</Button>
                              </span>
                            </Tooltip>
                          )}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </Paper>
            </AccordionDetails>
          </Accordion>
        );
      })}
      {details && <DetailsDialog scheme={details} onClose={() => setDetails(null)} onSaved={() => { setDetails(null); load(); }} />}
      {mode && <SchemeDialog mode={mode} products={products} states={states} branches={branches} onClose={() => setMode(null)} onSaved={() => { setMode(null); load(); }} />}
    </Box>
  );
}
