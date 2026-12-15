import {
  Alert, Box, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Divider,
  FormControlLabel, InputAdornment, MenuItem, Paper, Stack, TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography,
} from '@mui/material';
import SaveIcon from '@mui/icons-material/BookmarkAddOutlined';
import DeleteIcon from '@mui/icons-material/DeleteOutline';
import ResetIcon from '@mui/icons-material/RestartAlt';
import { ReactNode, useEffect, useMemo, useRef, useState } from 'react';
import UploadIcon from '@mui/icons-material/UploadFileOutlined';
import { api, errorMessage } from '../../api/client';
import type { Branch, CriteriaPreset, DpdBucket, FilterOptions, LoanCriteria, Product } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import MultiPick from './MultiPick';
import { fmtDate, groupIndian, inr, placeName, titleCase } from '../../utils/format';
import { branchLabel, branchesLabel } from '../../utils/branches';

export const DPD_BUCKETS: DpdBucket[] = ['0', '1-30', '31-60', '61-90', '90+'];

/** Defaults: loans already with a proposal in progress, already restructured, or with data flags are left out. */
export const DEFAULT_CRITERIA: LoanCriteria = { exclude_in_progress: true, exclude_restructured: true, exclude_flagged: true };

/** The criteria without empty values, as sent to the API and stored in saved criteria. */
export function cleanCriteria(c: LoanCriteria): LoanCriteria {
  const out: Record<string, unknown> = {};
  Object.entries(c).forEach(([k, v]) => {
    if (v === undefined || v === null || v === '' || (Array.isArray(v) && v.length === 0)) return;
    out[k] = v;
  });
  return out as LoanCriteria;
}

type RangeKey = [keyof LoanCriteria, keyof LoanCriteria];

/** `minOnly`: a single "at least" box; the upper key is always cleared. */
/** `chip`: the short name used in the active-filter chips. */
const RANGES: { keys: RangeKey; label: string; chip: string; unit: string; money?: boolean; int?: boolean; hint?: string; minOnly?: boolean }[] = [
  { keys: ['pos_min', 'pos_max'], label: 'Minimum POS (incl. overdue)', chip: 'POS', unit: '₹', money: true, minOnly: true },
  { keys: ['dpd_min', 'dpd_max'], label: 'DPD (days past due)', chip: 'DPD', unit: 'days', int: true },
  { keys: ['emis_pending_min', 'emis_pending_max'], label: 'Minimum EMIs pending (future)', chip: 'EMIs pending', unit: 'EMIs', int: true, minOnly: true },
];

const LISTS: { key: keyof LoanCriteria; label: string; opt: keyof FilterOptions }[] = [
  { key: 'npa_flags', label: 'NPA flag', opt: 'npa_flags' },
  { key: 'nach_flags', label: 'NACH', opt: 'nach_flags' },
];

const EXCLUSIONS: { key: 'exclude_in_progress' | 'exclude_restructured' | 'exclude_flagged'; label: string; hint: string }[] = [
  { key: 'exclude_in_progress', label: 'Leave out loans with a proposal in progress', hint: 'Submitted, under review, approved or communicated' },
  { key: 'exclude_flagged', label: 'Leave out loans that cannot be simulated', hint: 'Zero balance (POS) or no future EMIs left' },
];

const NUM = /^\d*(\.\d{0,2})?$/;

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Box>
      <Typography variant="overline" color="text.secondary" sx={{ lineHeight: 2 }}>{title}</Typography>
      {/* the same two columns in every group, so the box edges line up down the card */}
      <Box sx={{ display: 'grid', columnGap: 3, rowGap: 2, gridTemplateColumns: { xs: '1fr', md: 'repeat(2, minmax(0, 1fr))' } }}>{children}</Box>
    </Box>
  );
}

