import {
  Alert, Box, Button, Chip, Divider, IconButton, LinearProgress, Link, ListItemText, Menu, MenuItem, Paper, Stack, Tab,
  Table, TableBody, TableCell,
  TableHead, TableRow, Tabs, Tooltip, Typography, alpha,
} from '@mui/material';
import CalculateIcon from '@mui/icons-material/Calculate';
import CallIcon from '@mui/icons-material/CallOutlined';
import SyncIcon from '@mui/icons-material/Sync';
import DeleteIcon from '@mui/icons-material/DeleteOutline';
import EditIcon from '@mui/icons-material/Edit';
import UploadIcon from '@mui/icons-material/UploadFile';
import DownloadIcon from '@mui/icons-material/FileDownloadOutlined';
import MoreIcon from '@mui/icons-material/ExpandMore';
import { ChangeEvent, ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api, download, errorMessage } from '../api/client';
import type { Loan, ScheduleRow, SimulationSummary } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { CopyButton, ErrorAlert, Field, GridBox, HelpLabel, PageHeader, StatusChip } from '../components/common';
import { RowStatus, ScheduleTable, scheduleTotals } from '../components/ScheduleView';
import { confirmDeleteLoan } from '../utils/deleteLoan';
import {
  assetClassInfo, daysBetween, fmtDate, fmtPhone, inr, isoDay, loanStatusInfo, placeName, statusLabel, titleCase, toNumber, vehicleConditionLabel,
} from '../utils/format';

/** Section heading inside a card. */
function SectionTitle({ children }: { children: ReactNode }) {
  return <Typography variant="overline" color="text.secondary" sx={{ display: 'block', lineHeight: 2, mb: 0.5 }}>{children}</Typography>;
}

/** A value with an optional small caption under it (e.g. "in 6 days"). */
function WithNote({ value, note, tone }: { value: ReactNode; note?: ReactNode; tone?: 'error' | 'warning' | 'success' }) {
  return (
    <>
      <Box component="span" sx={tone ? { color: `${tone}.main` } : undefined}>{value}</Box>
      {note && <Typography variant="caption" component="div" color={tone ? `${tone}.main` : 'text.secondary'}>{note}</Typography>}
    </>
  );
}

interface SchedResp { rows: (ScheduleRow & { status: string })[]; validation_notes: string[] }

/** Sub-tabs of the loan page; the open one is kept in the URL (?tab=) so Back and refresh return to it. */
const TABS = ['overview', 'position', 'schedule', 'history'] as const;
type LoanTab = typeof TABS[number];

