import {
  Alert, Box, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel,
  Paper, Radio, RadioGroup, Tab, Table, TableBody, TableCell, TableContainer, TableHead, TablePagination, TableRow, Tabs,
  TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography, useTheme,
} from '@mui/material';
import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ATTENTION_LABELS } from '../components/dashboard/drilldown';
import { api, downloadPost, errorMessage } from '../api/client';
import type { Branch, SimulationSummary } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { ErrorAlert, PageHeader, StatusChip } from '../components/common';
import { CsvPick } from '../components/bulk/MultiPick';
import SelectionKpis, { selectionLine, type SelectionSummary } from '../components/SelectionKpis';
import { costColor } from '../theme';
import { isHeadOffice, userBranches } from '../utils/branches';
import { fmtDate, inr, placeName, titleCase, toNumber } from '../utils/format';

const STATUSES = ['DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'APPROVED', 'REJECTED', 'COMMUNICATED', 'IMPLEMENTED'];
const statusOption = (s: string): [string, string] => [s, s.charAt(0) + s.slice(1).toLowerCase().replace('_', ' ')];

/** Filters a dashboard link can add on top of the page's own (see components/dashboard/drilldown.ts).
 *  A linked branch_id fills the page's own Branch filter instead. */
const DRILL_KEYS = ['attention', 'returned', 'dpd_bucket', 'date_from', 'date_to', 'state', 'product_id', 'batch_id'] as const;
const QUEUES = ['mine', 'checker', 'approver', 'all'];
/** Statuses an administrator can take to APPROVED in one step (review and verification are done on the way). */
const APPROVABLE = ['SUBMITTED', 'UNDER_REVIEW'];
const BULK_LIMIT = 500; // settings.BATCH_ACTION_LIMIT on the server

/** Bulk actions on the list: the administrator's approval, then the two steps after approval. */
type BulkMode = 'APPROVE' | 'COMMUNICATE' | 'IMPLEMENT';
const MODES: Record<BulkMode, { tab: string; button: string; done: string; which: string; hint: string }> = {
  APPROVE: {
    tab: 'Approve', button: 'Review, verify and approve', done: 'Approved', which: 'approvable',
    hint: 'Tick submitted or under-review proposals, or select all of them, to review, verify and approve them together. Each one is recorded in its history as an administrator override.',
  },
  COMMUNICATE: {
    tab: 'Mark communicated', button: 'Mark communicated to borrower', done: 'Marked communicated', which: 'approved',
    hint: 'Tick approved proposals whose borrowers have been sent their proposal, to mark them communicated together.',
  },
  IMPLEMENT: {
    tab: 'Record LMS implementation', button: 'Record LMS implementation', done: 'Recorded LMS implementation of', which: 'ready to implement',
    hint: 'Tick communicated proposals to record their LMS implementation together. Those without the borrower-signed copy stay flagged \"Signed copy pending\" until it is uploaded.',
  },
};
/** A superseded proposal is refused by the server for both post-approval steps, so it is never offered. */
const selectableIn = (mode: BulkMode, s: SimulationSummary) => (mode === 'APPROVE' ? APPROVABLE.includes(s.status)
  : !s.superseded_by && (mode === 'COMMUNICATE' ? s.status === 'APPROVED' : s.status === 'COMMUNICATED'));

interface Skipped { simulation_ref: string; reason: string }
interface BulkResult { mode: BulkMode; done: string[]; skipped: Skipped[] }

function drillDescription(d: Record<string, string>): string {
  const parts: string[] = [];
  if (d.attention) parts.push(ATTENTION_LABELS[d.attention] ?? d.attention);
  if (d.returned) parts.push('returned by the checker for correction');
  if (d.dpd_bucket) parts.push(`current DPD ${d.dpd_bucket}`);
  if (d.date_from || d.date_to) parts.push(`created ${d.date_from ? fmtDate(d.date_from) : 'any time'} – ${d.date_to ? fmtDate(d.date_to) : 'today'}`);
  if (d.state) parts.push(`state ${placeName(d.state)}`);
  if (d.batch_id) parts.push('saved from a bulk simulation');
  if (d.product_id) parts.push('product as on the dashboard');
  return parts.join(' · ');
}

export default function SimulationsPage() {
  const nav = useNavigate();
  const { can, user } = useAuth();
  const theme = useTheme();
  const [sp, setSp] = useSearchParams();
  const drill = Object.fromEntries(DRILL_KEYS.flatMap((k) => (sp.get(k) ? [[k, sp.get(k) as string]] : [])));
  const drillKey = new URLSearchParams(drill).toString();
  const fromLink = Boolean(drillKey || sp.get('status') || sp.get('scheme_type') || sp.get('branch_id'));
  const defaultQueue = can('workflow:approve') ? 'approver' : can('workflow:check') ? 'checker' : can('simulation:create') ? 'mine' : 'all';
  // A dashboard link opens the queue it names ("Your work"), otherwise everything matching its filters.
  const linkedQueue = sp.get('mine') === 'true' ? 'mine' : QUEUES.includes(sp.get('queue') ?? '') ? sp.get('queue') : null;
  const [queue, setQueue] = useState(linkedQueue ?? (fromLink ? 'all' : defaultQueue));
  const [status, setStatus] = useState(sp.get('status') || '');
  const [schemeType, setSchemeType] = useState(sp.get('scheme_type') || '');
  const [branchId, setBranchId] = useState(sp.get('branch_id') || '');
  // Branch filter: head office picks from every branch; a branch user from their own, when they have several.
  const [allBranches, setAllBranches] = useState<Branch[]>([]);
  const headOffice = isHeadOffice(user);
  useEffect(() => {
    if (headOffice) api.get<Branch[]>('/masters/branches').then((r) => setAllBranches(r.data)).catch(() => undefined);
  }, [headOffice]);
  const branchOptions = (headOffice ? allBranches : userBranches(user)).map((b): [string, string] => [String(b.id), placeName(b.name)]);
  // Search (loan number, borrower or proposal ref): what is typed, and the value sent once typing pauses.
  const [searchInput, setSearchInput] = useState(sp.get('search') || sp.get('loan_number') || '');
  const [search, setSearch] = useState(searchInput.trim());
  useEffect(() => {
    const t = window.setTimeout(() => { setSearch(searchInput.trim()); setPage(0); }, 300);
    return () => window.clearTimeout(t);
  }, [searchInput]);
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(25);
  const [items, setItems] = useState<SimulationSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  // Administrator bulk "review, verify and approve": needs the segregation override as well as both roles.
  const canBulkApprove = can('workflow:override_segregation') && can('workflow:check') && can('workflow:approve');
  const modes = (['APPROVE', 'COMMUNICATE', 'IMPLEMENT'] as BulkMode[]).filter((m) => (m === 'APPROVE' ? canBulkApprove
    : can(m === 'COMMUNICATE' ? 'workflow:submit' : 'workflow:implement')));
  const canBulk = modes.length > 0;
  const [mode, setModeState] = useState<BulkMode>(modes[0] ?? 'APPROVE');
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const setMode = (m: BulkMode) => { setModeState(m); setSelected(new Set()); };
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [remarks, setRemarks] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<BulkResult | null>(null);
  // LMS implementation: one reference for every proposal, or a reference per proposal from the Excel template.
  const [refMode, setRefMode] = useState<'one' | 'file'>('one');
  const [lmsRef, setLmsRef] = useState('');
  const [refFile, setRefFile] = useState<File | null>(null);
  const selectable = items.filter((s) => selectableIn(mode, s));
  const allOnPage = selectable.length > 0 && selectable.every((s) => selected.has(s.id));
  const someOnPage = selectable.some((s) => selected.has(s.id));
  const toggle = (id: number) => setSelected((cur) => {
    const next = new Set(cur);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const togglePage = () => setSelected((cur) => {
    const next = new Set(cur);
    selectable.forEach((s) => (allOnPage ? next.delete(s.id) : next.add(s.id)));
    return next;
  });
  // Every proposal the bulk action could take, matching the open tab and filters, for "Select all" across pages.
  const [matching, setMatching] = useState<{ total: number; ids: number[]; limit: number } | null>(null);
  useEffect(() => {
    setMatching(null);
    if (!canBulk) return undefined;
    let live = true;
    api.get('/simulations', { params: { ...queueParams(queue), actionable: mode } })
      .then((r) => { if (live) setMatching(r.data); }).catch(() => undefined);
    return () => { live = false; };
    // drillKey stands for drill
  }, [canBulk, mode, queue, status, schemeType, branchId, search, drillKey, reloadKey]);
  const allMatchingSelected = Boolean(matching?.ids.length) && matching!.ids.every((id) => selected.has(id));
  const selectAllMatching = () => setSelected((cur) => new Set([...cur, ...(matching?.ids ?? [])]));

  // KPIs over the ticked proposals (they may span pages, so the server adds them up). Debounced; stale replies ignored.
  const [kpi, setKpi] = useState<SelectionSummary | null>(null);
  const [kpiError, setKpiError] = useState<string | null>(null);
  const selectionKey = [...selected].sort((a, b) => a - b).join(',');
  useEffect(() => {
    setKpi(null); setKpiError(null);
    if (mode !== 'APPROVE' || !canBulkApprove || !selected.size || selected.size > BULK_LIMIT) return undefined;
    let live = true;
    const timer = window.setTimeout(() => {
      api.post<SelectionSummary>('/simulations/selection-summary', { ids: [...selected] })
        .then((r) => { if (live) setKpi(r.data); })
        .catch((e) => { if (live) setKpiError(errorMessage(e)); });
    }, 300);
    return () => { live = false; window.clearTimeout(timer); };
    // selectionKey stands for selected
  }, [selectionKey, canBulkApprove, mode]);

  const runBulk = () => {
    setBusy(true);
    const ids = [...selected];
    const note = remarks.trim() || undefined;
    let req: Promise<{ done: string[]; skipped: Skipped[] }>;
    if (mode === 'APPROVE') {
      req = api.post<{ approved: string[]; skipped: Skipped[] }>('/simulations/bulk-approve', { ids, remarks: note })
        .then((r) => ({ done: r.data.approved, skipped: r.data.skipped }));
    } else if (mode === 'IMPLEMENT' && refMode === 'file') {
      const form = new FormData();
      form.append('file', refFile as File);
      if (note) form.append('remarks', note);
      req = api.post('/simulations/bulk-implement-upload', form).then((r) => r.data);
    } else {
      req = api.post('/simulations/bulk-workflow', {
        action: mode, ids, remarks: note, implementation_reference: mode === 'IMPLEMENT' ? lmsRef.trim() : undefined,
      }).then((r) => r.data);
    }
    req.then((r) => {
      setResult({ mode, ...r }); setSelected(new Set()); setConfirmOpen(false);
      setRemarks(''); setLmsRef(''); setRefFile(null); setReloadKey((k) => k + 1);
    })
      .catch((e) => { setError(errorMessage(e)); setConfirmOpen(false); })
      .finally(() => setBusy(false));
  };
  const implementTemplate = () => downloadPost('/simulations/implement-template.xlsx', { ids: [...selected] },
    'lms_implementation.xlsx').catch((e) => setError(errorMessage(e)));
  const readyToRun = mode === 'APPROVE' ? kpi?.will_approve !== 0
    : mode === 'COMMUNICATE' ? true : refMode === 'one' ? Boolean(lmsRef.trim()) : Boolean(refFile);

  const [loaded, setLoaded] = useState(false);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const queueParams = (q: string) => ({
    status: status || undefined, scheme_type: schemeType || undefined, branch_id: branchId || undefined, search: search || undefined,
    mine: q === 'mine' || undefined, queue: q === 'checker' || q === 'approver' ? q : undefined, ...drill,
  });
  const visibleQueues = QUEUES.filter((q) => q === 'all'
    || (q === 'mine' && can('simulation:create')) || (q === 'checker' && can('workflow:check')) || (q === 'approver' && can('workflow:approve')));

  useEffect(() => {
    setLoaded(false);
    api.get('/simulations', { params: { page: page + 1, page_size: size, ...queueParams(queue) } })
      .then((r) => { setItems(r.data.items); setTotal(r.data.total); setLoaded(true); }).catch((e) => setError(errorMessage(e)));
    // drillKey stands for drill
  }, [queue, status, schemeType, branchId, search, page, size, drillKey, reloadKey]);

  // A count on every tab, so proposals that are not in the open queue can still be found.
  useEffect(() => {
    visibleQueues.forEach((q) => {
      api.get('/simulations', { params: { page: 1, page_size: 1, ...queueParams(q) } })
        .then((r) => setCounts((c) => ({ ...c, [q]: r.data.total }))).catch(() => undefined);
    });
  }, [status, schemeType, branchId, search, drillKey, reloadKey]);
  const tabLabel = (q: string, text: string) => (counts[q] === undefined ? text : `${text} (${counts[q].toLocaleString('en-IN')})`);

  const clearDrill = () => { setSp(new URLSearchParams(), { replace: true }); setPage(0); };

  return (
    <Box>
      <PageHeader title="Proposals & approvals" subtitle="Maker → Checker → Approver workflow" />
      <ErrorAlert error={error} />
      {drillKey && (
        <Alert severity="info" sx={{ mb: 2 }} action={<Button color="inherit" onClick={clearDrill}>Clear</Button>}>
          {drill.batch_id ? 'Filtered' : 'From the dashboard'}: {drillDescription(drill)}
        </Alert>
      )}
      <Paper sx={{ mb: 2 }}>
        <Tabs value={queue} onChange={(_, v) => { setQueue(v); setPage(0); }}>
          {can('simulation:create') && <Tab value="mine" label={tabLabel('mine', 'My proposals')} />}
          {can('workflow:check') && <Tab value="checker" label={tabLabel('checker', 'Checker queue')} />}
          {can('workflow:approve') && <Tab value="approver" label={tabLabel('approver', 'Approval queue')} />}
          <Tab value="all" label={tabLabel('all', 'All')} />
        </Tabs>
        <Box sx={{ p: 2, display: 'grid', gap: 2, gridTemplateColumns: { md: branchOptions.length > 1 ? '1fr 1fr 1fr 2fr' : '1fr 1fr 2fr' } }}>
          <CsvPick label={status ? 'Status' : 'All statuses'} options={STATUSES.map(statusOption)} value={status}
            onChange={(v) => { setStatus(v); setPage(0); }} />
          <CsvPick label={schemeType ? 'Scheme type' : 'All scheme types'} options={[['RESCHEDULING', 'Rescheduling'], ['RESTRUCTURING', 'Restructuring']]}
            value={schemeType} onChange={(v) => { setSchemeType(v); setPage(0); }} />
          {(branchOptions.length > 1 || branchId) && (
            <CsvPick label={branchId ? 'Branch' : 'All branches'} options={branchOptions} value={branchId}
              onChange={(v) => { setBranchId(v); setPage(0); }} />
          )}
          <TextField label="Search" placeholder="Loan no., borrower name or proposal ref (SIM-…)" value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            inputProps={{ maxLength: 60, 'aria-label': 'Search by loan number, borrower name or proposal reference' }}
            InputProps={searchInput ? {
              endAdornment: <Button size="small" onClick={() => setSearchInput('')} sx={{ minWidth: 0 }}>Clear</Button>,
            } : undefined} />
        </Box>
      </Paper>
      {canBulk && (
        <Paper sx={{ mb: 2, p: 1.5 }}>
          {modes.length > 1 && (
            <ToggleButtonGroup size="small" exclusive value={mode} onChange={(_, v: BulkMode | null) => v && setMode(v)}
              sx={{ mb: 1.5 }} aria-label="Bulk action">
              {modes.map((m) => <ToggleButton key={m} value={m}>{MODES[m].tab}</ToggleButton>)}
            </ToggleButtonGroup>
          )}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap' }}>
            <Typography variant="body2" sx={{ flex: 1, minWidth: 260 }}>
              {selected.size
                ? `${selected.size.toLocaleString('en-IN')} proposal${selected.size === 1 ? '' : 's'} selected${allMatchingSelected ? ` (all ${MODES[mode].which} in this view)` : ''}.`
                : MODES[mode].hint}
              {selected.size > 0 && mode === 'APPROVE' && (
                <Typography component="span" variant="body2" color="text.secondary" sx={{ display: 'block' }}>
                  {kpi ? selectionLine(kpi) : kpiError ? `Summary unavailable: ${kpiError}` : 'Adding up the selection…'}
                </Typography>
              )}
            </Typography>
            {matching && matching.total > 0 && !allMatchingSelected && (
              <Button variant="outlined" onClick={selectAllMatching}>
                {matching.total > matching.limit
                  ? `Select newest ${matching.limit.toLocaleString('en-IN')} of ${matching.total.toLocaleString('en-IN')} ${MODES[mode].which}`
                  : `Select all ${matching.total.toLocaleString('en-IN')} ${MODES[mode].which}`}
              </Button>
            )}
            {selected.size > 0 && <Button onClick={() => setSelected(new Set())}>Clear selection</Button>}
            <Button variant="contained" disabled={!selected.size || selected.size > BULK_LIMIT} onClick={() => setConfirmOpen(true)}>
              {MODES[mode].button}{selected.size ? ` (${selected.size.toLocaleString('en-IN')})` : ''}
            </Button>
          </Box>
        </Paper>
      )}
      {result && (
        <Alert severity={result.skipped.length ? 'warning' : 'success'} sx={{ mb: 2 }} onClose={() => setResult(null)}>
          {MODES[result.mode].done} {result.done.length.toLocaleString('en-IN')} proposal{result.done.length === 1 ? '' : 's'}.
          {result.skipped.length > 0 && (
            <>
              {' '}{result.skipped.length.toLocaleString('en-IN')} skipped:
              <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
                {result.skipped.map((s) => <li key={s.simulation_ref}>{s.simulation_ref}: {s.reason}</li>)}
              </Box>
            </>
          )}
        </Alert>
      )}
      <Paper>
        <TableContainer>
          <Table size="small">
            <TableHead>
              <TableRow>
                {canBulk && (
                  <TableCell padding="checkbox">
                    <Checkbox size="small" checked={allOnPage} indeterminate={someOnPage && !allOnPage}
                      disabled={!selectable.length} onChange={togglePage}
                      inputProps={{ 'aria-label': `Select every ${MODES[mode].which} proposal on this page` }} />
                  </TableCell>
                )}
                <TableCell>Ref</TableCell><TableCell>Loan / Borrower</TableCell><TableCell>Branch</TableCell><TableCell>Scheme</TableCell>
                <TableCell align="right">Existing EMI</TableCell><TableCell align="right">Proposed EMI</TableCell>
                <TableCell align="right">Addl. interest</TableCell><TableCell>Status</TableCell><TableCell>Maker</TableCell><TableCell>Created</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {items.map((s) => (
                <TableRow key={s.id} hover selected={selected.has(s.id)} onClick={() => nav(`/simulations/${s.id}`)}
                  sx={{ cursor: 'pointer', ...(s.superseded_by && { '& > td:not(:first-of-type)': { opacity: 0.6 } }) }}>
                  {canBulk && (
                    <TableCell padding="checkbox" onClick={(e) => e.stopPropagation()}>
                      {selectableIn(mode, s) ? (
                        <Checkbox size="small" checked={selected.has(s.id)} onChange={() => toggle(s.id)}
                          inputProps={{ 'aria-label': `Select ${s.simulation_ref}` }} />
                      ) : null}
                    </TableCell>
                  )}
                  <TableCell>{s.simulation_ref}{s.revision_no > 1 && <Chip size="small" label={`r${s.revision_no}`} sx={{ ml: 0.5 }} />}</TableCell>
                  <TableCell>{s.loan_account_number}<br /><small>{titleCase(s.customer_name)}</small></TableCell>
                  <TableCell>{placeName(s.branch)}</TableCell>
                  <TableCell>{s.scheme_type === 'RESCHEDULING' ? 'Rescheduling' : 'Restructuring'}</TableCell>
                  <TableCell align="right">{inr(s.existing_emi)}</TableCell>
                  <TableCell align="right">{inr(s.proposed_emi)}</TableCell>
                  <TableCell align="right" sx={{ color: toNumber(s.additional_interest) > 0 ? costColor(theme.palette.mode) : 'success.main' }}>{inr(s.additional_interest)}</TableCell>
                  <TableCell><StatusChip status={s.status} />{s.superseded_by && (
                    <Tooltip title={`Revision ${s.superseded_by} has been approved and replaces this proposal. It can no longer be communicated or implemented.`}>
                      <Chip size="small" variant="outlined" label={`Superseded by ${s.superseded_by}`} sx={{ ml: 0.5, color: 'text.secondary' }} />
                    </Tooltip>
                  )}{['COMMUNICATED', 'IMPLEMENTED'].includes(s.status) && !s.signed_copy && !s.superseded_by && (
                    <Tooltip title="Borrower-signed copy not uploaded yet"><Chip size="small" color="warning" variant="outlined" label="Signed copy pending" sx={{ ml: 0.5 }} /></Tooltip>
                  )}{s.has_blocking_violations && <Chip size="small" color="error" label="Policy" sx={{ ml: 0.5 }} />}</TableCell>
                  <TableCell>{s.created_by}</TableCell>
                  <TableCell>{fmtDate(s.created_at)}</TableCell>
                </TableRow>
              ))}
              {loaded && items.length === 0 && (
                <TableRow>
                  <TableCell colSpan={canBulk ? 11 : 10} align="center" sx={{ py: 4, color: 'text.secondary' }}>
                    No proposals in this view.
                    {queue === 'checker' && ' The checker queue lists SUBMITTED and UNDER REVIEW proposals made by someone else.'}
                    {queue === 'approver' && ' The approval queue lists proposals a checker has verified, made by someone else.'}
                    {(queue === 'checker' || queue === 'approver') && ' Proposals you made yourself never appear in your own queues (maker–checker separation).'}
                    {queue !== 'all' && (counts.mine || counts.all) ? (
                      <Box sx={{ mt: 1.5 }}>
                        {queue !== 'mine' && counts.mine ? <Button size="small" onClick={() => { setQueue('mine'); setPage(0); }}>Open My proposals ({counts.mine.toLocaleString('en-IN')})</Button> : null}
                        {counts.all ? <Button size="small" onClick={() => { setQueue('all'); setPage(0); }}>Open All ({counts.all.toLocaleString('en-IN')})</Button> : null}
                      </Box>
                    ) : null}
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </TableContainer>
        <TablePagination component="div" count={total} page={page} rowsPerPage={size} onPageChange={(_, p) => setPage(p)}
          rowsPerPageOptions={[10, 25, 50, 100, 200]}
          onRowsPerPageChange={(e) => { setSize(Number(e.target.value)); setPage(0); }} />
      </Paper>

      <Dialog open={confirmOpen} onClose={() => !busy && setConfirmOpen(false)} maxWidth={mode === 'APPROVE' ? 'lg' : 'sm'} fullWidth>
        <DialogTitle>{MODES[mode].button}: {selected.size.toLocaleString('en-IN')} proposal{selected.size === 1 ? '' : 's'}?</DialogTitle>
        <DialogContent>
          {mode === 'APPROVE' && <>
            <Typography variant="body2" sx={{ mb: 2 }}>
              For each proposal you will verify it as checker and approve it. Approved proposals are
              locked; a change after this needs a revision. Proposals with blocking policy violations, above the approval
              authority limit, or under review by another checker who has not verified them yet are skipped and listed.
            </Typography>
            <Box sx={{ mb: 2 }}>
              {kpi ? <SelectionKpis s={kpi} />
                : <Typography variant="body2" color="text.secondary">{kpiError ? `Summary unavailable: ${kpiError}` : 'Adding up the selection…'}</Typography>}
            </Box>
          </>}
          {mode === 'COMMUNICATE' && (
            <Typography variant="body2" sx={{ mb: 2 }}>
              Confirm that each borrower has been sent their approved proposal (the PDF on the proposal's Signed proposal
              tab). Next, upload each borrower-signed copy on its proposal and record the LMS implementation, in either order.
            </Typography>
          )}
          {mode === 'IMPLEMENT' && <>
            <Typography variant="body2" sx={{ mb: 1 }}>
              Record that these proposals have been put through in the LMS. Each loan then shows as Rescheduled or
              Restructured. Proposals without the borrower-signed copy are implemented too, and stay flagged "Signed copy pending" until it is uploaded.
            </Typography>
            <RadioGroup value={refMode} onChange={(e) => setRefMode(e.target.value as 'one' | 'file')} sx={{ mb: 1 }}>
              <FormControlLabel value="one" control={<Radio size="small" />} label="One LMS reference for all of them" />
              {refMode === 'one' && (
                <TextField label="LMS implementation reference" size="small" required value={lmsRef} autoFocus
                  onChange={(e) => setLmsRef(e.target.value)} inputProps={{ maxLength: 100 }} sx={{ ml: 4, mb: 1, maxWidth: 360 }} />
              )}
              <FormControlLabel value="file" control={<Radio size="small" />} label="A reference per proposal, from Excel" />
            </RadioGroup>
            {refMode === 'file' && (
              <Box sx={{ ml: 4, mb: 2 }}>
                <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                  Download the selected proposals, fill in LMS_Reference and upload the file. Every row with a reference
                  is implemented; rows left blank are not touched.
                </Typography>
                <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center', flexWrap: 'wrap' }}>
                  <Button variant="outlined" size="small" onClick={implementTemplate}>Download template</Button>
                  <Button variant="outlined" size="small" component="label">
                    {refFile ? 'Change file' : 'Choose filled-in file'}
                    <input hidden type="file" accept=".xlsx,.csv" onChange={(e) => setRefFile(e.target.files?.[0] ?? null)} />
                  </Button>
                  {refFile && <Typography variant="body2">{refFile.name}</Typography>}
                </Box>
              </Box>
            )}
          </>}
          <TextField label="Remarks (recorded on every proposal)" fullWidth multiline minRows={2} value={remarks}
            onChange={(e) => setRemarks(e.target.value)} inputProps={{ maxLength: 2000 }}
            placeholder={mode === 'APPROVE' ? 'Bulk review, verification and approval by administrator' : 'Optional'} />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirmOpen(false)} disabled={busy}>Cancel</Button>
          <Button variant="contained" onClick={runBulk} disabled={busy || !readyToRun}>
            {busy ? 'Working…'
              : mode === 'APPROVE' ? (kpi ? `Approve ${kpi.will_approve.toLocaleString('en-IN')}` : 'Approve')
                : mode === 'COMMUNICATE' ? `Mark ${selected.size.toLocaleString('en-IN')} communicated`
                  : refMode === 'file' ? 'Upload and implement' : `Implement ${selected.size.toLocaleString('en-IN')}`}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
}
