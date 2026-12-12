import {
  Alert, Box, Button, Checkbox, Chip, CircularProgress, Divider, Drawer, IconButton, LinearProgress, MenuItem, Paper, Stack,
  Tab, Table, TableBody, TableCell, TableContainer, TableHead, TablePagination, TableRow, Tabs, TextField, Tooltip, Typography,
} from '@mui/material';
import CloseIcon from '@mui/icons-material/Close';
import XlsIcon from '@mui/icons-material/GridOn';
import SaveIcon from '@mui/icons-material/Save';
import SendIcon from '@mui/icons-material/Send';
import ReplayIcon from '@mui/icons-material/Replay';
import OpenIcon from '@mui/icons-material/OpenInNew';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link as RouterLink, useNavigate, useParams } from 'react-router-dom';
import { api, download, errorMessage } from '../api/client';
import type { Batch, BatchActionResult, BatchItem, BatchItemDetail, BatchOutcome, BatchSummary, Page } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { DPD_BUCKETS } from '../components/bulk/LoanCriteriaPanel';
import MultiPick from '../components/bulk/MultiPick';
import { ErrorAlert, GridBox, PageHeader, StatCard, StatusChip } from '../components/common';
import { fmtDate, inr, pctChange, placeName, productLabel, signedInr, toNumber } from '../utils/format';
import { costColor } from '../theme';

const OUTCOME_COLOR: Record<BatchOutcome, 'success' | 'warning' | 'error'> = { ELIGIBLE: 'success', INELIGIBLE: 'warning', ERROR: 'error' };
const OUTCOME_LABEL: Record<BatchOutcome, string> = { ELIGIBLE: 'Eligible', INELIGIBLE: 'Not eligible', ERROR: 'Error' };
const MODE_LABEL = { SINGLE: 'One scheme', COMPARE: 'Compare schemes', AUTO: 'Best fit (auto-pick)' };

function blocking(i: BatchItem) {
  return i.reasons.filter((r) => (r.severity ?? 'ERROR') === 'ERROR');
}

/** "−50%" under the proposed EMI, so the size of the cut can be scanned down the column. */
function emiCut(i: BatchItem) {
  const p = pctChange(i.proposed_emi, i.existing_emi);
  if (p === null || Math.round(p) === 0) return null;
  return (
    <Typography variant="caption" display="block" color={p < 0 ? 'success.main' : 'warning.main'}>
      {p > 0 ? '+' : '−'}{Math.abs(Math.round(p))}%
    </Typography>
  );
}

