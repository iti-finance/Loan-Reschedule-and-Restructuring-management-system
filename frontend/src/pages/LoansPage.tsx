import {
  Alert, Autocomplete, Box, Button, Checkbox, Chip, CircularProgress, createFilterOptions, Dialog, DialogActions, DialogContent, DialogTitle,
  IconButton, ListItemIcon, Menu, MenuItem, Paper, Table, TableBody,
  Tab, TableCell, TableContainer, TableHead, TablePagination, TableRow, TableSortLabel, Tabs, TextField, ToggleButton, ToggleButtonGroup,
  Tooltip, Typography,
} from '@mui/material';
import { alpha, Theme } from '@mui/material/styles';
import SimulateIcon from '@mui/icons-material/CalculateOutlined';
import InfoIcon from '@mui/icons-material/InfoOutlined';
import MoreIcon from '@mui/icons-material/MoreVert';
import AddIcon from '@mui/icons-material/Add';
import DeleteIcon from '@mui/icons-material/DeleteOutline';
import DeleteAllIcon from '@mui/icons-material/DeleteSweepOutlined';
import DownloadIcon from '@mui/icons-material/Download';
import WarningIcon from '@mui/icons-material/WarningAmber';
import { ReactNode, useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { api, download, errorMessage } from '../api/client';
import type { Branch, Loan, Page } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { ErrorAlert, PageHeader } from '../components/common';
import { fmtDate, inr, placeName, titleCase, toNumber } from '../utils/format';

/** Total POS = Loan_Balance (future principal) + O_S_Principal (overdue principal); summed in paise to avoid float drift. */
const paise = (v: string | number | null | undefined) => Math.round(toNumber(v) * 100);
const totalPos = (l: Loan) =>
  (paise(l.principal_outstanding) + paise(l.overdue_components.find((o) => o.component_code === 'OVERDUE_PRINCIPAL')?.amount)) / 100;
/** Text cut to `max` px with an ellipsis; the full text shows on hover. */
const Clip = ({ text, max }: { text: string; max: number }) => (
  <Tooltip title={text} enterDelay={400}>
    <Box component="span" sx={{ display: 'block', maxWidth: max, overflow: 'hidden', textOverflow: 'ellipsis' }}>{text}</Box>
  </Tooltip>
);
// Hub branch search matches the branch name or its code.
const branchSearch = createFilterOptions<Branch>({ stringify: (b) => `${b.name} ${b.code}` });
const FLAG_HELP = 'Flagged = data issue that blocks a reliable simulation: zero principal balance, or no EMIs left to pay.';

/** Key fields only, so the list fits on one screen. Every other field is on the loan's own page (click a row)
 *  and in Export, which keeps the full bulk-upload layout and its field names.
 *  The fields checked before simulating (DPD, POS, EMI) come right after the borrower, so they show without scrolling. */
// `showCustomer` narrows the list to one Customer_Id (used by the Customer Loans count).
// `sort`: the server's sort key for a sortable column (GET /loans?sort=, "-" prefix for descending).
type SortKey = 'customer_loans' | 'total_pos' | 'dpd' | 'emi';
const COLUMNS: {
  header: string; align?: 'right' | 'center'; sort?: SortKey; help?: string;
  value: (l: Loan, showCustomer: (id: string) => void) => ReactNode;
}[] = [
  {
    header: 'Loan No',
    value: (l) => (
      <Box>
        <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5, color: 'primary.main', fontWeight: 500 }}>
          {l.loan_account_number}
          {!!l.flags?.length && (
            <Tooltip title={`Flagged: ${l.flags.join('; ')}`}>
              <WarningIcon color="warning" sx={{ fontSize: 16 }} aria-label="Flagged" />
            </Tooltip>
          )}
        </Box>
        {l.vehicle_registration_number && (
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', lineHeight: 1.2, letterSpacing: 0.3 }}>
            {l.vehicle_registration_number}
          </Typography>
        )}
      </Box>
    ),
  },
  // Hub branch as a sub-line (like the vehicle no. under Loan No), so the status column fits without scrolling.
  {
    header: 'Customer & Branch',
    value: (l) => (
      <Box>
        <Clip text={titleCase(l.customer_name)} max={190} />
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', lineHeight: 1.2 }}>{placeName(l.branch.name)}</Typography>
      </Box>
    ),
  },
  {
    header: 'Customer Loans', align: 'center', sort: 'customer_loans',
    value: (l, showCustomer) => {
      const n = l.customer_loan_count ?? 1;
      if (n <= 1) return <Typography variant="body2" color="text.secondary">1</Typography>;
      return (
        <Tooltip title={`Customer ${l.customer_id} has ${n} loan accounts. Click to list them.`}>
          <Chip size="small" color="info" label={n} sx={{ height: 20, fontWeight: 600, cursor: 'pointer' }}
            onClick={(e) => { e.stopPropagation(); showCustomer(l.customer_id); }} />
        </Tooltip>
      );
    },
  },
  {
    header: 'Loan DPD', align: 'right', sort: 'dpd', help: 'Days past due on the oldest unpaid EMI',
    value: (l) => <Chip size="small" label={l.current_dpd} sx={{ height: 20 }}
      color={l.current_dpd > 90 ? 'error' : l.current_dpd > 30 ? 'warning' : 'default'} />,
  },
  // whole rupees on the list (rounded); the loan's own page and Export keep the paise
  { header: 'Total POS', align: 'right', sort: 'total_pos', help: 'Principal outstanding: future principal + overdue principal', value: (l) => inr(totalPos(l)) },
  { header: 'EMI', align: 'right', sort: 'emi', value: (l) => inr(l.emi_amount) },
  // shown as uploaded: Npa_Flag is the LMS flag (e.g. REGULAR), not an NPA marker
  { header: 'NPA Flag', help: 'Asset classification from LMS, as uploaded', value: (l) => l.npa_flag || '' },
  {
    header: 'NACH', align: 'center', help: 'Whether the loan has a NACH mandate',
    // plain text both ways, so a Yes doesn't look like a status
    value: (l) => (['Y', 'YES'].includes((l.nach_flag || '').toUpperCase())
      ? <Typography variant="body2" fontWeight={600}>Yes</Typography>
      : <Typography variant="body2" color="text.secondary">{l.nach_flag ? 'No' : ''}</Typography>),
  },
  { header: 'NACH end date', value: (l) => l.nach_end_date ? fmtDate(l.nach_end_date) : '' },
  { header: 'Restructure Status', value: (l) => <RestructureChips l={l} /> },
  { header: 'Loan Product', value: (l) => <Clip text={titleCase(l.product.name)} max={180} /> },
];

