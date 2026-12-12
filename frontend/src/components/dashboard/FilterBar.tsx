import { Button, Chip, IconButton, Paper, Stack, TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography } from '@mui/material';
import { CsvPick } from '../bulk/MultiPick';
import RefreshIcon from '@mui/icons-material/Refresh';
import PdfIcon from '@mui/icons-material/PictureAsPdfOutlined';
import { useEffect, useState } from 'react';
import { api } from '../../api/client';
import type { Branch, Product } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { fmtDate, fmtDateTime, placeName, titleCase } from '../../utils/format';
import { DashboardFilters, Dimension, isDefault, PeriodKey, periodRange, PERIODS } from './useDashboardFilters';
import { branchesLabel } from '../../utils/branches';

interface Props {
  filters: DashboardFilters;
  onChange: (patch: Partial<DashboardFilters>) => void;
  onReset: () => void;
  onRefresh: () => void;
  onExport?: () => void;
  updatedAt?: string;
  busy?: boolean;
}

/** A period button's tooltip with the exact dates it covers, e.g. "This financial year · 01 Apr 2026 – 11 Dec 2026". */
function rangeTitle(key: PeriodKey, title: string): string {
  if (key === 'all' || key === 'custom') return title;
  const r = periodRange({ period: key });
  return r.date_from && r.date_to ? `${title} · ${fmtDate(r.date_from)} – ${fmtDate(r.date_to)}` : title;
}

/** One row of filters above the dashboard: period presets first, then the dimensions. */
export default function FilterBar({ filters, onChange, onReset }: Pick<Props, 'filters' | 'onChange' | 'onReset'>) {
  const { user } = useAuth();
  const branchLocked = Boolean(user?.role.branch_restricted);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [products, setProducts] = useState<Product[]>([]);

  useEffect(() => {
    api.get<Branch[]>('/masters/branches').then((r) => setBranches(r.data)).catch(() => undefined);
    api.get<Product[]>('/masters/products').then((r) => setProducts(r.data)).catch(() => undefined);
  }, []);

  const states = Array.from(new Set(branches.map((b) => b.state))).sort();
  const list = (k: Dimension) => (filters[k] ? filters[k]!.split(',') : []);
  const pickedStates = list('state');
  const visibleBranches = pickedStates.length ? branches.filter((b) => pickedStates.includes(b.state)) : branches;
  const SCHEMES: [string, string][] = [['RESCHEDULING', 'Rescheduling'], ['RESTRUCTURING', 'Restructuring']];

  // Several values per dimension, kept in the URL comma-separated; nothing picked = all.
  // With nothing picked the label itself says "All …", so an unfiltered dropdown reads as a state, not a field name.
  // The dropdowns share the row and shrink so all four and Reset fit on one line.
  const select = (key: Dimension, label: string, allLabel: string, options: [string, string][]) => (
    <CsvPick label={filters[key] ? label : allLabel} options={options} value={filters[key] || ''}
      sx={{ flex: '1 1 150px', minWidth: 140, maxWidth: 220 }}
      onChange={(v) => {
        const patch: Partial<DashboardFilters> = { [key]: v || undefined };
        if (key === 'state' && v) {
          // a branch outside the chosen states would select nothing
          const st = v.split(',');
          const keep = list('branch_id').filter((id) => st.includes(branches.find((b) => String(b.id) === id)?.state ?? ''));
          patch.branch_id = keep.join(',') || undefined;
        }
        onChange(patch);
      }} />
  );

  const names = (k: Dimension, label: (v: string) => string | undefined) => list(k).map((v) => label(v) ?? v).join(', ');
  const named = [
    filters.state && `State: ${names('state', placeName)}`,
    filters.branch_id && `Branch: ${names('branch_id', (id) => placeName(branches.find((b) => String(b.id) === id)?.name) || undefined)}`,
    branchLocked && `Branch: ${branchesLabel(user)}`,
    filters.product_id && `Product: ${names('product_id', (id) => titleCase(products.find((p) => String(p.id) === id)?.name) || undefined)}`,
    filters.scheme_type && `Scheme: ${names('scheme_type', (s) => SCHEMES.find(([v]) => v === s)?.[1])}`,
  ].filter(Boolean);

  return (
    <>
    <Typography className="print-only" variant="body2" color="text.secondary" sx={{ mb: 2 }}>
      {named.length ? named.join(' · ') : 'All branches, products and schemes'}
      {' · '}Printed {fmtDateTime(new Date())}
      {user ? ` by ${user.full_name}` : ''}
    </Typography>
    <Paper className="no-print" sx={{ p: 1.5, mb: 2, borderRadius: 1.5 }}>
      <Stack direction="row" alignItems="center" gap={1.25} flexWrap="wrap">
        <ToggleButtonGroup size="small" exclusive value={filters.period} aria-label="Period"
          onChange={(_, v: PeriodKey | null) => v && onChange({ period: v })}>
          {PERIODS.map((p) => (
            <Tooltip key={p.key} title={rangeTitle(p.key, p.title)}>
              <ToggleButton value={p.key} sx={{ px: 1.25, height: 40, fontWeight: 600 }}>{p.label}</ToggleButton>
            </Tooltip>
          ))}
        </ToggleButtonGroup>

        {filters.period === 'custom' && (
          <>
            <TextField type="date" label="From" InputLabelProps={{ shrink: true }} sx={{ width: 150 }} fullWidth={false}
              value={filters.date_from || ''} onChange={(e) => onChange({ date_from: e.target.value || undefined })} />
            <TextField type="date" label="To" InputLabelProps={{ shrink: true }} sx={{ width: 150 }} fullWidth={false}
              value={filters.date_to || ''} onChange={(e) => onChange({ date_to: e.target.value || undefined })} />
          </>
        )}

        {branchLocked ? (
          <Chip label={`Branch: ${branchesLabel(user)}`} variant="outlined" />
        ) : (
          <>
            {select('state', 'State', 'All states', states.map((s) => [s, placeName(s)]))}
            {select('branch_id', 'Branch', 'All branches', visibleBranches.map((b) => [String(b.id), placeName(b.name)]))}
          </>
        )}
        {select('product_id', 'Product', 'All products', products.map((p) => [String(p.id), titleCase(p.name)]))}
        {select('scheme_type', 'Scheme', 'All schemes', SCHEMES)}

        {/* only once something differs from the default view */}
        {!isDefault(filters) && <Button onClick={onReset} sx={{ flexShrink: 0 }}>Reset</Button>}
      </Stack>
    </Paper>
    </>
  );
}

/** Data time, refresh and PDF export: sits in the page header, so the filters keep one row. */
export function DashboardTools({ onRefresh, onExport, updatedAt, busy }: Pick<Props, 'onRefresh' | 'onExport' | 'updatedAt' | 'busy'>) {
  return (
    <Stack direction="row" alignItems="center" gap={0.5} className="no-print">
      {updatedAt && (
        <Typography variant="caption" color="text.secondary">
          Updated {new Date(updatedAt).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}
        </Typography>
      )}
      <Tooltip title="Refresh">
        <span>
          <IconButton onClick={onRefresh} disabled={busy} aria-label="Refresh dashboard"><RefreshIcon /></IconButton>
        </span>
      </Tooltip>
      {onExport && (
        <Tooltip title="Save as PDF or print (A4 landscape)">
          <span>
            <Button variant="outlined" startIcon={<PdfIcon />} onClick={onExport} disabled={busy} sx={{ ml: 0.5 }}>Export PDF</Button>
          </span>
        </Tooltip>
      )}
    </Stack>
  );
}