function ItemDrawer({ batchId, itemId, onClose }: { batchId: number; itemId: number | null; onClose: () => void }) {
  const nav = useNavigate();
  const [d, setD] = useState<BatchItemDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setD(null);
    setErr(null);
    if (itemId) api.get<BatchItemDetail>(`/simulation-batches/${batchId}/items/${itemId}`).then((r) => setD(r.data)).catch((e) => setErr(errorMessage(e)));
  }, [batchId, itemId]);
  return (
    <Drawer anchor="right" open={itemId !== null} onClose={onClose} PaperProps={{ sx: { width: { xs: '100%', md: 640 }, p: 2 } }}>
      <Stack direction="row" alignItems="center" sx={{ mb: 1 }}>
        <Typography variant="h6" sx={{ flex: 1 }}>{d ? `${d.item.loan_account_number} – ${d.item.customer_name}` : 'Loan result'}</Typography>
        <IconButton onClick={onClose} aria-label="Close"><CloseIcon /></IconButton>
      </Stack>
      {err && <Alert severity="warning">{err}</Alert>}
      {!d && !err && <LinearProgress />}
      {d && (
        <Stack gap={2}>
          <Typography variant="body2" color="text.secondary">
            {d.scheme_name} v{d.version_no} · {placeName(d.item.branch)} · DPD {d.item.current_dpd} · recalculated now from the live loan
          </Typography>
          {d.loan_changed && <Alert severity="warning">The loan was updated after this bulk simulation ran; figures below use the current data.</Alert>}
          {d.proposed.violations.length > 0 && (
            <Alert severity={d.proposed.violations.some((v) => v.severity === 'ERROR') ? 'warning' : 'info'}>
              {d.proposed.violations.map((v) => <div key={v.code}>{v.message}</div>)}
            </Alert>
          )}
          <Table size="small">
            <TableHead><TableRow><TableCell>Metric</TableCell><TableCell align="right">Existing</TableCell><TableCell align="right">Proposed</TableCell><TableCell align="right">Change</TableCell></TableRow></TableHead>
            <TableBody>
              {d.comparison.metrics.map((m) => (
                <TableRow key={m.metric}>
                  <TableCell>{m.label}</TableCell><TableCell align="right">{m.existing}</TableCell><TableCell align="right">{m.proposed}</TableCell>
                  <TableCell align="right" sx={(t) => ({ color: m.direction === 'BENEFIT' ? t.palette.success.main : m.direction === 'COST' ? costColor(t.palette.mode) : undefined })}>{m.change}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <Alert severity="info" icon={false}>{d.comparison.verdict}</Alert>
          <Box>
            <Typography variant="subtitle2" gutterBottom>Borrower explanation (generated)</Typography>
            <Typography variant="body2" sx={{ whiteSpace: 'pre-line' }}>{d.explanation}</Typography>
          </Box>
          <Divider />
          <Stack direction="row" gap={1}>
            {d.item.simulation_id
              ? <Button variant="contained" onClick={() => nav(`/simulations/${d.item.simulation_id}`)}>Open proposal {d.item.simulation_ref}</Button>
              : <Button variant="outlined" onClick={() => nav(`/simulate/${d.item.loan_account_id}`)}>Open in the single-loan simulator</Button>}
          </Stack>
        </Stack>
      )}
    </Drawer>
  );
}

export default function BulkSimulationDetailPage() {
  const { id } = useParams();
  const bid = Number(id);
  const nav = useNavigate();
  const { can, user } = useAuth();
  const [batch, setBatch] = useState<Batch | null>(null);
  const [summary, setSummary] = useState<BatchSummary | null>(null);
  const [items, setItems] = useState<Page<BatchItem> | null>(null);
  const [outcome, setOutcome] = useState<BatchOutcome | ''>('ELIGIBLE');
  const [search, setSearch] = useState('');
  // list filters: several values each, nothing picked = all
  const [dpd, setDpd] = useState<string[]>([]);
  const [scheme, setScheme] = useState<number[]>([]);
  const [saved, setSaved] = useState<'' | 'yes' | 'no'>('');
  const [reason, setReason] = useState('');
  const [branch, setBranch] = useState<string[]>([]);
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(50);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const [open, setOpen] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [result, setResult] = useState<{ text: string; skipped: BatchActionResult['skipped'] } | null>(null);
  const [reload, setReload] = useState(0);
  const timer = useRef<number>();

  const loadBatch = useCallback(() => api.get<Batch>(`/simulation-batches/${bid}`).then((r) => {
    setBatch(r.data);
    if (r.data.status === 'QUEUED' || r.data.status === 'RUNNING') timer.current = window.setTimeout(loadBatch, 1500);
    return r.data;
  }).catch((e) => setError(errorMessage(e))), [bid]);

  useEffect(() => { loadBatch(); return () => window.clearTimeout(timer.current); }, [loadBatch]);

  const done = batch?.status === 'COMPLETED';
  useEffect(() => {
    if (!done) return;
    api.get<BatchSummary>(`/simulation-batches/${bid}/summary`).then((r) => setSummary(r.data)).catch((e) => setError(errorMessage(e)));
  }, [done, bid, reload]);
  useEffect(() => {
    if (!done) return;
    api.get<Page<BatchItem>>(`/simulation-batches/${bid}/items`, {
      params: {
        page: page + 1, page_size: size, outcome: outcome || undefined, search: search.trim() || undefined, dpd,
        scheme_version_id: scheme, saved: saved === '' ? undefined : saved === 'yes', reason: reason || undefined,
        branch,
      },
      // lists go as repeated parameters (branch=A&branch=B): branch names may contain commas
      paramsSerializer: { indexes: null },
    }).then((r) => setItems(r.data)).catch((e) => setError(errorMessage(e)));
  }, [done, bid, page, size, outcome, search, dpd, scheme, saved, reason, branch, reload]);

  const reset = () => { setPage(0); setSel(new Set()); };
  const selectable = (i: BatchItem) => i.outcome === 'ELIGIBLE' && !i.simulation_id;
  const pageSelectable = items?.items.filter(selectable) ?? [];
  const allOnPage = pageSelectable.length > 0 && pageSelectable.every((i) => sel.has(i.id));
  const mine = batch?.created_by_id === user?.id;
  const canSubmit = can('simulation:create') && can('workflow:submit') && mine;
  const drafts = summary?.drafts ?? 0;

  /** Repeats the call while the server reports more remaining (it handles a limited number per call). */
  const repeat = async (path: string, body: object) => {
    const all: BatchActionResult = { created: [], submitted: [], skipped: [], remaining: 0 };
    for (let i = 0; i < 50; i += 1) {
      const { data } = await api.post<BatchActionResult>(`/simulation-batches/${bid}/${path}`, body);
      all.created!.push(...(data.created ?? []));
      all.submitted!.push(...(data.submitted ?? []));
      all.skipped.push(...data.skipped);
      setBusy(`${path === 'promote' ? 'Saving' : 'Submitting'}… ${(all.created!.length || all.submitted!.length).toLocaleString('en-IN')} done`);
      if (!data.remaining || (!data.created?.length && !data.submitted?.length)) break;
    }
    return all;
  };

  const promote = async (allEligible: boolean) => {
    const n = allEligible ? (summary?.eligible_loans ?? 0) - (summary?.saved ?? 0) : sel.size;
    if (!window.confirm(`Save ${allEligible ? 'all remaining eligible results' : `${n} selected result(s)`} as DRAFT proposals?\n\n` +
      'Each loan is simulated again on its current data. Loans changed since this run, or with a proposal already in progress, are skipped.')) return;
    setError(null); setResult(null); setBusy('Saving…');
    try {
      const r = await repeat('promote', allEligible ? { all_eligible: true } : { item_ids: Array.from(sel) });
      setResult({ text: `Saved ${r.created!.length} DRAFT proposal(s).`, skipped: r.skipped });
      setSel(new Set());
      setReload((x) => x + 1);
      loadBatch();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  const submitAll = async () => {
    if (!window.confirm(`Submit all ${drafts.toLocaleString('en-IN')} DRAFT proposal(s) saved from this bulk simulation to the checker?\n\n` +
      'Each proposal is checked as usual (only its maker can submit, no blocking policy violations). Checkers and approvers still act on each one.')) return;
    setError(null); setResult(null); setBusy('Submitting…');
    try {
      const r = await repeat('submit', { all_eligible: true });
      setResult({ text: `Submitted ${r.submitted!.length} proposal(s) to the checker.`, skipped: r.skipped });
      setReload((x) => x + 1);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  if (!batch) return <Box>{error ? <ErrorAlert error={error} /> : <LinearProgress />}</Box>;
  const running = batch.status === 'QUEUED' || batch.status === 'RUNNING';
  const pct = batch.total_loans ? Math.round((batch.processed_loans / batch.total_loans) * 100) : 0;
  const multiScheme = batch.schemes.length > 1;
  const branches = summary?.by_branch.map((b) => b.branch).filter(Boolean) ?? [];
  const filterCount = 2 + (branches.length > 1 ? 1 : 0) + (multiScheme ? 1 : 0);
  const unsaved = summary ? summary.eligible_loans - summary.saved : 0;
  const showOutcome = outcome !== 'ELIGIBLE';   // every row on the Eligible tab is eligible: the badge adds nothing there
  const columns = 9 + (multiScheme ? 1 : 0) + (showOutcome ? 1 : 0);

  return (
    <Box>
      <PageHeader back="/bulk-simulations" title={`${batch.batch_ref}${batch.name ? ` – ${batch.name}` : ''}`}
        subtitle={`${MODE_LABEL[batch.scheme_mode]}: ${batch.schemes.map((s) => `${s.scheme_name} v${s.version_no}`).join(batch.scheme_mode === 'AUTO' ? ' → ' : ', ')} · run by ${batch.created_by} on ${fmtDate(batch.created_at)}`}
        actions={
          <>
            <Button startIcon={<ReplayIcon />} onClick={() => nav('/simulate/bulk')}>New bulk simulation</Button>
            {done && <Button startIcon={<XlsIcon />} variant="outlined" onClick={() => download(`/simulation-batches/${bid}/export.xlsx`, `${batch.batch_ref}.xlsx`).catch((e) => setError(errorMessage(e)))}>Excel</Button>}
            {done && summary && summary.saved > 0 && (
              <Button startIcon={<OpenIcon />} variant="outlined" onClick={() => nav(`/simulations?batch_id=${bid}`)}>
                Proposals &amp; Approvals ({summary.saved.toLocaleString('en-IN')})
              </Button>
            )}
            {done && canSubmit && drafts > 0 && (
              <Button startIcon={<SendIcon />} variant="contained" disabled={Boolean(busy)} onClick={submitAll}>
                Submit all {drafts.toLocaleString('en-IN')} drafts
              </Button>
            )}
          </>
        } />
      <ErrorAlert error={error} />
      {running && (
        <Paper sx={{ p: 2, mb: 2 }}>
          <Typography gutterBottom>Simulating {batch.processed_loans.toLocaleString('en-IN')} of {batch.total_loans.toLocaleString('en-IN')} loans…</Typography>
          <LinearProgress variant="determinate" value={pct} />
          <Typography variant="caption" color="text.secondary">You can leave this page; the run continues.</Typography>
        </Paper>
      )}
      {batch.status === 'FAILED' && <Alert severity="error" sx={{ mb: 2 }}>The bulk simulation failed: {batch.error_message}</Alert>}
      {busy && <Alert severity="info" icon={<CircularProgress size={18} />} sx={{ mb: 2 }}>{busy}</Alert>}
      {result && (
        <Alert severity={result.skipped.length ? 'warning' : 'success'} sx={{ mb: 2 }} onClose={() => setResult(null)}>
          {result.text}{result.skipped.length > 0 && ` ${result.skipped.length} not done:`}
          {result.skipped.length > 0 && (
            <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
              {result.skipped.slice(0, 15).map((s, i) => <li key={i}><b>{s.loan_account_number ?? s.simulation_ref}</b>: {s.reason}</li>)}
              {result.skipped.length > 15 && <li>and {result.skipped.length - 15} more (see the Excel export)</li>}
            </Box>
          )}
        </Alert>
      )}

      {done && summary && (
        <>
          <GridBox min={170}>
            <StatCard label="Loans simulated" value={summary.loans.toLocaleString('en-IN')} hint={`POS ${inr(summary.total_pos)}`} />
            <StatCard label="Eligible" value={summary.eligible_loans.toLocaleString('en-IN')} color="success.main" hint={`POS ${inr(summary.eligible_pos)}`} />
            <StatCard label="Not eligible" value={summary.ineligible_loans.toLocaleString('en-IN')} color="warning.main" hint="Scheme rules not met" />
            <StatCard label="Errors" value={summary.error_loans.toLocaleString('en-IN')} color={summary.error_loans ? 'error.main' : undefined} hint="Could not be calculated" />
            <StatCard label="Saved as proposals" value={summary.saved.toLocaleString('en-IN')} hint={summary.saved ? (drafts ? `${drafts.toLocaleString('en-IN')} still in draft` : 'All submitted') : 'None yet'} />
          </GridBox>

          <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', lg: '3fr 2fr' }, my: 2 }}>
            <Paper sx={{ p: 2 }}>
              <Typography variant="subtitle1" gutterBottom>By scheme</Typography>
              <Table size="small" sx={{ '& td.num, & th.num': { whiteSpace: 'nowrap' } }}>
                <TableHead><TableRow>
                  <TableCell>Scheme</TableCell><TableCell className="num" align="right">Eligible</TableCell>
                  <TableCell className="num" align="right">Not eligible</TableCell><TableCell className="num" align="right">Errors</TableCell>
                  <TableCell align="right">Monthly EMI change*</TableCell><TableCell align="right">Extra interest*</TableCell><TableCell align="right">Overdue capitalised*</TableCell>
                </TableRow></TableHead>
                <TableBody>
                  {summary.per_scheme.map((s) => (
                    <TableRow key={s.id}>
                      <TableCell>{s.scheme_name} v{s.version_no}</TableCell>
                      <TableCell className="num" align="right" sx={{ color: 'success.main' }}>{s.eligible}</TableCell>
                      <TableCell className="num" align="right" sx={{ color: s.ineligible ? 'warning.main' : undefined }}>{s.ineligible}</TableCell>
                      <TableCell className="num" align="right" sx={{ color: s.error ? 'error.main' : undefined }}>{s.error}</TableCell>
                      <TableCell className="num" align="right">{signedInr(String(toNumber(s.proposed_emi) - toNumber(s.existing_emi)))}</TableCell>
                      <TableCell className="num" align="right">{inr(s.additional_interest)}</TableCell><TableCell className="num" align="right">{inr(s.overdue_capitalised)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <Typography variant="caption" color="text.secondary">* Totals over eligible loans.</Typography>
              <Typography variant="subtitle2" sx={{ mt: 2, mb: 0.5 }}>By DPD bucket (loans)</Typography>
              <Stack direction="row" gap={1} flexWrap="wrap">
                {summary.by_dpd.filter((b) => b.ELIGIBLE + b.INELIGIBLE + b.ERROR > 0).map((b) => (
                  <Chip key={b.bucket} size="small" variant="outlined" onClick={() => { setDpd([b.bucket]); setOutcome(''); reset(); }}
                    label={`${b.bucket}: ${b.ELIGIBLE} eligible · ${b.INELIGIBLE} not eligible${b.ERROR ? ` · ${b.ERROR} errors` : ''}`} />
                ))}
              </Stack>
            </Paper>
            <Paper sx={{ p: 2 }}>
              <Typography variant="subtitle1" gutterBottom>Why loans were not eligible</Typography>
              {summary.top_reasons.length === 0 && <Typography variant="body2" color="text.secondary">Every loan qualified.</Typography>}
              {(['INELIGIBLE', 'ERROR'] as const).map((o) => {
                const rs = summary.top_reasons.filter((r) => r.outcome === o);
                if (!rs.length) return null;
                return (
                  <Box key={o} sx={{ mb: 1.5 }}>
                    <Typography variant="subtitle2" color={o === 'ERROR' ? 'error.main' : 'warning.main'} sx={{ mb: 0.5 }}>
                      {o === 'ERROR' ? `Could not be calculated (${summary.error_loans})` : `Scheme rules not met (${summary.ineligible_loans})`}
                    </Typography>
                    {rs.map((r) => (
                      <Stack key={r.code} direction="row" alignItems="flex-start" gap={1} role="button" tabIndex={0}
                        sx={{ mb: 0.75, p: 0.5, borderRadius: 1, cursor: 'pointer', '&:hover': { bgcolor: 'action.hover' } }}
                        onClick={() => { setReason(r.code); setOutcome(r.outcome); reset(); }}
                        onKeyDown={(e) => { if (e.key === 'Enter') { setReason(r.code); setOutcome(r.outcome); reset(); } }}>
                        <Chip size="small" label={r.count} color={o === 'ERROR' ? 'error' : 'warning'} />
                        <Box sx={{ minWidth: 0 }}>
                          <Typography variant="body2">{r.title}</Typography>
                          {r.example !== r.title && (
                            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', overflowWrap: 'anywhere' }}>
                              Example: {r.example}
                            </Typography>
                          )}
                        </Box>
                      </Stack>
                    ))}
                  </Box>
                );
              })}
              {summary.top_reasons.length > 0 && <Typography variant="caption" color="text.secondary">Click a reason to list those loans. Figures in an example are from one loan.</Typography>}
            </Paper>
          </Box>

          <Paper>
            <Stack direction={{ xs: 'column', md: 'row' }} alignItems={{ md: 'center' }} sx={{ borderBottom: 1, borderColor: 'divider', pr: 1.5 }}>
              <Tabs value={outcome} onChange={(_, v) => { setOutcome(v); reset(); }} sx={{ flex: 1 }}>
                <Tab value="ELIGIBLE" label={`Eligible (${summary.eligible_loans})`} />
                <Tab value="INELIGIBLE" label={`Not eligible (${summary.ineligible_loans})`} />
                <Tab value="ERROR" label={`Errors (${summary.error_loans})`} />
                <Tab value="" label="All" />
              </Tabs>
              {can('simulation:create') && (
                <Stack direction="row" gap={1}>
                  <Button size="small" variant="outlined" startIcon={<SaveIcon />} disabled={!sel.size || Boolean(busy)} onClick={() => promote(false)}>
                    {sel.size ? `Save ${sel.size} selected` : 'Save selected'}
                  </Button>
                  <Button size="small" variant="outlined" startIcon={<SaveIcon />} disabled={Boolean(busy) || unsaved <= 0}
                    onClick={() => promote(true)}>{unsaved > 0 ? `Save all ${unsaved.toLocaleString('en-IN')} unsaved eligible` : 'All eligible saved'}</Button>
                </Stack>
              )}
            </Stack>
            <Box sx={{ p: 1.5, display: 'grid', gap: 1.5, gridTemplateColumns: { xs: '1fr', md: `2fr repeat(${filterCount}, 1fr)` } }}>
              <TextField size="small" label="Search loan number or borrower name" value={search} onChange={(e) => { setSearch(e.target.value); reset(); }} />
              <MultiPick label="DPD bucket" options={[...DPD_BUCKETS]} value={dpd} getLabel={placeName} getKey={(b) => b}
                empty="All" onChange={(v) => { setDpd(v); reset(); }} />
              {branches.length > 1 && (
                <MultiPick label="Branch" options={branches} value={branch} getLabel={placeName} getKey={(b) => b}
                  empty="All" onChange={(v) => { setBranch(v); reset(); }} />
              )}
              {multiScheme && (
                <MultiPick label="Scheme" options={batch.schemes} value={batch.schemes.filter((s) => scheme.includes(s.id))}
                  getLabel={(s) => `${s.scheme_name} v${s.version_no}`} getKey={(s) => s.id}
                  empty="All" onChange={(v) => { setScheme(v.map((s) => s.id)); reset(); }} />
              )}
              <TextField size="small" select label="Saved as proposal" value={saved} onChange={(e) => { setSaved(e.target.value as '' | 'yes' | 'no'); reset(); }}>
                <MenuItem value="">Any</MenuItem><MenuItem value="yes">Saved</MenuItem><MenuItem value="no">Not saved</MenuItem>
              </TextField>
            </Box>
            {reason && (
              <Alert severity="info" sx={{ mx: 1.5, mb: 1 }} action={<Button size="small" onClick={() => { setReason(''); reset(); }}>Clear</Button>}>
                Showing loans for: {summary.top_reasons.find((r) => r.code === reason)?.title ?? reason}
              </Alert>
            )}
            <TableContainer sx={{ maxHeight: '75vh' }}>
              <Table size="small" stickyHeader sx={{ '& td.num': { whiteSpace: 'nowrap' } }}>
                <TableHead>
                  <TableRow>
                    <TableCell padding="checkbox">
                      <Checkbox size="small" checked={allOnPage} disabled={!pageSelectable.length}
                        onChange={(e) => {
                          const next = new Set(sel);
                          pageSelectable.forEach((i) => (e.target.checked ? next.add(i.id) : next.delete(i.id)));
                          setSel(next);
                        }} />
                    </TableCell>
                    <TableCell>Loan / Borrower</TableCell><TableCell>Branch</TableCell><TableCell align="right">DPD</TableCell>
                    <TableCell align="right">POS</TableCell>{multiScheme && <TableCell>Scheme</TableCell>}{showOutcome && <TableCell>Outcome</TableCell>}
                    <TableCell align="right">EMI now → proposed</TableCell><TableCell align="right">Tenure</TableCell>
                    <TableCell align="right">Extra interest</TableCell><TableCell>Proposal</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {items?.items.map((i) => (
                    <TableRow key={i.id} hover sx={{ cursor: 'pointer' }} onClick={() => setOpen(i.id)}>
                      <TableCell padding="checkbox" onClick={(e) => e.stopPropagation()}>
                        <Checkbox size="small" disabled={!selectable(i)} checked={sel.has(i.id)}
                          onChange={(e) => { const n = new Set(sel); if (e.target.checked) n.add(i.id); else n.delete(i.id); setSel(n); }} />
                      </TableCell>
                      <TableCell>{i.loan_account_number}<br /><small>{i.customer_name}</small></TableCell>
                      <TableCell>
                        {placeName(i.branch)}<br />
                        {i.product && <Tooltip title={i.product}><small>{productLabel(i.product)}</small></Tooltip>}
                      </TableCell>
                      <TableCell align="right">{i.current_dpd}</TableCell>
                      <TableCell className="num" align="right">{inr(i.principal_outstanding)}</TableCell>
                      {multiScheme && <TableCell>{i.scheme_name ? `${i.scheme_name} v${i.scheme_version_no}` : '–'}</TableCell>}
                      {showOutcome && (
                        <TableCell>
                          <Tooltip title={blocking(i).map((r) => r.message).join(' ')}>
                            <Chip size="small" color={OUTCOME_COLOR[i.outcome]} label={OUTCOME_LABEL[i.outcome]} />
                          </Tooltip>
                          {i.outcome !== 'ELIGIBLE' && blocking(i)[0] && (
                            <Typography variant="caption" display="block" color="text.secondary" sx={{ maxWidth: 260 }} noWrap>{blocking(i)[0].message}</Typography>
                          )}
                        </TableCell>
                      )}
                      <TableCell className="num" align="right">
                        {i.proposed_emi ? <>{inr(i.existing_emi)} → <b>{inr(i.proposed_emi)}</b>{emiCut(i)}</> : '–'}
                      </TableCell>
                      <TableCell className="num" align="right">{i.proposed_tenure != null ? `${i.existing_tenure} → ${i.proposed_tenure}` : '–'}</TableCell>
                      <TableCell className="num" align="right" sx={{ color: toNumber(i.additional_interest) > 0 ? 'warning.main' : 'success.main' }}>
                        {i.additional_interest != null ? inr(i.additional_interest) : '–'}
                      </TableCell>
                      <TableCell onClick={(e) => e.stopPropagation()}>
                        {i.simulation_id
                          ? <Stack direction="row" gap={0.5} alignItems="center">
                              <RouterLink to={`/simulations/${i.simulation_id}`}>{i.simulation_ref}</RouterLink>
                              {i.simulation_status && <StatusChip status={i.simulation_status} />}
                            </Stack>
                          : i.promote_note ? <Tooltip title={i.promote_note}><Chip size="small" variant="outlined" label="Not saved" /></Tooltip> : ''}
                      </TableCell>
                    </TableRow>
                  ))}
                  {items && items.items.length === 0 && (
                    <TableRow><TableCell colSpan={columns} align="center" sx={{ py: 4, color: 'text.secondary' }}>No loans in this view.</TableCell></TableRow>
                  )}
                </TableBody>
              </Table>
            </TableContainer>
            <TablePagination component="div" count={items?.total ?? 0} page={page} rowsPerPage={size} rowsPerPageOptions={[25, 50, 100, 200]}
              onPageChange={(_, p) => setPage(p)} onRowsPerPageChange={(e) => { setSize(Number(e.target.value)); setPage(0); }} />
          </Paper>
        </>
      )}
      <ItemDrawer batchId={bid} itemId={open} onClose={() => setOpen(null)} />
    </Box>
  );
}