function Range({ label, unit, money, int, hint, minOnly, lo, hi, onChange }: {
  label: string; unit: string; money?: boolean; int?: boolean; hint?: string; minOnly?: boolean;
  lo: unknown; hi: unknown; onChange: (lo: string | number | undefined, hi: string | number | undefined) => void;
}) {
  const parse = (s: string) => (s === '' ? undefined : int ? Number(s) : s);
  const ok = (s: string) => (int ? /^\d*$/.test(s) : NUM.test(s));
  const bad = !minOnly && lo !== undefined && hi !== undefined && Number(lo) > Number(hi);
  const adorn = unit === '₹'
    ? { startAdornment: <InputAdornment position="start">₹</InputAdornment> }
    : { endAdornment: <InputAdornment position="end">{unit}</InputAdornment> };
  if (minOnly) {
    return (
      <Box>
        <Typography variant="body2" sx={{ mb: 0.5 }}>{label}</Typography>
        <TextField size="small" fullWidth placeholder={money ? 'e.g. 50,000' : 'e.g. 6'} value={money ? groupIndian(lo) : lo ?? ''}
          InputProps={adorn} inputProps={{ inputMode: int ? 'numeric' : 'decimal', 'aria-label': label }}
          onChange={(e) => {
            const s = e.target.value.replace(/,/g, '').trim();
            if (ok(s)) onChange(parse(s), undefined);
          }} />
        <Typography variant="caption" color="text.secondary">
          {lo !== undefined && lo !== ''
            ? `Loans with ${money ? inr(String(lo)) : `${lo} ${unit}`} or more`
            : `Leave empty for any ${money ? 'amount' : 'number'}`}
        </Typography>
      </Box>
    );
  }
  return (
    <Box>
      <Typography variant="body2" sx={{ mb: 0.5 }}>{label}</Typography>
      <Stack direction="row" gap={1}>
        {(['Min', 'Max'] as const).map((which) => {
          const v = which === 'Min' ? lo : hi;
          return (
            // "From"/"To" sit inside the box (no floating label), so these boxes line up with their neighbours
            <TextField key={which} size="small" placeholder={which === 'Min' ? 'e.g. 0' : 'e.g. 90'}
              value={money ? groupIndian(v) : v ?? ''} sx={{ flex: 1, minWidth: 130 }} error={bad}
              InputProps={{
                startAdornment: <InputAdornment position="start"><Typography variant="body2" color="text.secondary">{which === 'Min' ? 'From' : 'To'}{unit === '₹' ? ' ₹' : ''}</Typography></InputAdornment>,
                ...(unit === '₹' ? {} : { endAdornment: <InputAdornment position="end">{unit}</InputAdornment> }),
              }}
              inputProps={{ inputMode: 'decimal', 'aria-label': `${label} ${which === 'Min' ? 'from' : 'to'}`, style: { minWidth: 0 } }}
              onChange={(e) => {
                const s = e.target.value.replace(/,/g, '').trim();
                if (!ok(s)) return;
                if (which === 'Min') onChange(parse(s), hi as string | number | undefined);
                else onChange(lo as string | number | undefined, parse(s));
              }} />
          );
        })}
      </Stack>
      <Typography variant="caption" color={bad ? 'error' : 'text.secondary'}>
        {bad ? '"From" is more than "To"' : hint ?? (money && (lo || hi) ? `${lo ? inr(String(lo)) : 'any'} – ${hi ? inr(String(hi)) : 'any'}` : lo !== undefined || hi !== undefined ? `${lo ?? 'any'} to ${hi ?? 'any'} ${unit}` : `Leave empty for any ${unit}`)}
      </Typography>
    </Box>
  );
}

function nachLabel(value: string) {
  return value === 'Y' ? 'Yes' : value === 'N' ? 'No' : value;
}