/** Soft-tinted pill: one style for every status, coloured by meaning. */
const Soft = ({ color, label }: { color: 'info' | 'warning' | 'primary' | 'success'; label: string }) => (
  <Chip size="small" label={label} sx={(t) => ({
    height: 22, fontWeight: 500, bgcolor: alpha(t.palette[color].main, t.palette.mode === 'dark' ? 0.25 : 0.12),
    color: t.palette.mode === 'dark' ? t.palette[color].light : t.palette[color].dark,
  })} />
);

/** Restructure status: derived by the server from the loan's implemented / in-progress proposals. Blank when normal. */
function RestructureChips({ l }: { l: Loan }) {
  return (
    <Box component="span" sx={{ display: 'inline-flex', gap: 0.5 }}>
      {l.restructure_status !== 'NORMAL' && (
        <Tooltip title={`Implemented: ${l.restructure_ref ?? ''}`}>
          <span><Soft color={l.restructure_status === 'RESTRUCTURED' ? 'warning' : 'info'}
            label={`${l.restructure_status === 'RESTRUCTURED' ? 'Restructured' : 'Rescheduled'}${l.restructured_on ? ` · ${fmtDate(l.restructured_on)}` : ''}`} /></span>
        </Tooltip>
      )}
      {l.in_progress_ref && (
        <Tooltip title={`Proposal ${l.in_progress_ref} is in the approval workflow`}>
          <span><Soft color="primary" label="Proposal in progress" /></span>
        </Tooltip>
      )}
    </Box>
  );
}