export default function LoanDetailPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const requested = params.get('tab') as LoanTab | null;
  const canHistory = can('simulation:read');
  const tab: LoanTab = requested && TABS.includes(requested) && (requested !== 'history' || canHistory) ? requested : 'overview';
  const setTab = (t: LoanTab) => setParams(t === 'overview' ? {} : { tab: t }, { replace: true });
  const [loan, setLoan] = useState<Loan | null>(null);
  const [sched, setSched] = useState<SchedResp | null>(null);
  const [sims, setSims] = useState<SimulationSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);  // data checks from the last schedule upload
  const [showZero, setShowZero] = useState(false);  // Position tab: show ₹0 overdue components
  // Schedule tab
  const [schedFilter, setSchedFilter] = useState<'ALL' | 'PAID' | 'OVERDUE' | 'UPCOMING'>('ALL');
  const [scrollTo, setScrollTo] = useState<{ no: number; nonce: number } | undefined>();
  const [manageAnchor, setManageAnchor] = useState<HTMLElement | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const load = useCallback(() => {
    api.get<Loan>(`/loans/${id}`).then((r) => setLoan(r.data)).catch((e) => setError(errorMessage(e)));
    api.get<SchedResp>(`/loans/${id}/schedule`).then((r) => setSched(r.data));
    if (can('simulation:read'))
      api.get('/simulations', { params: { loan_account_id: id, page_size: 50 } }).then((r) => setSims(r.data.items));
  }, [id, can]);

  useEffect(load, [load]);

  const upload = async (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (!f) return;
    setError(null);
    const fd = new FormData();
    fd.append('file', f);
    setWarnings([]);
    try {
      const { data } = await api.post<{ rows: number; notes?: string[]; warnings?: string[] }>(`/loans/${id}/schedule/upload`, fd);
      setMsg(data.notes?.length ? `Schedule uploaded: ${data.notes.join('; ')}.` : `${data.rows} schedule rows loaded.`);
      setWarnings(data.warnings || []);
      load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const remove = async () => {
    if (!loan) return;
    setError(null);
    try {
      const done = await confirmDeleteLoan(loan);
      if (done) nav('/loans', { state: { message: done } });
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  if (!loan) return error ? <ErrorAlert error={error} /> : <LinearProgress />;
  const allRows = [...(sched?.rows || [])].sort((a, b) => a.instalment_no - b.instalment_no);
  const future = allRows.filter((r) => r.status === 'FUTURE');

  // Display-only status cues, from LMS fields (DPD and overdue come from the LMS, not computed here).
  const status = loanStatusInfo(loan.loan_status);
  const dpd = loan.current_dpd || 0;
  const overdue = toNumber(loan.total_overdue);
  const asset = assetClassInfo(loan.npa_flag, loan.npa_sub_class);
  // Position tab: EMI counts from the LMS; the overdue count is the LMS EMI balance when given.
  // The LMS can report part-EMIs (e.g. 7.01 paid, 0.99 outstanding) and the API may send them as strings: always numbers here.
  const emisDue = toNumber(loan.emis_due ?? 0);
  const emisPaid = toNumber(loan.emis_paid ?? 0);
  const emisFuture = toNumber(loan.emis_pending ?? 0);
  const emisOverdue = loan.emis_balance != null ? toNumber(loan.emis_balance) : Math.max(emisDue - emisPaid, 0);
  const emisTotal = emisPaid + emisOverdue + emisFuture;
  const pos = toNumber(loan.principal_outstanding);
  const dataAge = daysBetween(loan.data_as_of_date, isoDay(new Date()));
  const components = [...loan.overdue_components].sort((a, b) => toNumber(b.amount) - toNumber(a.amount));
  const zeroCount = components.filter((o) => toNumber(o.amount) === 0).length;
  const shownComponents = showZero ? components : components.filter((o) => toNumber(o.amount) !== 0);

  // Schedule tab. Rows are BILLED (already due) or FUTURE. The LMS gives counts, not per-row payments, so billed rows
  // are marked oldest-first: the first (billed - overdue) are paid, the latest `overdue` are unpaid.
  const billed = allRows.filter((r) => r.status === 'BILLED');
  // whole instalments: a part-paid EMI (0.99 outstanding) still counts as one unpaid instalment; a rounding
  // remainder (0.004) does not
  const overdueRows = Math.min(Math.max(Math.ceil(emisOverdue - 0.005), 0), billed.length);
  const firstOverdueNo = overdueRows > 0 ? billed[billed.length - overdueRows].instalment_no : null;
  const nextDueNo = future[0]?.instalment_no ?? null;
  const rowStatus = (r: ScheduleRow): RowStatus => {
    if ((r as ScheduleRow & { status?: string }).status === 'BILLED') {
      return firstOverdueNo != null && r.instalment_no >= firstOverdueNo
        ? { label: 'Overdue', tone: 'error', hint: 'Unpaid per the LMS overdue EMI count (latest billed instalments).' }
        : { label: 'Paid', tone: 'success', hint: 'Treated as paid: the LMS reports this many EMIs paid, oldest first.' };
    }
    return r.instalment_no === nextDueNo ? { label: 'Next due', tone: 'info' } : { label: 'Scheduled', tone: 'default' };
  };
  const counts = {
    ALL: allRows.length,
    PAID: billed.length - overdueRows,
    OVERDUE: overdueRows,
    UPCOMING: future.length,
  };
  const shownRows = allRows.filter((r) => {
    const s = rowStatus(r).label;
    return schedFilter === 'ALL' || (schedFilter === 'PAID' && s === 'Paid') || (schedFilter === 'OVERDUE' && s === 'Overdue')
      || (schedFilter === 'UPCOMING' && (s === 'Next due' || s === 'Scheduled'));
  });
  const shownTotals = scheduleTotals(shownRows);
  // Billed instalments missing from the uploaded schedule (it held only future rows).
  const missingBefore = billed.length === 0 && nextDueNo != null && nextDueNo > 1 ? nextDueNo - 1 : 0;

  const exportCsv = () => {
    const esc = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const lines = [['Instalment', 'Due date', 'Status', 'Opening principal', 'EMI', 'Principal', 'Interest', 'Closing principal']]
      .concat(shownRows.map((r) => [String(r.instalment_no), r.due_date, rowStatus(r).label, String(r.opening_principal ?? ''),
        String(r.emi), String(r.principal_component), String(r.interest_component), String(r.closing_principal ?? '')]));
    const blob = new Blob([lines.map((l) => l.map(esc).join(',')).join('\r\n')], { type: 'text/csv' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `repayment_schedule_${loan.loan_account_number}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const startUpload = () => {
    setManageAnchor(null);
    if (loan.has_actual_schedule && !window.confirm(
      `Replace the repayment schedule of loan ${loan.loan_account_number}?\n\n`
      + `The current schedule (${allRows.length} instalments) will be overwritten by the file you choose. `
      + 'Simulations use the new schedule from then on. The replacement is recorded in the audit log.',
    )) return;
    fileInput.current?.click();
  };
  const nextDueIn = daysBetween(loan.data_as_of_date, loan.next_due_date);
  const sinceLastPaid = daysBetween(loan.last_payment_date, loan.data_as_of_date);
  const rate = toNumber(loan.interest_rate);
  const rateShort = `${rate.toFixed(2)}% p.a.`;
  const rateExact = String(loan.interest_rate);
  const hub = placeName(loan.branch.name);
  const hubLabel = loan.branch.code && loan.branch.code.toUpperCase() !== loan.branch.name.toUpperCase()
    ? `${hub} (${loan.branch.code})` : hub;
  const phoneDigits = (loan.mobile_number || '').replace(/\D/g, '');

  return (
    <Box>
      <PageHeader
        back="/loans"
        title={`${loan.loan_account_number} — ${loan.customer_name}`}
        subtitle={`${placeName(loan.branch.name)} · ${titleCase(loan.product.name)} · Data as of ${fmtDate(loan.data_as_of_date)}`}
        actions={<>
          {can('loan:write') && <Button startIcon={<EditIcon />} onClick={() => nav(`/loans/${id}/edit`)}>Edit</Button>}
          {can('loan:delete') && <Button color="error" startIcon={<DeleteIcon />} onClick={remove}>Delete</Button>}
          {can('simulation:create') && (loan.restructure_status !== 'NORMAL' ? (
            <Tooltip title={`Already ${loan.restructure_status === 'RESTRUCTURED' ? 'restructured' : 'rescheduled'}${loan.restructured_on ? ` on ${fmtDate(loan.restructured_on)}` : ''} under ${loan.restructure_ref}. Relief is allowed only once per loan.`}>
              <span><Button variant="contained" startIcon={<CalculateIcon />} disabled>Simulate relief schemes</Button></span>
            </Tooltip>
          ) : (
            <Button variant="contained" startIcon={<CalculateIcon />} disabled={Boolean(loan.flags?.length)}
              onClick={() => nav(`/simulate/${id}`)}>Simulate relief schemes</Button>
          ))}
        </>}
      />
      {loan.restructure_status !== 'NORMAL' && (
        <Alert severity={loan.restructure_status === 'RESTRUCTURED' ? 'warning' : 'info'} sx={{ mb: 2 }}>
          This loan was <b>{loan.restructure_status === 'RESTRUCTURED' ? 'restructured' : 'rescheduled'}</b>
          {loan.restructured_on && <> on {fmtDate(loan.restructured_on)}</>} under proposal {loan.restructure_ref}.
          The figures below are from the latest LMS data
          {canHistory && <>; see the <Link component="button" variant="body2" sx={{ verticalAlign: 'baseline' }}
            onClick={() => setTab('history')}>restructuring history</Link></>}.
        </Alert>
      )}
      {loan.in_progress_ref && (
        <Alert severity="info" sx={{ mb: 2 }}>
          Proposal <b>{loan.in_progress_ref}</b> for this loan is already in the approval workflow.
        </Alert>
      )}
      {(loan.flags || []).map((f) => <Alert key={f} severity="warning" sx={{ mb: 2 }}>{f}</Alert>)}
      <ErrorAlert error={error} />
      {msg && <Alert severity="success" sx={{ mb: 2 }} onClose={() => setMsg(null)}>{msg}</Alert>}

      {/* Key identifiers and status, visible on every tab. */}
      <Paper sx={{ px: 2, py: 1.25, mb: 2 }}>
        <Stack direction="row" alignItems="center" flexWrap="wrap" columnGap={3} rowGap={1}
          divider={<Divider orientation="vertical" flexItem />}>
          <Box>
            <Typography variant="caption" color="text.secondary" component="div">Customer ID</Typography>
            <Typography variant="body2" fontWeight={600} component="span">{loan.customer_id}</Typography>
            <CopyButton text={loan.customer_id} label="customer ID" />
          </Box>
          <Box>
            <Typography variant="caption" color="text.secondary" component="div">Vehicle no.</Typography>
            <Typography variant="body2" fontWeight={600} component="span">{loan.vehicle_registration_number || '-'}</Typography>
            <CopyButton text={loan.vehicle_registration_number} label="vehicle number" />
          </Box>
          <Box>
            <Typography variant="caption" color="text.secondary" component="div">Contact</Typography>
            <Typography variant="body2" fontWeight={600} component="span">{fmtPhone(loan.mobile_number)}</Typography>
            {phoneDigits && (
              <Tooltip title="Call">
                <IconButton size="small" href={`tel:${phoneDigits}`} aria-label="Call customer" sx={{ p: 0.25, ml: 0.5 }}>
                  <CallIcon sx={{ fontSize: 14 }} />
                </IconButton>
              </Tooltip>
            )}
            <CopyButton text={phoneDigits} label="contact number" />
          </Box>
          <Stack direction="row" gap={1} flexWrap="wrap" alignItems="center">
            <Tooltip title={loan.loan_status ? `LMS status: ${loan.loan_status}` : ''}>
              <Chip size="small" label={status.label} color={status.tone} />
            </Tooltip>
            {dpd > 0 || overdue > 0
              ? <Chip size="small" color="error" label={`Overdue ${inr(overdue)}${dpd > 0 ? ` · ${dpd} DPD` : ''}`}
                  onClick={() => setTab('position')} />
              : <Chip size="small" color="success" variant="outlined" label="No overdue" />}
            {asset.tone !== 'success' && (
              <Tooltip title={asset.help}>
                <Chip size="small" color={asset.tone} variant="outlined" label={asset.isNpa && asset.label !== 'NPA' ? `NPA · ${asset.label}` : asset.label} />
              </Tooltip>
            )}
            {loan.restructure_status !== 'NORMAL' && (
              <Chip size="small" color="warning" variant="outlined" label={statusLabel(loan.restructure_status)} />
            )}
          </Stack>
        </Stack>
      </Paper>

      <Paper sx={{ mb: 2 }}>
        <Tabs value={tab} onChange={(_, v: LoanTab) => setTab(v)} variant="scrollable" allowScrollButtonsMobile
          sx={{ minHeight: 44, '& .MuiTab-root': { minHeight: 44, py: 0.75 } }}>
          <Tab value="overview" label="Overview" />
          <Tab value="position" label="Position & overdue" />
          <Tab value="schedule" iconPosition="end" label="Repayment schedule"
            icon={!loan.has_actual_schedule || sched?.validation_notes.length
              ? <Chip size="small" color="warning" label="!" sx={{ height: 18, minWidth: 18 }} /> : undefined} />
          {canHistory && (
            <Tab value="history" iconPosition="end" label="Restructuring history"
              icon={<Chip size="small" label={sims.length} sx={{ height: 20 }} />} />
          )}
        </Tabs>
      </Paper>

      {tab === 'overview' && <>
      <Box sx={{ display: 'grid', gap: 2, mb: 2, gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' } }}>
        <Paper sx={{ p: 2 }}>
          <SectionTitle>Customer &amp; branch</SectionTitle>
          <GridBox cols={2}>
            <Field label="Customer ID" value={<>{loan.customer_id}<CopyButton text={loan.customer_id} label="customer ID" /></>} />
            <Field label="Contact no." value={<>{fmtPhone(loan.mobile_number)}<CopyButton text={phoneDigits} label="contact number" /></>} />
            <Field label="State" value={placeName(loan.branch.state)} />
            <Field label="Hub branch" value={hubLabel} />
            <Field label="Spoke branch" value={placeName(loan.spoke_branch) || '-'} />
            {loan.dealer_name && <Field label="Dealer / DSA" value={titleCase(loan.dealer_name)} />}
          </GridBox>
        </Paper>
        <Paper sx={{ p: 2 }}>
          <SectionTitle>Vehicle</SectionTitle>
          <GridBox cols={2}>
            <Field label="Vehicle no." value={<>{loan.vehicle_registration_number || '-'}
              <CopyButton text={loan.vehicle_registration_number} label="vehicle number" /></>} />
            <Field label="Vehicle condition" value={loan.vehicle_condition
              ? <Chip size="small" variant="outlined" label={vehicleConditionLabel(loan.vehicle_condition)} /> : '-'} />
            <Field label="Manufacturer" value={titleCase(loan.manufacturer) || '-'} />
            <Field label="Loan product" value={titleCase(loan.product.name)} />
          </GridBox>
        </Paper>
      </Box>

      <Paper sx={{ p: 2, mb: 2 }}>
        <SectionTitle>Current standing</SectionTitle>
        <GridBox cols={4}>
          <Field label="Loan status" value={
            <Tooltip title={loan.loan_status ? `LMS status: ${loan.loan_status}` : ''}>
              <Chip size="small" label={status.label} color={status.tone} />
            </Tooltip>} />
          <Field label="Next due" value={
            <WithNote value={fmtDate(loan.next_due_date)}
              tone={nextDueIn != null && nextDueIn < 0 ? 'error' : undefined}
              note={nextDueIn == null ? undefined : nextDueIn < 0 ? `${-nextDueIn} days past due`
                : nextDueIn === 0 ? 'Due today' : `In ${nextDueIn} days (as of ${fmtDate(loan.data_as_of_date)})`} />} />
          <Field label="Last payment" value={
            <WithNote value={fmtDate(loan.last_payment_date)}
              tone={dpd > 0 ? 'error' : undefined}
              note={<>
                {sinceLastPaid != null && `${sinceLastPaid} days ago`}
                {dpd > 0 && <> · {dpd} DPD</>}
                {' · '}<Link component="button" variant="caption" sx={{ verticalAlign: 'baseline' }}
                  onClick={() => setTab('position')}>View overdue</Link>
              </>} />} />
          <Field label="Closure date" value={loan.closure_date ? fmtDate(loan.closure_date)
            : <Typography variant="body2" component="span" color="text.secondary">Not closed</Typography>} />
        </GridBox>

        <Divider sx={{ my: 2 }} />
        <SectionTitle>Sanction terms</SectionTitle>
        {loan.restructure_status !== 'NORMAL' && (
          <Typography variant="caption" color="warning.main" component="div" sx={{ mb: 1 }}>
            These are the original sanction terms, before the {statusLabel(loan.restructure_status).toLowerCase()}
            {loan.restructured_on && <> of {fmtDate(loan.restructured_on)}</>}. Current EMI and tenure are in the
            repayment schedule.
          </Typography>
        )}
        <GridBox cols={4}>
          <Field label="Original loan amount" value={inr(loan.original_loan_amount)} />
          <Field label="Original tenure" value={`${loan.original_tenure} instalments`} />
          <Field label="Current interest rate" value={
            <Tooltip title={`Exact rate: ${rateExact}% p.a.`}>
              <span>{rateShort} ({statusLabel(loan.interest_rate_type)})</span>
            </Tooltip>} />
          <Field label="Original EMI" value={`${inr(loan.emi_amount)} ${statusLabel(loan.emi_frequency).toLowerCase()}`} />
        </GridBox>

        <Divider sx={{ my: 2 }} />
        <SectionTitle>Schedule</SectionTitle>
        <GridBox cols={4}>
          <Field label="First disbursement" value={fmtDate(loan.disbursement_date)} />
          <Field label="EMI start" value={fmtDate(loan.first_emi_date)} />
          <Field label="EMI end" value={fmtDate(loan.maturity_date)} />
          <Field label="Due day" value={loan.due_day} />
        </GridBox>
      </Paper>
      </>}

      {tab === 'position' && <>
      <Paper sx={{ p: 2, mb: 2 }}>
        <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={1} sx={{ mb: 2 }}>
          <SectionTitle>Collections position</SectionTitle>
          <Tooltip title="Date of the LMS data on this page. Payments made after it are not reflected.">
            <Chip size="small" variant="outlined" icon={<SyncIcon />}
              color={dataAge != null && dataAge > 3 ? 'warning' : 'default'}
              label={`LMS data as of ${fmtDate(loan.data_as_of_date)}${dataAge != null && dataAge > 0 ? ` · ${dataAge} day${dataAge === 1 ? '' : 's'} old` : ''}`} />
          </Tooltip>
        </Stack>

        {/* Risk KPIs first. */}
        <GridBox cols={4}>
          <Box sx={{ p: 1.5, borderRadius: 1, bgcolor: (t) => (overdue > 0 ? alpha(t.palette.error.main, 0.06) : t.palette.action.hover), border: 1, borderColor: overdue > 0 ? 'error.light' : 'divider' }}>
            <HelpLabel label="Total overdue" help="Sum of the overdue components below: EMIs and charges due but not paid." />
            <Typography variant="h6" color={overdue > 0 ? 'error.main' : 'text.primary'}>{inr(loan.total_overdue, 2)}</Typography>
          </Box>
          <Box sx={{ p: 1.5, borderRadius: 1, bgcolor: 'action.hover', border: 1, borderColor: dpd > 0 ? 'warning.light' : 'divider' }}>
            <HelpLabel label="Loan DPD" help="Days past due: days since the oldest unpaid instalment fell due." />
            <Typography variant="h6" color={dpd > 0 ? 'warning.dark' : 'text.primary'}>{dpd} {dpd === 1 ? 'day' : 'days'}</Typography>
          </Box>
          <Box sx={{ p: 1.5, borderRadius: 1, bgcolor: 'action.hover', border: 1, borderColor: 'divider' }}>
            <HelpLabel label="Asset classification" help={asset.help} />
            <Box sx={{ mt: 0.5 }}>
              <Chip size="small" color={asset.tone} label={asset.label} />
              {asset.isNpa && <Chip size="small" color="error" variant="outlined" label="NPA" sx={{ ml: 0.5 }} />}
            </Box>
          </Box>
          <Box sx={{ p: 1.5, borderRadius: 1, bgcolor: 'action.hover', border: 1, borderColor: 'divider' }}>
            <HelpLabel label="Loan balance (future POS)" help="Principal outstanding on instalments not yet due. Excludes the overdue amount." />
            <Typography variant="h6">{inr(loan.principal_outstanding, 2)}</Typography>
          </Box>
        </GridBox>

        {/* Repayment progress. */}
        {emisTotal > 0 && (
          <Box sx={{ mt: 2.5 }}>
            <Stack direction="row" justifyContent="space-between" flexWrap="wrap" gap={1} sx={{ mb: 0.75 }}>
              <Typography variant="body2" fontWeight={500}>Repayment progress</Typography>
              <Stack direction="row" gap={2} flexWrap="wrap">
                {([['Paid', emisPaid, 'success.main'], ['Overdue', emisOverdue, 'error.main'], ['Remaining', emisFuture, 'grey.400']] as const).map(([l, n, c]) => (
                  <Typography key={l} variant="caption" sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    <Box component="span" sx={{ width: 10, height: 10, borderRadius: 0.5, bgcolor: c }} />{n} {l.toLowerCase()}
                  </Typography>
                ))}
                <Typography variant="caption" color="text.secondary">{emisTotal} total</Typography>
              </Stack>
            </Stack>
            <Box sx={{ display: 'flex', height: 10, borderRadius: 5, overflow: 'hidden', bgcolor: 'grey.200' }}
              role="img" aria-label={`${emisPaid} paid, ${emisOverdue} overdue, ${emisFuture} remaining of ${emisTotal} EMIs`}>
              <Box sx={{ width: `${(emisPaid / emisTotal) * 100}%`, bgcolor: 'success.main' }} />
              <Box sx={{ width: `${(emisOverdue / emisTotal) * 100}%`, bgcolor: 'error.main' }} />
              <Box sx={{ width: `${(emisFuture / emisTotal) * 100}%`, bgcolor: 'grey.400' }} />
            </Box>
          </Box>
        )}

        <Divider sx={{ my: 2 }} />
        <GridBox cols={4}>
          <Field label="EMIs due till date" value={loan.emis_due} />
          <Field label="EMIs paid till date" value={loan.emis_paid} />
          <Field label="Future EMIs" value={loan.emis_pending} />
          {loan.emis_balance != null && <Field label="EMIs outstanding" value={loan.emis_balance}
            help="EMI balance outstanding as reported by the LMS (Loan Management System)." />}
          <Field label="NPA flag" value={titleCase(loan.npa_flag) || '-'} help="Whether the LMS classifies the loan as a non-performing asset." />
          <Field label="NPA sub class" value={loan.npa_sub_class || '-'} help={asset.help} />
          <Field label="NACH" value={loan.nach_flag === 'Y' ? 'Yes' : loan.nach_flag === 'N' ? 'No' : loan.nach_flag}
            help="Whether the loan has a NACH mandate." />
          <Field label="NACH end date" value={loan.nach_end_date ? fmtDate(loan.nach_end_date) : '-'} />
        </GridBox>
      </Paper>

      <Box sx={{ display: 'grid', gap: 2, mb: 2, gridTemplateColumns: { xs: '1fr', md: '3fr 2fr' }, alignItems: 'start' }}>
        <Paper sx={{ p: 2 }}>
          <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ mb: 1 }}>
            <Typography variant="subtitle1">Overdue components</Typography>
            {zeroCount > 0 && (
              <Button size="small" onClick={() => setShowZero((v) => !v)}>
                {showZero ? `Hide ₹0 items` : `Show ${zeroCount} ₹0 item${zeroCount === 1 ? '' : 's'}`}
              </Button>
            )}
          </Stack>
          <Table size="small">
            <TableHead><TableRow><TableCell>Component</TableCell><TableCell align="right">Amount</TableCell></TableRow></TableHead>
            <TableBody>
              {shownComponents.map((o) => (
                <TableRow key={o.component_code}>
                  <TableCell sx={toNumber(o.amount) === 0 ? { color: 'text.secondary' } : undefined}>{statusLabel(o.component_code)}</TableCell>
                  <TableCell align="right" sx={toNumber(o.amount) === 0 ? { color: 'text.secondary' } : undefined}>{inr(o.amount, 2)}</TableCell>
                </TableRow>
              ))}
              {shownComponents.length === 0 && (
                <TableRow><TableCell colSpan={2} sx={{ color: 'text.secondary' }}>No overdue.</TableCell></TableRow>
              )}
              <TableRow sx={{ '& td': { fontWeight: 700, borderTop: 2, borderColor: 'divider', borderBottom: 0 } }}>
                <TableCell>Total overdue</TableCell>
                <TableCell align="right">{inr(loan.total_overdue, 2)}</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </Paper>

        <Paper sx={{ p: 2 }}>
          <Typography variant="subtitle1" gutterBottom>Dues vs. closure</Typography>
          <Table size="small" sx={{ '& td': { px: 0 } }}>
            <TableBody>
              <TableRow><TableCell>To clear dues now (total overdue)</TableCell><TableCell align="right">{inr(loan.total_overdue, 2)}</TableCell></TableRow>
              <TableRow><TableCell>Future principal (POS)</TableCell><TableCell align="right">{inr(pos, 2)}</TableCell></TableRow>
              <TableRow sx={{ '& td': { fontWeight: 700, borderBottom: 0 } }}>
                <TableCell>Total outstanding</TableCell><TableCell align="right">{inr(pos + overdue, 2)}</TableCell>
              </TableRow>
            </TableBody>
          </Table>
          <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 1 }}>
            Indicative only, not a foreclosure quote. It excludes interest accrued since the last due date, foreclosure
            charges and taxes.
          </Typography>
        </Paper>
      </Box>
      </>}

      {tab === 'schedule' && (
      <Paper sx={{ p: 2, mb: 2 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1.5, flexWrap: 'wrap' }}>
          <Typography variant="subtitle1" sx={{ flexGrow: 1 }}>Existing repayment schedule (actual)</Typography>
          {allRows.length > 0 && (
            <Button size="small" startIcon={<DownloadIcon />} onClick={exportCsv}>Export CSV</Button>
          )}
          <Button size="small" variant="outlined" endIcon={<MoreIcon />} onClick={(e) => setManageAnchor(e.currentTarget)}>
            Manage schedule
          </Button>
          <Menu anchorEl={manageAnchor} open={Boolean(manageAnchor)} onClose={() => setManageAnchor(null)}
            anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }} transformOrigin={{ vertical: 'top', horizontal: 'right' }}>
            <MenuItem onClick={() => { setManageAnchor(null); download('/uploads/templates/schedules', 'lrms_repayment_schedule_template.xlsx'); }}>
              <ListItemText primary="Download template" secondary="Blank upload file (.xlsx)" />
            </MenuItem>
            {can('loan:upload') && (
              <MenuItem onClick={startUpload}>
                <UploadIcon fontSize="small" sx={{ mr: 1.5, color: 'text.secondary' }} />
                <ListItemText primary={loan.has_actual_schedule ? 'Replace schedule…' : 'Upload schedule…'}
                  secondary={loan.has_actual_schedule ? 'Overwrites the current schedule' : 'From the LMS extract (.csv / .xlsx)'} />
              </MenuItem>
            )}
          </Menu>
          <input ref={fileInput} hidden type="file" accept=".csv,.xlsx" onChange={upload} />
        </Box>

        {allRows.length > 0 && (
          <Stack direction="row" gap={1} flexWrap="wrap" alignItems="center" sx={{ mb: 1.5 }}>
            {([['ALL', 'All'], ['PAID', 'Paid'], ['OVERDUE', 'Overdue'], ['UPCOMING', 'Upcoming']] as const)
              .filter(([k]) => k === 'ALL' || k === 'UPCOMING' || billed.length > 0)
              .map(([k, l]) => (
                <Chip key={k} label={`${l} (${counts[k]})`} onClick={() => setSchedFilter(k)}
                  color={schedFilter === k ? (k === 'OVERDUE' ? 'error' : 'primary') : 'default'}
                  variant={schedFilter === k ? 'filled' : 'outlined'} />
              ))}
            <Box sx={{ flexGrow: 1 }} />
            <Typography variant="body2" color="text.secondary" sx={{ fontVariantNumeric: 'tabular-nums' }}>
              {schedFilter === 'ALL' ? 'Schedule' : 'Shown'} totals: principal <b>{inr(shownTotals.principal, 2)}</b>
              {' · '}interest <b>{inr(shownTotals.interest, 2)}</b>{' · '}EMIs <b>{inr(shownTotals.emi, 2)}</b>
            </Typography>
          </Stack>
        )}

        {missingBefore > 0 && (
          <Alert severity="info" sx={{ mb: 1 }}>
            The uploaded schedule starts at instalment #{nextDueNo}. Instalments #1–#{missingBefore} are already billed
            {loan.emis_paid != null && <> (LMS: {loan.emis_paid} paid{emisOverdue > 0 && <>, {emisOverdue} overdue</>})</>};
            see <Link component="button" variant="body2" sx={{ verticalAlign: 'baseline' }} onClick={() => setTab('position')}>Position &amp; overdue</Link>.
            Totals cover the remaining instalments only.
          </Alert>
        )}
        {schedFilter === 'ALL' && billed.length > 0 && (
          <Alert severity="info" icon={false} sx={{ mb: 1, py: 0 }}>
            ↑ {billed.length} billed instalment{billed.length === 1 ? '' : 's'} ({fmtDate(billed[0].due_date)} – {fmtDate(billed[billed.length - 1].due_date)}):
            {' '}{counts.PAID} paid{overdueRows > 0 && <>, {overdueRows} overdue</>}.{' '}
            {firstOverdueNo != null && <><Link component="button" variant="body2" sx={{ verticalAlign: 'baseline' }}
              onClick={() => setScrollTo({ no: firstOverdueNo, nonce: Date.now() })}>Jump to overdue (#{firstOverdueNo})</Link>{' · '}</>}
            {nextDueNo != null && <><Link component="button" variant="body2" sx={{ verticalAlign: 'baseline' }}
              onClick={() => setScrollTo({ no: nextDueNo, nonce: Date.now() })}>Next due (#{nextDueNo})</Link>{' · '}</>}
            <Link component="button" variant="body2" sx={{ verticalAlign: 'baseline' }}
              onClick={() => setScrollTo({ no: allRows[0].instalment_no, nonce: Date.now() })}>Top</Link>
          </Alert>
        )}
        {!loan.has_actual_schedule && (
          <Alert severity="warning" sx={{ mb: 1 }}>
            No actual schedule loaded. The existing-loan projection will be computed from outstanding, rate, EMI and pending
            EMIs, which may differ from the LMS schedule. Upload the LMS schedule for exact comparison.
          </Alert>
        )}
        {warnings.length > 0 && (
          <Alert severity="warning" sx={{ mb: 1 }} onClose={() => setWarnings([])}>
            Uploaded, with data checks to review:
            <Box component="ul" sx={{ m: 0, pl: 2.5 }}>{warnings.map((w) => <li key={w}>{w}</li>)}</Box>
          </Alert>
        )}
        {sched?.validation_notes.map((n) => <Alert key={n} severity="error" sx={{ mb: 1 }}>{n}</Alert>)}
        {shownRows.length > 0 && (
          <ScheduleTable rows={shownRows} statusOf={rowStatus}
            scrollTo={schedFilter !== 'ALL' ? undefined
              : scrollTo ?? ((firstOverdueNo ?? nextDueNo) != null ? { no: (firstOverdueNo ?? nextDueNo)!, nonce: 0 } : undefined)} />
        )}
        {allRows.length > 0 && shownRows.length === 0 && (
          <Typography variant="body2" color="text.secondary" sx={{ py: 2 }}>No instalments in this filter.</Typography>
        )}
      </Paper>
      )}

      {tab === 'history' && canHistory && (
        <Paper sx={{ p: 2 }}>
          <Typography variant="subtitle1" gutterBottom>Restructuring history</Typography>
          {sims.length === 0 ? (
            <Typography variant="body2" color="text.secondary">No rescheduling or restructuring proposals for this loan yet.</Typography>
          ) : (
          <Box sx={{ overflowX: 'auto' }}>
            <Table size="small">
              <TableHead><TableRow>
                <TableCell>Ref</TableCell><TableCell>Type &amp; scheme</TableCell>
                <TableCell align="right">EMI (existing → proposed)</TableCell><TableCell align="right">Tenure (existing → proposed)</TableCell>
                <TableCell>Status</TableCell><TableCell sx={{ whiteSpace: 'nowrap' }}>Created</TableCell>
                <TableCell>Implementation</TableCell><TableCell />
              </TableRow></TableHead>
              <TableBody>
                {sims.map((s) => {
                  const open = () => nav(`/simulations/${s.id}`);
                  const period = s.moratorium_months ? { n: s.moratorium_months, what: 'moratorium' }
                    : s.reduced_emi_months ? {
                      n: s.reduced_emi_months,
                      what: s.pre_moratorium_months ? `reduced EMI, after a ${s.pre_moratorium_months}-month moratorium` : 'reduced EMI',
                    } : null;
                  return (
                  <TableRow key={s.id} hover sx={{ cursor: 'pointer', '& td': { fontVariantNumeric: 'tabular-nums' } }} onClick={open}>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>
                      <Link component="button" variant="body2" underline="hover" sx={{ fontWeight: 600 }}
                        onClick={(e) => { e.stopPropagation(); open(); }}>{s.simulation_ref}</Link>
                      <Typography variant="caption" color="text.secondary" component="div">Revision {s.revision_no}</Typography>
                    </TableCell>
                    <TableCell>
                      {statusLabel(s.scheme_type)}
                      <Typography variant="caption" color="text.secondary" component="div">{s.scheme_name} v{s.scheme_version_no}</Typography>
                    </TableCell>
                    <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                      {inr(s.existing_emi)} → {inr(s.proposed_emi)}
                      {period && (
                        <Typography variant="caption" color="text.secondary" component="div">
                          for {period.n} month{period.n === 1 ? '' : 's'} ({period.what}){s.emi_after_period != null && <>, then {inr(s.emi_after_period)}</>}
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>{s.existing_tenure ?? '-'} → {s.proposed_tenure ?? '-'}</TableCell>
                    <TableCell><StatusChip status={s.status} /></TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>{fmtDate(s.created_at)}</TableCell>
                    <TableCell>
                      {s.status === 'IMPLEMENTED' ? (
                        <>
                          {s.implemented_on ? fmtDate(s.implemented_on) : 'Implemented'}
                          <Typography variant="caption" color="text.secondary" component="div">
                            LMS ref {s.implementation_reference || '-'} · signed copy {s.signed_copy ? 'received' : 'pending'}
                          </Typography>
                        </>
                      ) : ['APPROVED', 'COMMUNICATED'].includes(s.status) ? (
                        <Typography variant="body2" color={s.signed_copy ? 'text.primary' : 'warning.main'}>
                          {s.signed_copy ? 'Signed copy received' : 'Awaiting signed copy'}
                        </Typography>
                      ) : (
                        <Typography variant="body2" color="text.secondary">
                          {['SUBMITTED', 'UNDER_REVIEW'].includes(s.status) ? 'After approval' : s.status === 'DRAFT' ? 'Not submitted' : '—'}
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell align="right">
                      <Button size="small" onClick={(e) => { e.stopPropagation(); open(); }}>
                        {['SUBMITTED', 'UNDER_REVIEW'].includes(s.status) && (can('workflow:check') || can('workflow:approve')) ? 'Review →' : 'View →'}
                      </Button>
                    </TableCell>
                  </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </Box>
          )}
        </Paper>
      )}
    </Box>
  );
}