/** The active criteria in words, each with the patch that clears it. */
export function criteriaChips(value: LoanCriteria, branches: Branch[], products: Product[]) {
  const chips: { label: string; clear: Partial<LoanCriteria> }[] = [];
  RANGES.forEach(({ keys: [lo, hi], chip, unit, money, minOnly }) => {
    const a = value[lo], b = value[hi];
    const has = (v: unknown) => v !== undefined && v !== null && v !== '';
    if (!has(a) && !has(b)) return;
    const f = (v: unknown) => (money ? inr(String(v)) : String(v));
    const u = money ? '' : ` ${unit}`;
    const text = minOnly || !has(b) ? `${chip} ≥ ${f(a)}${u}` : !has(a) ? `${chip} ≤ ${f(b)}${u}` : `${chip} ${f(a)}–${f(b)}${u}`;
    chips.push({ label: text, clear: { [lo]: undefined, [hi]: undefined } });
  });
  if (value.states?.length) chips.push({ label: `State: ${value.states.join(', ')}`, clear: { states: [] } });
  if (value.branch_ids?.length) chips.push({
    label: `Branch: ${value.branch_ids.map((id) => branches.find((b) => b.id === id)?.name ?? id).join(', ')}`, clear: { branch_ids: [] },
  });
  if (value.product_ids?.length) chips.push({
    label: `Product: ${value.product_ids.map((id) => products.find((p) => p.id === id)?.code ?? id).join(', ')}`, clear: { product_ids: [] },
  });
  LISTS.forEach(({ key, label }) => {
    const v = value[key] as string[] | undefined;
    if (v?.length) {
      const labels = key === 'nach_flags' ? v.map(nachLabel) : v;
      chips.push({ label: `${label}: ${labels.join(', ')}`, clear: { [key]: [] } });
    }
  });
  if (value.loan_numbers?.length) chips.push({ label: `${value.loan_numbers.length} listed loan number(s)`, clear: { loan_numbers: [] } });
  if (value.loan_ids?.length) chips.push({ label: `${value.loan_ids.length} chosen loan(s)`, clear: { loan_ids: [] } });
  EXCLUSIONS.forEach(({ key, label }) => {
    if (value[key] === false) chips.push({ label: label.replace('Leave out', 'Including').replace('loans with', 'with'), clear: { [key]: true } });
  });
  return chips;
}