// `count` is the key in the /loans/counts response. FLAGGED is not a restructure status: it sends flagged=true.
const FLAGGED_TAB = 'FLAGGED';
const RESTRUCTURE_TABS: { value: string; label: string; count: string }[] = [
  { value: '', label: 'All loans', count: 'ALL' },
  { value: 'PENDING', label: 'Pending', count: 'PENDING' },
  { value: 'IN_PROGRESS', label: 'Proposal in progress', count: 'IN_PROGRESS' },
  { value: 'RESCHEDULED', label: 'Rescheduled', count: 'RESCHEDULED' },
  { value: 'RESTRUCTURED', label: 'Restructured', count: 'RESTRUCTURED' },
  { value: FLAGGED_TAB, label: 'Flagged', count: 'FLAGGED' },
];
// same buckets as DPD_BUCKETS in backend app/api/v1/loans.py
const DPD_BUCKETS = ['0', '1-30', '31-60', '61-90', '90+'];

// Loan_No stays visible while scrolling sideways. Body cells need an opaque background, so the row's hover tint
// is layered on top of it through the --row-tint variable set on the row. Header cells keep the theme's header
// background: they only get the position. A soft shadow on the right edge shows that columns scroll underneath.
const pinBody = { bgcolor: 'background.paper', backgroundImage: 'linear-gradient(var(--row-tint, transparent), var(--row-tint, transparent))' };
const pinLeft = (z: number, body: boolean) => ({
  position: 'sticky', left: 0, zIndex: z, borderRight: 1, borderRightColor: 'divider',
  boxShadow: '6px 0 6px -6px rgba(0,0,0,0.25)', ...(body ? pinBody : {}),
}) as const;
// Actions pinned on the right, so a row can be acted on without scrolling sideways.
const pinRight = (z: number, body: boolean) => ({
  position: 'sticky', right: 0, zIndex: z, borderLeft: 1, borderLeftColor: 'divider',
  boxShadow: '-6px 0 6px -6px rgba(0,0,0,0.25)', ...(body ? pinBody : {}),
}) as const;
/** Header on two lines, split at the first "_" or space ("Customer_Loans" → "Customer" / "Loans"), so columns
 *  are only as wide as their data. */
const twoLines = (h: string): ReactNode => {
  const i = h.search(/[_ ]/);
  return i < 0 ? h : <>{h.slice(0, i)}<br />{h.slice(i + 1).replace(/_/g, ' ')}</>;
};
const HEAD = { whiteSpace: 'nowrap', fontWeight: 600, lineHeight: 1.25, verticalAlign: 'bottom', py: 0.75 } as const;
// DPD buttons as tall as the app's standard (small) input boxes, so the filter row lines up.
const dpdButton = { px: 1.25, py: 0, height: 40 } as const;
const rowTint = (t: Theme) => ({ cursor: 'pointer', '&:hover': { '--row-tint': t.palette.action.hover } });
// same limit as BULK_DELETE_FILTER_LIMIT in backend app/api/v1/loans.py
const BULK_FILTER_LIMIT = 5000;
const plural = (n: number, word: string) => `${n.toLocaleString('en-IN')} ${word}${n === 1 ? '' : 's'}`;

interface BulkResult { deleted: string[]; skipped: { id: number; loan_account_number: string | null; reason: string }[]; draft_simulations_deleted: number }