/** Loan-selection criteria for a bulk simulation, with the organisation's saved criteria. */
/** Split pasted or uploaded text into loan numbers: any token with a digit (drops headers such as "Loan_No"). */
function parseLoanNumbers(text: string): string[] {
  return Array.from(new Set(text.split(/[\s,;|"'\t]+/).map((s) => s.trim()).filter((s) => s && s.length <= 40 && /\d/.test(s))));
}

const hasList = (c: LoanCriteria) => Boolean(c.loan_numbers?.length || c.loan_ids?.length);

/** Only the "Leave out" switches of the criteria. */
function exclusionsOf(c: LoanCriteria): LoanCriteria {
  return { exclude_in_progress: c.exclude_in_progress, exclude_restructured: c.exclude_restructured, exclude_flagged: c.exclude_flagged };
}

export default function LoanCriteriaPanel({ value, onChange, matched }: {
  value: LoanCriteria; onChange: (c: LoanCriteria) => void; /** loans the current criteria select (live count) */ matched?: number;
}) {
  const { user } = useAuth();
  const locked = Boolean(user?.role.branch_restricted);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [opts, setOpts] = useState<FilterOptions | null>(null);
  const [presets, setPresets] = useState<CriteriaPreset[]>([]);
  const [presetId, setPresetId] = useState<number | ''>('');
  const [dialog, setDialog] = useState<null | 'new' | 'update'>(null);
  const [pname, setPname] = useState('');
  const [pdesc, setPdesc] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [lanText, setLanText] = useState((value.loan_numbers ?? []).join('\n'));
  const [mode, setMode] = useState<'criteria' | 'list'>(() => (hasList(value) ? 'list' : 'criteria'));
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.get<Branch[]>('/masters/branches').then((r) => setBranches(r.data)).catch(() => undefined);
    api.get<Product[]>('/masters/products').then((r) => setProducts(r.data)).catch(() => undefined);
    api.get<FilterOptions>('/simulation-batches/filter-options').then((r) => setOpts(r.data)).catch(() => undefined);
    loadPresets();
  }, []);
  useEffect(() => { setLanText((value.loan_numbers ?? []).join('\n')); }, [value.loan_numbers?.join('|')]);

  const loadPresets = () => api.get<CriteriaPreset[]>('/simulation-criteria-presets').then((r) => setPresets(r.data))
    .catch((e) => setError(errorMessage(e)));

  const set = (patch: Partial<LoanCriteria>) => onChange({ ...value, ...patch });
  const states = useMemo(() => Array.from(new Set(branches.map((b) => b.state))).sort(), [branches]);
  const visibleBranches = value.states?.length ? branches.filter((b) => value.states!.includes(b.state)) : branches;
  const preset = presets.find((p) => p.id === presetId);

  const loadPreset = (id: number | '') => {
    setPresetId(id);
    setInfo(null);
    const p = presets.find((x) => x.id === id);
    if (p) {
      // Criteria no longer offered here are dropped from older saved criteria,
      // so they cannot filter loans without being shown.
      const {
        manufacturers: _m, vehicle_conditions: _v, emis_paid_min: _a, emis_paid_max: _b,
        vintage_min: _c, vintage_max: _d, rate_min: _e, rate_max: _f, dpd_buckets: _g, npa_sub_classes: _h,
        overdue_min: _i, overdue_max: _j, emi_min: _k, emi_max: _l, pos_max: _n, emis_pending_max: _o, ...rest
      } = p.criteria;
      onChange({ ...DEFAULT_CRITERIA, ...rest });
      setMode(hasList(rest) ? 'list' : 'criteria');
      if (locked && (p.criteria.branch_ids?.length || p.criteria.states?.length)) {
        setInfo(`"${p.name}" covers other branches too; only loans of ${branchesLabel(user, 'your branch')} are included for you.`);
      }
    }
  };

  const savePreset = async () => {
    setError(null);
    try {
      const body = { name: pname.trim(), description: pdesc.trim() || null, criteria: cleanCriteria(value) };
      const r = dialog === 'update' && preset
        ? await api.put<CriteriaPreset>(`/simulation-criteria-presets/${preset.id}`, body)
        : await api.post<CriteriaPreset>('/simulation-criteria-presets', body);
      await loadPresets();
      setPresetId(r.data.id);
      setDialog(null);
      setInfo(`Saved "${r.data.name}". Everyone who runs bulk simulations can now use it.`);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const deletePreset = async () => {
    if (!preset || !window.confirm(`Delete the saved criteria "${preset.name}" for everyone?`)) return;
    try {
      await api.delete(`/simulation-criteria-presets/${preset.id}`);
      setPresetId('');
      await loadPresets();
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const chips = criteriaChips(value, branches, products);
  const filterChips = criteriaChips({ ...value, loan_numbers: [], loan_ids: [] }, branches, products)
    .filter((c) => !EXCLUSIONS.some((x) => x.key in c.clear));

  /** Filters and a loan list would intersect, which is easy to misread: one way at a time. */
  const switchMode = (m: 'criteria' | 'list') => {
    if (m === mode) return;
    if (m === 'list') {
      if (filterChips.length && !window.confirm(`Clear the ${filterChips.length} filter(s) set and choose loans by number instead?`)) return;
      onChange({ ...exclusionsOf(value), loan_numbers: value.loan_numbers, loan_ids: value.loan_ids });
    } else {
      if (hasList(value) && !window.confirm('Clear the listed loan numbers and choose loans by filters instead?')) return;
      onChange({ ...value, loan_numbers: [], loan_ids: [] });
      setLanText('');
    }
    setPresetId('');
    setMode(m);
  };

  const applyList = (text: string) => {
    const list = parseLoanNumbers(text);
    setLanText(list.join('\n'));
    set({ loan_numbers: list });
  };

  const upload = async (f: File | undefined) => {
    if (!f) return;
    if (/\.xlsx?$/i.test(f.name)) {
      setError('Excel files cannot be read here: in Excel use File › Save As › CSV, or copy the loan number column and paste it.');
      return;
    }
    const found = parseLoanNumbers(await f.text());
    if (!found.length) { setError(`No loan numbers found in ${f.name}.`); return; }
    applyList(`${lanText}\n${found.join('\n')}`);
    setInfo(`Added ${found.length.toLocaleString('en-IN')} loan number(s) from ${f.name}.`);
  };
  const listed = value.loan_numbers?.length ?? 0;
  // a preset that narrows nothing would just mean "the whole book"
  const canSave = filterChips.length > 0 || hasList(value);

  return (
    <Paper sx={{ p: 2 }}>
      <Stack direction="row" alignItems="center" sx={{ mb: 1.5 }}>
        <Typography variant="h6" sx={{ flex: 1 }}>Which loans?</Typography>
        {chips.length > 0 && (
          <Button size="small" startIcon={<ResetIcon />}
            onClick={() => { setPresetId(''); setLanText(''); setMode('criteria'); onChange({ ...DEFAULT_CRITERIA }); }}>
            Reset all filters
          </Button>
        )}
      </Stack>
      {/* wraps: on a narrow card the saved-criteria controls move to their own full-width line instead of overflowing */}
      <Stack direction="row" flexWrap="wrap" gap={1.5} alignItems="center" sx={{ mb: 1.5 }}>
        <ToggleButtonGroup exclusive size="small" color="primary" value={mode} onChange={(_, m) => m && switchMode(m)}
          aria-label="How to choose loans" sx={{ flexShrink: 0 }}>
          <ToggleButton value="criteria">Filter by criteria</ToggleButton>
          <ToggleButton value="list">Paste or upload loan numbers</ToggleButton>
        </ToggleButtonGroup>
        <Stack direction="row" gap={1} alignItems="center" sx={{ flex: '1 1 380px', minWidth: 0 }}>
        <TextField select size="small" label="Saved criteria (organisation)" value={presetId} sx={{ flex: 1, minWidth: 160 }}
          onChange={(e) => loadPreset(e.target.value === '' ? '' : Number(e.target.value))}>
          <MenuItem value=""><em>None – set criteria below</em></MenuItem>
          {presets.map((p) => (
            <MenuItem key={p.id} value={p.id}>
              <Box>
                <Typography variant="body2">{p.name}</Typography>
                <Typography variant="caption" color="text.secondary">
                  {p.created_by} · updated {fmtDate(p.updated_at)}{p.description ? ` · ${p.description}` : ''}
                </Typography>
              </Box>
            </MenuItem>
          ))}
        </TextField>
        <Stack direction="row" gap={1} sx={{ flexShrink: 0 }}>
          <Tooltip title={canSave ? 'Save these criteria for everyone in the organisation' : 'Add at least one filter (or loan numbers) to save criteria'}>
            <span>
              <Button variant="outlined" startIcon={<SaveIcon />} disabled={!canSave} sx={{ whiteSpace: 'nowrap' }}
                onClick={() => { setPname(''); setPdesc(''); setDialog('new'); }}>Save criteria</Button>
            </span>
          </Tooltip>
          {preset?.can_edit && (
            <>
              <Button variant="outlined" disabled={!canSave} onClick={() => { setPname(preset.name); setPdesc(preset.description ?? ''); setDialog('update'); }}>Update</Button>
              <Tooltip title="Delete these saved criteria"><Button color="error" onClick={deletePreset} aria-label="Delete saved criteria"><DeleteIcon fontSize="small" /></Button></Tooltip>
            </>
          )}
        </Stack>
        </Stack>
      </Stack>
      {error && <Alert severity="error" sx={{ mb: 1.5 }} onClose={() => setError(null)}>{error}</Alert>}
      {info && <Alert severity="info" sx={{ mb: 1.5 }} onClose={() => setInfo(null)}>{info}</Alert>}

      <Stack direction="row" gap={0.75} flexWrap="wrap" alignItems="center" sx={{ mb: 2, minHeight: 32 }}>
        {chips.length === 0
          ? <Typography variant="body2" color="warning.main">No filters yet: every loan{locked ? ` of ${branchesLabel(user, 'your branch')}` : ' in the book'} is selected.</Typography>
          : chips.map((c) => <Chip key={c.label} size="small" label={c.label} onDelete={() => set(c.clear)} />)}
        {locked && <Chip size="small" variant="outlined" color="info" label={`Branch: ${branchesLabel(user)} (your access)`} />}
      </Stack>

      <Stack gap={2} divider={<Divider flexItem />}>
        {mode === 'criteria' && <Group title="POS and EMIs">
          {[RANGES[0], RANGES[2]].map((r) => (
            <Range key={r.label} {...r} lo={value[r.keys[0]]} hi={value[r.keys[1]]}
              onChange={(a, b) => set({ [r.keys[0]]: a, [r.keys[1]]: b })} />
          ))}
        </Group>}
        {mode === 'criteria' && <Group title="Delinquency">
          <Range {...RANGES[1]} lo={value.dpd_min} hi={value.dpd_max} onChange={(a, b) => set({ dpd_min: a as number, dpd_max: b as number })} />
          {LISTS.slice(0, 1).map((l) => (
            // label above the box, like the DPD range beside it, so both boxes line up
            <Box key={l.key}>
              <Typography variant="body2" sx={{ mb: 0.5 }}>{l.label}</Typography>
              <MultiPick label="" options={opts?.[l.opt] ?? []} value={(value[l.key] as string[]) ?? []}
                getLabel={(s) => s} getKey={(s) => s} onChange={(v) => set({ [l.key]: v })} />
            </Box>
          ))}
        </Group>}
        {mode === 'criteria' && <Group title="Location and product">
          {!locked && (
            <>
              <MultiPick label="State" options={states} value={value.states ?? []} getLabel={placeName} getKey={(s) => s}
                onChange={(v) => set({
                  states: v,
                  // a branch outside the chosen states would select nothing
                  branch_ids: (value.branch_ids ?? []).filter((id) => !v.length || v.includes(branches.find((b) => b.id === id)?.state ?? '')),
                })} />
              <MultiPick label="Hub branch" options={visibleBranches} value={branches.filter((b) => value.branch_ids?.includes(b.id))}
                getLabel={branchLabel} getKey={(b) => b.id}
                onChange={(v) => set({ branch_ids: v.map((b) => b.id) })} />
            </>
          )}
          <MultiPick label="Product" options={products} value={products.filter((p) => value.product_ids?.includes(p.id))}
            getLabel={(p) => (p.code.toUpperCase() !== p.name.replace(/\s+/g, '').toUpperCase() ? `${titleCase(p.name)} (${p.code})` : titleCase(p.name))} getKey={(p) => p.id}
            onChange={(v) => set({ product_ids: v.map((p) => p.id) })} />
          {[LISTS[1]].map((l) => (
            <MultiPick key={l.key} label={l.label} options={opts?.[l.opt] ?? []} value={(value[l.key] as string[]) ?? []}
                getLabel={nachLabel} getKey={(s) => s} onChange={(v) => set({ [l.key]: v })} />
          ))}
        </Group>}
        {mode === 'list' && (
          <Box>
            <Stack direction="row" alignItems="center" sx={{ mb: 0.5 }}>
              <Typography variant="overline" color="text.secondary" sx={{ flex: 1 }}>Loan numbers</Typography>
              <input ref={fileRef} type="file" accept=".csv,.txt,text/csv,text/plain" hidden
                onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ''; }} />
              <Button size="small" startIcon={<UploadIcon />} onClick={() => fileRef.current?.click()}>Upload CSV / text file</Button>
              {listed > 0 && <Button size="small" onClick={() => applyList('')}>Clear list</Button>}
            </Stack>
            <TextField multiline minRows={5} maxRows={14} fullWidth size="small" value={lanText}
              placeholder="Paste loan numbers, one per line or separated by commas (a column copied from Excel works)"
              inputProps={{ 'aria-label': 'Loan numbers' }}
              onChange={(e) => setLanText(e.target.value)} onBlur={() => applyList(lanText)} />
            <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 0.5 }}>
              {listed
                ? <>{listed.toLocaleString('en-IN')} loan number(s) listed
                    {matched !== undefined && <> · <b>{matched.toLocaleString('en-IN')}</b> will be simulated</>}
                    {matched !== undefined && matched < listed && ' (the rest are not found, outside your branch access, or left out by the rules below)'}.</>
                : 'Only the listed loans are simulated: the filters are not used. The "Leave out" rules below still apply.'}
            </Typography>
            {value.loan_ids?.length ? (
              <Alert severity="info" sx={{ mt: 1 }} action={<Button size="small" onClick={() => set({ loan_ids: [] })}>Clear</Button>}>
                {value.loan_ids.length} loan(s) chosen on the Loan Accounts page.
              </Alert>
            ) : null}
            {filterChips.length > 0 && (
              <Alert severity="warning" sx={{ mt: 1 }}>
                The listed loans are also narrowed by: {filterChips.map((c) => c.label).join('; ')}. Remove those chips above to simulate every listed loan.
              </Alert>
            )}
          </Box>
        )}
        <Box>
          <Typography variant="overline" color="text.secondary">Leave out</Typography>
          <Box sx={{ display: 'grid', gap: 0.5, gridTemplateColumns: { xs: '1fr', md: '1fr 1fr 1fr' } }}>
            {EXCLUSIONS.map((x) => (
              <FormControlLabel key={x.key} sx={{ alignItems: 'flex-start', mr: 1 }}
                control={<Checkbox size="small" sx={{ pt: 0.25 }} checked={value[x.key] !== false} onChange={(e) => set({ [x.key]: e.target.checked })} />}
                label={(
                  <Box>
                    <Typography variant="body2">{x.label}</Typography>
                    <Typography variant="caption" color="text.secondary">{x.hint}</Typography>
                  </Box>
                )} />
            ))}
          </Box>
        </Box>
      </Stack>

      <Dialog open={dialog !== null} onClose={() => setDialog(null)} fullWidth maxWidth="sm">
        <DialogTitle>{dialog === 'update' ? 'Update saved criteria' : 'Save criteria'}</DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Saved criteria are shared with everyone in the organisation who runs bulk simulations. Only you
            (or an administrator) can change or delete them. Branch access still applies when someone uses them.
          </Typography>
          <TextField autoFocus fullWidth label="Name" value={pname} onChange={(e) => setPname(e.target.value)} sx={{ mb: 2 }}
            placeholder="e.g. Maharashtra – 61-90 DPD – POS above 5 lakh" inputProps={{ maxLength: 100 }} />
          <TextField fullWidth label="Description (optional)" value={pdesc} onChange={(e) => setPdesc(e.target.value)}
            inputProps={{ maxLength: 300 }} />
          <Stack direction="row" gap={0.5} flexWrap="wrap" sx={{ mt: 2 }}>
            {chips.map((c) => <Chip key={c.label} size="small" label={c.label} />)}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDialog(null)}>Cancel</Button>
          <Button variant="contained" disabled={pname.trim().length < 2} onClick={savePreset}>Save</Button>
        </DialogActions>
      </Dialog>
    </Paper>
  );
}