export default function LoansPage() {
  const nav = useNavigate();
  const { can } = useAuth();
  const [data, setData] = useState<Page<Loan> | null>(null);
  const [counts, setCounts] = useState<Record<string, number> | null>(null);
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(25);
  const [search, setSearch] = useState('');
  const [branchSel, setBranchSel] = useState<Branch[]>([]);  // Hub_Branch filter: none = all branches
  const branchIds = branchSel.map((b) => b.id).join(',');
  const [dpd, setDpd] = useState('');
  const [tab, setTab] = useState('');  // a RESTRUCTURE_TABS value
  const flagged = tab === FLAGGED_TAB;
  const restructure = flagged ? '' : tab;
  // Click a sortable header: highest first, then lowest first, then back to the default order (latest updated).
  const [sort, setSort] = useState<{ key: SortKey | null; dir: 'asc' | 'desc' }>({ key: null, dir: 'desc' });
  const toggleSort = (key: SortKey) => {
    setSort((s) => (s.key !== key ? { key, dir: 'desc' } : s.dir === 'desc' ? { key, dir: 'asc' } : { key: null, dir: 'desc' }));
    setPage(0);
  };
  const sortParam = sort.key ? `${sort.dir === 'desc' ? '-' : ''}${sort.key}` : undefined;
  const [branches, setBranches] = useState<Branch[]>([]);
  const [error, setError] = useState<string | null>(null);
  // success message, e.g. after deleting a loan here or on its detail page
  const location = useLocation();
  const [msg, setMsg] = useState<string | null>((location.state as { message?: string } | null)?.message ?? null);
  const [reload, setReload] = useState(0);
  const canDelete = can('loan:delete');
  const canSimulate = can('simulation:create');
  const [skipped, setSkipped] = useState<BulkResult['skipped']>([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    // ?branch=<id> (e.g. the Loans count in Settings > Branches) opens the list filtered to that branch
    const wanted = new URLSearchParams(location.search).get('branch');
    api.get<Branch[]>('/masters/branches').then((r) => {
      setBranches(r.data);
      const b = wanted ? r.data.find((x) => String(x.id) === wanted) : undefined;
      if (b) setBranchSel([b]);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // the filter row; the tab (restructure status or Flagged) is added on top
  const filters = { search: search || undefined, branch_ids: branchIds || undefined, dpd: dpd || undefined };
  const tabParams = { flagged: flagged || undefined, restructure: restructure || undefined };

  useEffect(() => {
    const t = setTimeout(() => {
      api.get<Page<Loan>>('/loans', { params: { ...filters, ...tabParams, sort: sortParam, page: page + 1, page_size: size } })
        .then((r) => setData(r.data))
        .catch((e) => setError(errorMessage(e)));
    }, 250);
    return () => clearTimeout(t);
  }, [page, size, search, branchIds, dpd, tab, sortParam, reload]);

  // Tab counts follow every filter except the tab itself.
  useEffect(() => {
    const t = setTimeout(() => {
      api.get<Record<string, number>>('/loans/counts', { params: filters }).then((r) => setCounts(r.data)).catch(() => setCounts(null));
    }, 250);
    return () => clearTimeout(t);
  }, [search, branchIds, dpd, reload]);

  const total = data?.total ?? 0;

  // Lists every loan of one customer: search by Customer_Id with the other filters cleared, so none are hidden.
  const showCustomer = (customerId: string) => {
    setSearch(customerId);
    setBranchSel([]);
    setDpd('');
    setTab('');
    setPage(0);
  };

  /** The active search and filters in words, for the delete-all confirmation. */
  const filterText = () => {
    const parts = [
      search.trim() && `search "${search.trim()}"`,
      branchSel.length > 0 && `hub branch ${branchSel.map((b) => placeName(b.name)).join(' / ')}`,
      dpd && `Loan DPD ${dpd}`,
      tab && `${RESTRUCTURE_TABS.find((t) => t.value === tab)?.label} tab`,
    ].filter(Boolean);
    return parts.length ? parts.join(', ') : 'no filters: every loan in the list';
  };

  const done = (text: string | null) => {
    setMsg(text);
    setReload((x) => x + 1);
  };

  const deleteOne = async (l: Loan) => {
    if (!window.confirm(
      `Delete loan ${l.loan_account_number} (${l.customer_name})?\n\n` +
        'It will be removed from Loan Accounts, together with its draft simulations. ' +
        'Uploading or creating the same Loan_No again starts a fresh loan record.',
    )) return;
    setError(null);
    setMsg(null);
    setSkipped([]);
    setBusy(true);
    try {
      const { data: r } = await api.delete<{ message: string; draft_simulations_deleted: unknown[] }>(`/loans/${l.id}`);
      const drafts = r.draft_simulations_deleted?.length ?? 0;
      done(`${r.message}${drafts ? `, with ${plural(drafts, 'draft simulation')}` : ''}.`);
      if (data && data.items.length === 1 && page > 0) setPage(page - 1);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  // Bulk delete sits in the ⋮ menu and needs the exact phrase typed, so one stray click can't remove loans.
  const [menu, setMenu] = useState<HTMLElement | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);
  const [typed, setTyped] = useState('');
  const phrase = `DELETE ${total}`;
  const askDeleteAll = () => {
    setMenu(null);
    if (total > BULK_FILTER_LIMIT) {
      setError(`At most ${BULK_FILTER_LIMIT.toLocaleString('en-IN')} loans can be deleted at once; ${total.toLocaleString('en-IN')} match. Narrow the search or filters.`);
      return;
    }
    setTyped('');
    setConfirmAll(true);
  };

  const deleteAll = async () => {
    setConfirmAll(false);
    setError(null);
    setMsg(null);
    setSkipped([]);
    setBusy(true);
    try {
      const { data: r } = await api.post<BulkResult>('/loans/bulk-delete', {
        filters: { search: search.trim() || null, branch_ids: branchSel.length ? branchSel.map((b) => b.id) : null, flagged, restructure: restructure || null, dpd: dpd || null },
        expected_total: total,
      });
      const n = r.deleted.length;
      const drafts = r.draft_simulations_deleted;
      setSkipped(r.skipped);
      setPage(0);
      done(n ? `Deleted ${plural(n, 'loan')}${drafts ? `, with ${plural(drafts, 'draft simulation')}` : ''}.` : null);
    } catch (e) {
      setError(errorMessage(e));
      setReload((x) => x + 1);  // e.g. LIST_CHANGED: show the current total
    } finally {
      setBusy(false);
    }
  };

  const [exporting, setExporting] = useState(false);
  // Exports every loan matching the current search and filters (not just this page).
  const exportLoans = async () => {
    setError(null);
    setExporting(true);
    try {
      const today = new Date().toLocaleDateString('en-GB').replace(/\//g, '-');
      await download('/loans/export', `loan_accounts_${today}.xlsx`, { ...filters, ...tabParams, sort: sortParam });
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setExporting(false);
    }
  };


  return (
    <Box>
      <PageHeader
        title="Loan Accounts"
        subtitle={
          <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5, color: 'text.secondary', fontSize: 13 }}>
            <InfoIcon sx={{ fontSize: 16 }} /> Simulations do not change live loan accounts in LMS
          </Box>
        }
        actions={
          <Box sx={{ display: 'flex', gap: 1 }}>
            <Button variant="outlined" startIcon={exporting ? <CircularProgress size={16} /> : <DownloadIcon />}
              disabled={exporting || !data?.total} onClick={exportLoans}>
              Export
            </Button>
            {can('simulation:bulk') && (
              <Tooltip title="Opens Bulk Simulation with this list's hub branch and DPD filters already applied">
                <Button variant="outlined" onClick={() => {
                  const q = new URLSearchParams();
                  if (branchSel.length) q.set('branch_ids', branchSel.map((b) => b.id).join(','));
                  if (dpd) q.set('dpd', dpd);
                  nav(`/simulate/bulk${q.toString() ? `?${q}` : ''}`);
                }}>{branchSel.length || dpd ? 'Simulate filtered loans' : 'Bulk simulate'}</Button>
              </Tooltip>
            )}
            {can('loan:write') && (
              <Tooltip title="Enter one loan account by hand. Loans normally arrive from LMS through Bulk Upload.">
                <Button variant="contained" startIcon={<AddIcon />} onClick={() => nav('/loans/new')}>Add loan manually</Button>
              </Tooltip>
            )}
          </Box>
        }
      />
      <ErrorAlert error={error} />
      {msg && <Alert severity="success" sx={{ mb: 2 }} onClose={() => setMsg(null)}>{msg}</Alert>}
      {skipped.length > 0 && (
        <Alert severity="warning" sx={{ mb: 2 }} onClose={() => setSkipped([])}>
          {skipped.length} loan{skipped.length > 1 ? 's were' : ' was'} not deleted:
          <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
            {skipped.slice(0, 20).map((k) => <li key={k.id}><b>{k.loan_account_number ?? `#${k.id}`}</b>: {k.reason}</li>)}
            {skipped.length > 20 && <li>and {skipped.length - 20} more</li>}
          </Box>
        </Alert>
      )}
      <Paper>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, pr: 1.5, borderBottom: 1, borderColor: 'divider' }}>
        <Tabs value={tab} onChange={(_, v) => { setTab(v); setPage(0); }} variant="scrollable"
          sx={{ px: 1, flex: 1, minWidth: 0 }}>
          {RESTRUCTURE_TABS.map((t) => (
            <Tab key={t.value} value={t.value} label={
              <Tooltip title={t.value === FLAGGED_TAB ? FLAG_HELP : ''}>
              <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center' }}>
                {t.value === FLAGGED_TAB && <WarningIcon color="warning" sx={{ fontSize: 16, mr: 0.5 }} />}
                {t.label}
                {counts && (
                  <Box component="span" sx={{ ml: 0.75, px: 0.75, py: 0.125, borderRadius: 1, bgcolor: 'action.selected', fontSize: '0.72rem' }}>
                    {(counts[t.count] ?? 0).toLocaleString('en-IN')}
                  </Box>
                )}
              </Box>
              </Tooltip>
            } />
          ))}
        </Tabs>
        {canDelete && (
          <>
            {busy && <CircularProgress size={16} />}
            <Tooltip title="Bulk actions on this list">
              <IconButton onClick={(e) => setMenu(e.currentTarget)} aria-label="Bulk actions on this list" disabled={busy}><MoreIcon /></IconButton>
            </Tooltip>
            <Menu anchorEl={menu} open={!!menu} onClose={() => setMenu(null)} anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
              transformOrigin={{ vertical: 'top', horizontal: 'right' }}>
              <MenuItem disabled={!total} onClick={askDeleteAll} sx={{ color: 'error.main' }}>
                <ListItemIcon><DeleteAllIcon fontSize="small" color="error" /></ListItemIcon>
                Delete all {total ? total.toLocaleString('en-IN') : ''} loans in this list…
              </MenuItem>
            </Menu>
          </>
        )}
        </Box>
        <Dialog open={confirmAll} onClose={() => setConfirmAll(false)} maxWidth="sm" fullWidth>
          <DialogTitle sx={{ color: 'error.main' }}>Delete {plural(total, 'loan')}?</DialogTitle>
          <DialogContent>
            <Typography variant="body2" sx={{ mb: 1 }}>
              Every loan matching the current filters will be removed from Loan Accounts, together with its draft simulations.
              Loans with proposals in progress are skipped. Uploading or creating the same loan number again starts a fresh loan record.
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>Filters: {filterText()}</Typography>
            <Typography variant="body2" sx={{ mb: 1 }}>Type <b>{phrase}</b> to confirm.</Typography>
            <TextField autoFocus fullWidth size="small" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={phrase}
              onKeyDown={(e) => { if (e.key === 'Enter' && typed.trim() === phrase) deleteAll(); }} />
          </DialogContent>
          <DialogActions>
            <Button onClick={() => setConfirmAll(false)}>Cancel</Button>
            <Button color="error" variant="contained" disabled={typed.trim() !== phrase} onClick={deleteAll}>Delete {plural(total, 'loan')}</Button>
          </DialogActions>
        </Dialog>
        <Box sx={{
          p: 1.5, display: 'grid', gap: 1.5, alignItems: 'center',
          gridTemplateColumns: { xs: '1fr', md: 'minmax(220px, 2fr) minmax(160px, 1fr) auto' },
        }}>
          <TextField label="Search by loan no., customer name, customer ID or vehicle no." value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(0); }} />
          {/* Type to search branches by name or code; tick several. Nothing ticked = all branches. */}
          <Autocomplete multiple size="small" disableCloseOnSelect options={branches} value={branchSel}
            getOptionLabel={(b) => placeName(b.name)} isOptionEqualToValue={(a, b) => a.id === b.id} filterOptions={branchSearch}
            onChange={(_, v) => { setBranchSel(v); setPage(0); }}
            renderOption={({ key, ...props }, b, { selected }) => (
              <li key={key} {...props}>
                <Checkbox size="small" checked={selected} sx={{ p: 0.5, mr: 1 }} />
                {placeName(b.name)}
                {b.code.toUpperCase() !== b.name.toUpperCase() && <Typography component="span" variant="caption" color="text.secondary" sx={{ ml: 1 }}>{b.code}</Typography>}
              </li>
            )}
            // one chip plus "+N", so the box keeps its height however many branches are ticked
            renderTags={(sel, getTagProps) => <>
              {(() => { const { key, ...p } = getTagProps({ index: 0 }); return <Chip key={key} {...p} size="small" label={sel[0].name} sx={{ height: 22, maxWidth: 140 }} />; })()}
              {sel.length > 1 && (
                <Tooltip title={sel.slice(1).map((b) => placeName(b.name)).join(', ')}>
                  <Typography variant="body2" color="text.secondary" sx={{ mx: 0.5, whiteSpace: 'nowrap' }}>+{sel.length - 1}</Typography>
                </Tooltip>
              )}
            </>}
            renderInput={(p) => <TextField {...p} label="Hub branch" placeholder={branchSel.length ? '' : 'All branches – type to search'} />}
            sx={{ '& .MuiAutocomplete-inputRoot': { flexWrap: 'nowrap' } }}
          />
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: 'nowrap' }}>Loan DPD</Typography>
            <ToggleButtonGroup size="small" exclusive value={dpd} onChange={(_, v: string | null) => { setDpd(v ?? ''); setPage(0); }}>
              <ToggleButton value="" sx={dpdButton}>All</ToggleButton>
              {DPD_BUCKETS.map((b) => <ToggleButton key={b} value={b} sx={dpdButton}>{b}</ToggleButton>)}
            </ToggleButtonGroup>
            {(search || branchSel.length > 0 || dpd || tab) && (
              <Button size="small" onClick={() => { setSearch(''); setBranchSel([]); setDpd(''); setTab(''); setPage(0); }}
                sx={{ whiteSpace: 'nowrap', minWidth: 0 }}>
                Clear filters
              </Button>
            )}
          </Box>
        </Box>
        {/* Tall enough to show most of a page of loans; once the page is scrolled past the filters it fills the screen. */}
        <TableContainer sx={{ maxHeight: 'calc(100vh - 170px)', minHeight: 420, borderTop: 1, borderColor: 'divider' }}>
          <Table size="small" stickyHeader sx={{
            '& .MuiTableCell-root': { px: 1 },
            '& .MuiTableCell-body': { py: 0.5, borderBottom: 1, borderColor: 'divider' },
            fontVariantNumeric: 'tabular-nums', '& td, & th': { fontVariantNumeric: 'tabular-nums' },
          }}>
            <TableHead>
              <TableRow>
                {COLUMNS.map((c, i) => {
                  // a column with help shows a small ⓘ (hover for the meaning) instead of an unexplained dotted underline
                  const label = c.help ? (
                    <Tooltip title={c.help}>
                      <Box component="span" sx={{ display: 'inline-flex', alignItems: 'flex-end', gap: 0.25, cursor: 'help' }}>
                        <span>{twoLines(c.header)}</span>
                        <InfoIcon sx={{ fontSize: 13, color: 'text.disabled', mb: '2px' }} />
                      </Box>
                    </Tooltip>
                  ) : twoLines(c.header);
                  const right = c.align === 'right';
                  return (
                    <TableCell key={c.header} align={c.align} sx={{ ...HEAD, ...(i === 0 ? pinLeft(3, false) : {}) }}
                      sortDirection={c.sort && sort.key === c.sort ? sort.dir : false}>
                      {c.sort ? (
                        // right-aligned columns put the arrow on the left, so the label lines up with the figures
                        <TableSortLabel active={sort.key === c.sort} direction={sort.key === c.sort ? sort.dir : 'desc'}
                          onClick={() => toggleSort(c.sort!)}
                          sx={{ textAlign: right ? 'right' : 'left', ...(right ? { flexDirection: 'row-reverse', '& .MuiTableSortLabel-icon': { mr: 0.25, ml: 0 } } : {}) }}>
                          {label}
                        </TableSortLabel>
                      ) : label}
                    </TableCell>
                  );
                })}
                {(canDelete || canSimulate) && <TableCell align="center" sx={{ ...HEAD, ...pinRight(3, false) }}>Actions</TableCell>}
              </TableRow>
            </TableHead>
            <TableBody>
              {data?.items.map((l) => (
                <TableRow key={l.id} hover sx={rowTint} onClick={() => nav(`/loans/${l.id}`)}>
                  {COLUMNS.map((c, i) => (
                    <TableCell key={c.header} align={c.align} sx={{ whiteSpace: 'nowrap', ...(i === 0 ? pinLeft(1, true) : {}) }}>
                      {c.value(l, showCustomer)}
                    </TableCell>
                  ))}
                  {(canDelete || canSimulate) && (
                    <TableCell align="center" onClick={(e) => e.stopPropagation()} sx={{ whiteSpace: 'nowrap', ...pinRight(1, true) }}>
                      {canSimulate && (
                        <Tooltip title="Simulate a restructure for this loan">
                          <IconButton color="primary" onClick={() => nav(`/simulate/${l.id}`)} aria-label={`Simulate ${l.loan_account_number}`}
                            sx={{ p: 0.25, mr: canDelete ? 0.5 : 0 }}>
                            <SimulateIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      )}
                      {canDelete && (
                        <Tooltip title="Delete loan">
                          <span>
                            <IconButton color="error" disabled={busy} onClick={() => deleteOne(l)} aria-label={`Delete ${l.loan_account_number}`}
                              sx={{ p: 0.25 }}>
                              <DeleteIcon fontSize="small" />
                            </IconButton>
                          </span>
                        </Tooltip>
                      )}
                    </TableCell>
                  )}
                </TableRow>
              ))}
              {data && !data.items.length && (
                <TableRow>
                  <TableCell colSpan={COLUMNS.length + (canDelete || canSimulate ? 1 : 0)} sx={{ py: 4, textAlign: 'center', color: 'text.secondary' }}>
                    No loans match the current filters.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </TableContainer>
        <TablePagination component="div" count={total} page={page} rowsPerPage={size}
          onPageChange={(_, p) => setPage(p)} onRowsPerPageChange={(e) => { setSize(Number(e.target.value)); setPage(0); }}
          rowsPerPageOptions={[10, 25, 50, 100]} />
      </Paper>
    </Box>
  );
}
