import {
  Alert, Badge, Box, Breadcrumbs, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, LinearProgress, Link, ListItemIcon,
  ListItemText, Menu, MenuItem, Paper, Stack, Step, StepLabel, Stepper, Tab, Table, TableBody, TableCell, TableHead, TableRow,
  Tabs, TextField, Tooltip, Typography,
} from '@mui/material';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import DownloadIcon from '@mui/icons-material/FileDownloadOutlined';
import InfoOutlinedIcon from '@mui/icons-material/InfoOutlined';
import PdfIcon from '@mui/icons-material/PictureAsPdf';
import XlsIcon from '@mui/icons-material/GridOn';
import VerifyIcon from '@mui/icons-material/FactCheck';
import { Fragment, useCallback, useEffect, useState } from 'react';
import { Link as RouterLink, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api, download, errorMessage } from '../api/client';
import type { MetricDelta, SimulationDetail } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import BenefitPanel from '../components/BenefitPanel';
import { ErrorAlert, PageHeader, StatusChip } from '../components/common';
import ExplanationView from '../components/ExplanationView';
import ScheduleView, { reliefPeriod } from '../components/ScheduleView';
import SignedAcceptancePanel, { downloadProposalPdf } from '../components/SignedAcceptancePanel';
import { useChartColors } from '../chartColors';
import { canDownloadProposal } from '../utils/branches';
import { fmtDate, fmtDateTime, inr, statusLabel, timeAgo, titleCase } from '../utils/format';

// Four steps: Draft → Submitted, Review & approval (covers Submitted / Under Review), Communicated, Implemented.
// The index of the step in progress for each status; Implemented = every step done.
const STAGE: Record<string, number> = {
  DRAFT: 0, SUBMITTED: 1, UNDER_REVIEW: 1, APPROVED: 2, REJECTED: 1, COMMUNICATED: 3, IMPLEMENTED: 4,
};
const HEADLINE: Record<string, string> = {
  // Starts with the status chip's own label ("Submitted") so the list and this page read the same.
  DRAFT: 'Draft – not yet submitted', SUBMITTED: 'Submitted – awaiting checker verification', UNDER_REVIEW: 'Under review', APPROVED: 'Approved',
  REJECTED: 'Rejected', COMMUNICATED: 'Communicated to borrower', IMPLEMENTED: 'Implemented in LMS',
};
const SUCCESS: Record<string, string> = {
  SUBMIT: 'Submitted. A checker can now verify it.',
  WITHDRAW: 'Submission withdrawn. The proposal is back in draft and can be edited.',
  START_REVIEW: 'Review started. You are now the assigned checker.',
  VERIFY: 'Verified and sent for approval. An approver can now approve or reject it.',
  RETURN: 'Returned to the maker for correction.',
  APPROVE: 'Proposal approved and locked.',
  REJECT: 'Proposal rejected and locked.',
  COMMUNICATE: 'Marked as communicated to the borrower.',
  IMPLEMENT: 'LMS implementation recorded.',
};
/** The action that moves the case forward gets the filled button. */
const PRIMARY = ['SUBMIT', 'START_REVIEW', 'VERIFY', 'APPROVE', 'COMMUNICATE', 'IMPLEMENT'];
const REVIEW_ACTIONS = ['START_REVIEW', 'VERIFY', 'RETURN', 'APPROVE', 'REJECT'];
/** Actions styled as quiet, neutral buttons. */
const NEUTRAL = ['RETURN', 'WITHDRAW'];
const when = (iso: string | Date) => fmtDateTime(iso);
/** The step a proposal is waiting for, per status (shown as the last, pending row of the approval history). */
const PENDING_STEP: Record<string, string> = {
  DRAFT: 'Submission by the maker', SUBMITTED: 'Checker review', APPROVED: 'Communication to the borrower',
  COMMUNICATED: 'LMS implementation',
};
const HOUR = 3_600_000;
/** 5 h, 30 h, 3 d 4 h */
const span = (ms: number) => {
  const h = Math.max(0, Math.round(ms / HOUR));
  return h < 48 ? `${h} h` : `${Math.floor(h / 24)} d${h % 24 ? ` ${h % 24} h` : ''}`;
};
// ---- Loan terms comparison

const METRIC_GROUPS: [string, string[]][] = [
  ['Balances', ['principal_outstanding', 'overdue_payable_separately']],
  ['Repayment terms', ['emi', 'emi_after_period', 'interest_rate', 'remaining_tenure', 'maturity_date']],
  ['Total cost impact', ['total_future_interest', 'processing_fee', 'total_future_repayment']],
];
function groupMetrics(metrics: MetricDelta[]): [string, MetricDelta[]][] {
  const placed = new Set(METRIC_GROUPS.flatMap(([, keys]) => keys));
  const out = METRIC_GROUPS.map(([g, keys]) => [g, metrics.filter((m) => keys.includes(m.metric))] as [string, MetricDelta[]]);
  const other = metrics.filter((m) => !placed.has(m.metric));
  if (other.length) out.push(['Other', other]);
  return out.filter(([, rows]) => rows.length > 0);
}
const METRIC_TIP: Record<string, string> = {
  total_future_repayment: 'All remaining EMIs + overdue amounts paid separately (+ any processing fee). '
    + 'Overdue capitalised into the principal is repaid through the EMIs instead of separately, so it is not counted twice: '
    + 'the change here equals the change in total future interest (plus any fee).',
  total_future_interest: 'Interest in all remaining EMIs, including interest capitalised during any moratorium.',
};
const MONEY_METRICS = (k: string) => !['remaining_tenure', 'maturity_date', 'interest_rate'].includes(k);
function formatValue(metric: string, v: string): string {
  if (metric === 'maturity_date') return fmtDate(v);
  if (metric === 'interest_rate') return `${Number(v).toString()}%`;
  if (metric === 'remaining_tenure') return v;
  return inr(v, 2);
}
/** Signed change with its unit; unchanged values read "No change" (shown muted). */
function formatChange(m: MetricDelta): { text: string; none: boolean } {
  if (m.metric === 'maturity_date') {
    const n = parseInt(m.change, 10);
    return Number.isNaN(n) || n === 0 ? { text: Number.isNaN(n) ? m.change : 'No change', none: true }
      : { text: `${n > 0 ? '+' : '−'}${Math.abs(n)} month${Math.abs(n) === 1 ? '' : 's'}`, none: false };
  }
  const n = Number(m.change);
  if (!n) return { text: 'No change', none: true };
  const sign = n > 0 ? '+' : '−';
  const a = Math.abs(n);
  if (m.metric === 'remaining_tenure') return { text: `${sign}${a} instalment${a === 1 ? '' : 's'}`, none: false };
  if (m.metric === 'interest_rate') return { text: `${sign}${a}% p.a.`, none: false };
  return { text: `${sign}${MONEY_METRICS(m.metric) ? inr(a, 2) : a}`, none: false };
}

/** Net impact cards above the comparison table: EMI relief, tenure extension, interest cost, overdue capitalised. */
function ImpactStrip({ d }: { d: SimulationDetail }) {
  const cc = useChartColors();
  const c = d.comparison;
  const p = d.proposed;
  const metric = (k: string) => c.metrics.find((m) => m.metric === k);
  const maturity = metric('maturity_date');
  const extraInterest = Number(c.additional_interest) || 0;
  const tenure = Number(c.additional_tenure) || 0;
  const capitalised = Number(c.overdue_capitalised) || 0;
  const reliefMonths = p.moratorium_months || p.reduced_emi_months || 0;
  const pre = p.pre_moratorium_months || 0;   // a moratorium ahead of the reduced EMI period
  const cards: { label: string; value: string; note?: string; tone?: string }[] = [
    reliefMonths > 0
      ? {
        label: p.moratorium_months ? 'Moratorium' : pre ? 'Moratorium + reduced EMI' : 'Reduced EMI period',
        value: pre ? `${pre} + ${reliefMonths} months` : `${reliefMonths} month${reliefMonths === 1 ? '' : 's'}`,
        note: `${pre ? `No EMI, then ` : ''}EMI ${inr(p.emi)}${p.emi_after_period != null ? `, then ${inr(p.emi_after_period)}` : ''}`,
        tone: cc.benefit,
      }
      : {
        label: 'EMI change', value: `${inr(d.existing.emi)} → ${inr(p.emi)}`,
        tone: Number(p.emi) < Number(d.existing.emi) ? cc.benefit : Number(p.emi) > Number(d.existing.emi) ? cc.cost : undefined,
      },
    {
      label: 'Tenure extension', value: tenure ? `${tenure > 0 ? '+' : '−'}${Math.abs(tenure)} instalments` : 'No change',
      note: maturity ? `Maturity ${fmtDate(maturity.existing)} → ${fmtDate(maturity.proposed)}` : undefined,
      tone: tenure > 0 ? cc.cost : undefined,
    },
    {
      label: 'Net interest impact', value: extraInterest ? `${extraInterest > 0 ? '+' : '−'}${inr(Math.abs(extraInterest), 2)}` : 'No change',
      note: 'Change in total future interest', tone: extraInterest > 0 ? cc.cost : extraInterest < 0 ? cc.benefit : undefined,
    },
    ...(capitalised > 0 ? [{ label: 'Overdue capitalised', value: inr(capitalised, 2), note: 'Added to principal, not payable separately' }] : []),
  ];
  return (
    <Box sx={{ display: 'grid', gap: 1.5, mb: 2, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', md: `repeat(${cards.length}, minmax(0, 1fr))` } }}>
      {cards.map((k) => (
        <Box key={k.label} sx={{ p: 1.5, borderRadius: 1, border: 1, borderColor: 'divider', bgcolor: 'action.hover' }}>
          <Typography variant="caption" color="text.secondary">{k.label}</Typography>
          <Typography variant="h6" sx={{ color: k.tone, fontVariantNumeric: 'tabular-nums', lineHeight: 1.3 }}>{k.value}</Typography>
          {k.note && <Typography variant="caption" color="text.secondary" component="div">{k.note}</Typography>}
        </Box>
      ))}
    </Box>
  );
}

const ACTION_LABEL: Record<string, string> = {
  SUBMIT: 'Submit for review', WITHDRAW: 'Withdraw submission', START_REVIEW: 'Start review', VERIFY: 'Verify & send for approval',
  RETURN: 'Return for correction', APPROVE: 'Approve', REJECT: 'Reject', COMMUNICATE: 'Mark communicated to borrower',
  IMPLEMENT: 'Record LMS implementation',
};
const NEEDS_REMARKS = ['RETURN', 'REJECT'];
const SIGNED_STATES = ['APPROVED', 'COMMUNICATED', 'IMPLEMENTED'];
type Section = 'comparison' | 'benefit' | 'signed' | 'explanation' | 'schedules' | 'history';
const SECTIONS: { key: Section; label: string }[] = [
  { key: 'comparison', label: 'Existing vs proposed' },
  { key: 'schedules', label: 'Repayment schedules' },
  { key: 'benefit', label: 'Borrower benefit' },
  { key: 'signed', label: 'Signed proposal' },
  { key: 'explanation', label: 'Borrower explanation' },
  { key: 'history', label: 'Approval history' },
];

export default function SimulationDetailPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const { user, can } = useAuth();
  const proposalPdf = canDownloadProposal(user, can);   // head office only
  const [d, setD] = useState<SimulationDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [dialog, setDialog] = useState<string | null>(null);
  const [remarks, setRemarks] = useState('');
  const [ref, setRef] = useState('');
  const [exportAnchor, setExportAnchor] = useState<HTMLElement | null>(null);
  const cc = useChartColors();
  const [params, setParams] = useSearchParams();
  const setSection = (s: Section) => setParams(s === 'comparison' ? {} : { tab: s }, { replace: true });

  const load = useCallback(() => {
    api.get<SimulationDetail>(`/simulations/${id}`).then((r) => { setD(r.data); setText(r.data.explanation_text); })
      .catch((e) => setError(errorMessage(e)));
  }, [id]);
  useEffect(load, [load]);

  const act = async () => {
    if (!dialog) return;
    try {
      const { data } = await api.post<SimulationDetail>(`/simulations/${id}/workflow`, {
        action: dialog, remarks: remarks || null, implementation_reference: ref || null,
      });
      setD(data);
      setDialog(null);
      setRemarks('');
      setRef('');
      setInfo(SUCCESS[dialog] ?? `${ACTION_LABEL[dialog]} – done.`);
    } catch (e) {
      setError(errorMessage(e));
      setDialog(null);
    }
  };

  const saveText = async () => {
    try {
      await api.put(`/simulations/${id}/explanation`, { explanation_text: text });
      setInfo('Explanation saved.');
      load();
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const [lastCheck, setLastCheck] = useState<{ at: string; ok: boolean } | null>(null);
  const verify = async () => {
    try {
      const { data } = await api.get(`/simulations/${id}/verify`);
      setLastCheck({ at: data.checked_at ?? new Date().toISOString(), ok: data.reproducible });
      setInfo(data.reproducible ? 'Independent recalculation matches the stored results.' : `Differences found: ${JSON.stringify(data.differences)}`);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const revise = async () => {
    try {
      const { data } = await api.post(`/simulations/${id}/revise`, d!.params);
      nav(`/simulations/${data.id}`);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  if (!d) return error ? <ErrorAlert error={error} /> : <LinearProgress />;
  const editable = d.status === 'DRAFT' && d.workflow.maker_id === user?.id;
  const wf = d.workflow;
  const stage = STAGE[d.status] ?? 0;
  const rejected = d.status === 'REJECTED';
  const last = (action: string) => [...wf.history].reverse().find((h) => h.action === action);
  const stamp = (action: string) => {
    const h = last(action);
    return h ? `By ${h.acted_by}${h.segregation_override ? ' (admin override)' : ''} · ${when(h.acted_at)}` : undefined;
  };
  const overrides = wf.history.filter((h) => h.segregation_override);
  const steps: { label: string; note?: string }[] = [
    stage > 0 ? { label: 'Submitted', note: stamp('SUBMIT') } : { label: 'Draft', note: 'Being prepared by the maker' },
    rejected ? { label: 'Rejected', note: stamp('REJECT') }
      : stage > 1 ? { label: 'Approved', note: stamp('APPROVE') }
      : { label: 'Review & approval', note: stage < 1 ? undefined
        : d.status === 'SUBMITTED' ? 'Awaiting checker verification'
        : wf.checker_verified ? 'Verified – awaiting approval' : 'Under review by checker' },
    stage > 2 ? { label: 'Communicated', note: stamp('COMMUNICATE') }
      : { label: 'Communicated', note: stage === 2 ? 'Awaiting communication to borrower' : undefined },
    stage > 3 ? { label: 'Implemented', note: stamp('IMPLEMENT') }
      : { label: 'Implemented', note: stage === 3 ? (d.signed_acceptances.length ? 'Awaiting LMS implementation' : 'Awaiting LMS implementation · signed copy pending') : undefined },
  ];
  const isMaker = wf.maker_id === user?.id;
  const selfReview = isMaker && d.allowed_actions.some((a) => REVIEW_ACTIONS.includes(a));
  const waiting = d.allowed_actions.every((a) => a === 'WITHDRAW') &&['SUBMITTED', 'UNDER_REVIEW'].includes(d.status);
  // Review SLA: hours from submission to the approve/reject decision (scheme setting, frozen with the proposal).
  const slaHours = d.scheme_config?.review_sla_hours;
  const sla = (() => {
    if (!slaHours || !wf.submitted_at) return null;
    const start = new Date(wf.submitted_at).getTime();
    const due = start + slaHours * HOUR;
    if (['SUBMITTED', 'UNDER_REVIEW'].includes(d.status)) {
      const left = due - Date.now();
      return left >= 0
        ? { text: `Target SLA ${slaHours} h · decision due ${when(new Date(due))} (${span(left)} left)`, late: false }
        : { text: `Target SLA ${slaHours} h · overdue by ${span(-left)}`, late: true };
    }
    if (wf.decided_at) {
      const took = new Date(wf.decided_at).getTime() - start;
      return { text: `Decided in ${span(took)} · ${took <= slaHours * HOUR ? 'within' : 'missed'} the ${slaHours} h SLA`, late: took > slaHours * HOUR };
    }
    return null;
  })();
  const canRevise =can('simulation:create') && ['APPROVED', 'REJECTED', 'COMMUNICATED'].includes(d.status);
  const label = d.scheme_type === 'RESCHEDULING' ? 'Rescheduled' : 'Restructured';
  const showSigned = SIGNED_STATES.includes(d.status) || d.signed_acceptances.length > 0;
  const signedPending = showSigned && !d.signed_acceptances.length;
  const sections = SECTIONS.filter((s) => s.key !== 'signed' || showSigned);
  const requested = params.get('tab') as Section | null;
  const section: Section = sections.some((s) => s.key === requested) ? requested! : 'comparison';

  return (
    <Box>
      <Breadcrumbs sx={{ mb: 1, fontSize: 14 }}>
        <Link component={RouterLink} to="/loans" underline="hover" color="inherit">Loans</Link>
        <Link component={RouterLink} to={`/loans/${d.loan_account_id}`} underline="hover" color="inherit">
          {d.loan_account_number} · {titleCase(d.customer_name)}
        </Link>
        <Link component={RouterLink} to={`/loans/${d.loan_account_id}?tab=history`} underline="hover" color="inherit">
          Restructuring history
        </Link>
        <Typography color="text.primary" sx={{ fontSize: 14 }}>{d.simulation_ref}</Typography>
      </Breadcrumbs>
      <PageHeader
        back={`/loans/${d.loan_account_id}?tab=history`}
        title={`${d.simulation_ref} – ${statusLabel(d.scheme_type)}`}
        subtitle={`${d.scheme_name} v${d.scheme_version_no} · Revision ${d.revision_no} · Engine ${d.engine_version}`}
        actions={<>
          <Tooltip title={<>
            Recalculate from the inputs frozen with this proposal and compare with the stored results. Read-only: nothing is changed.
            {lastCheck && <><br />Last checked {fmtDateTime(lastCheck.at)}: {lastCheck.ok ? 'results match' : 'differences found'}.</>}
          </>}>
            <Button variant="outlined" startIcon={<VerifyIcon />} onClick={verify}
              color={lastCheck ? (lastCheck.ok ? 'success' : 'error') : 'primary'}>
              {lastCheck ? (lastCheck.ok ? 'Verified' : 'Differences found') : 'Re-verify'}
            </Button>
          </Tooltip>
          <Button variant="outlined" startIcon={<DownloadIcon />} endIcon={<ExpandMoreIcon />} onClick={(e) => setExportAnchor(e.currentTarget)}>
            Export
          </Button>
          <Menu anchorEl={exportAnchor} open={Boolean(exportAnchor)} onClose={() => setExportAnchor(null)}
            anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }} transformOrigin={{ vertical: 'top', horizontal: 'right' }}>
            {proposalPdf && (
              <MenuItem onClick={() => { setExportAnchor(null); download(`/simulations/${id}/proposal.pdf`, `${d.simulation_ref}.pdf`, undefined, true); }}>
                <ListItemIcon><PdfIcon fontSize="small" /></ListItemIcon>
                <ListItemText primary="Proposal PDF" secondary="For the borrower to sign" />
              </MenuItem>
            )}
            <MenuItem onClick={() => { setExportAnchor(null); download(`/simulations/${id}/schedules.xlsx`, `${d.simulation_ref}_schedules.xlsx`); }}>
              <ListItemIcon><XlsIcon fontSize="small" /></ListItemIcon>
              <ListItemText primary="Schedules (Excel)" />
            </MenuItem>
            <MenuItem onClick={() => { setExportAnchor(null); download(`/simulations/${id}/schedules.pdf`, `${d.simulation_ref}_schedules.pdf`); }}>
              <ListItemIcon><PdfIcon fontSize="small" /></ListItemIcon>
              <ListItemText primary="Schedules (PDF)" />
            </MenuItem>
          </Menu>
        </>}
      />
      <ErrorAlert error={error} />
      {info && <Alert severity="success" sx={{ mb: 2 }} onClose={() => setInfo(null)}>{info}</Alert>}
      {d.superseded_by && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          Superseded by revision {d.superseded_by}, which has been approved. This proposal can no longer be communicated
          or implemented; send the borrower the newer revision and upload their signed copy there.
        </Alert>
      )}

      <Paper sx={{ p: 2, mb: 2 }}>
        <Stack direction={{ xs: 'column', md: 'row' }} justifyContent="space-between" alignItems={{ md: 'flex-start' }} gap={2}>
          <Box>
            <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
              <Box component="span" sx={{ color: 'text.secondary', fontWeight: 400 }}>Status: </Box>
              <Box component="span" sx={{ color: rejected ? 'error.main' : undefined }}>{d.status === 'UNDER_REVIEW' && wf.checker_verified ? 'Verified – awaiting approval'
                : HEADLINE[d.status] ?? statusLabel(d.status)}</Box>
              {signedPending && d.status !== 'APPROVED' && (
                <Chip size="small" color="warning" variant="outlined" label="Signed copy pending" sx={{ ml: 1, verticalAlign: 'middle' }} />
              )}
            </Typography>
            <Typography variant="caption" color="text.secondary" component="div">
              {wf.submitted_at
                ? `Submitted${last('SUBMIT') ? ` by ${last('SUBMIT')!.acted_by}` : ''} on ${when(wf.submitted_at)} (${timeAgo(wf.submitted_at)})`
                : `Created by ${d.created_by} on ${when(d.created_at)} (${timeAgo(d.created_at)})`}
              {d.is_locked && ' · Locked – changes need a new revision'}
              {wf.checker_verified && <Box component="span" sx={{ color: 'success.main' }}> · Checker verified</Box>}
              {overrides.length > 0 && (
                <Tooltip title={`Allowed only through the administrator maker-checker override (recorded in the audit trail): ${overrides.map((h) => `${ACTION_LABEL[h.action] ?? statusLabel(h.action)} by ${h.acted_by}`).join('; ')}.`}>
                  <Box component="span" sx={{ color: 'warning.main', fontWeight: 600, cursor: 'help' }}> · Admin override used ({overrides.length})</Box>
                </Tooltip>
              )}
            </Typography>
            {sla && (
              <Typography variant="caption" component="div" sx={{ color: sla.late ? 'error.main' : 'text.secondary', fontWeight: sla.late ? 600 : 400 }}>
                {sla.text}
              </Typography>
            )}
          </Box>
          {(d.allowed_actions.length > 0 || canRevise) && (
            <Stack direction="row" gap={1} flexWrap="wrap" justifyContent={{ md: 'flex-end' }}>
              {/* Secondary actions first, the main forward action last (rightmost). */}
              {[...d.allowed_actions].sort((a, b) => Number(PRIMARY.includes(a)) - Number(PRIMARY.includes(b))).map((a) => (
                <Button key={a} variant={PRIMARY.includes(a) ? 'contained' : 'outlined'}
                  color={a === 'REJECT' ? 'error' : NEUTRAL.includes(a) ? 'inherit'
                    : selfReview && REVIEW_ACTIONS.includes(a) ? 'warning' : 'primary'}
                  sx={NEUTRAL.includes(a) ? { color: 'text.secondary', borderColor: 'divider' } : undefined}
                  onClick={() => setDialog(a)}>
                  {ACTION_LABEL[a]}{selfReview && REVIEW_ACTIONS.includes(a) && ' (override)'}
                </Button>
              ))}
              {canRevise && <Button variant="outlined" onClick={revise}>Create revision</Button>}
            </Stack>
          )}
        </Stack>
        {selfReview && (
          <Typography variant="caption" color="warning.main" component="div" sx={{ mt: 1 }}>
            You created this proposal. Acting as its checker or approver uses your administrator override, and is recorded in the audit trail.
          </Typography>
        )}
        {waiting && (
          <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 1 }}>
            No action needed from you – waiting for {d.status === 'SUBMITTED' || !wf.checker_verified ? 'a checker' : 'an approver'}.
          </Typography>
        )}
        {/* Completed steps green, the current step in the primary colour, so done and in-progress differ at a glance. */}
        <Stepper activeStep={stage} alternativeLabel sx={{
          mt: 3, mx: 'auto', maxWidth: 880,
          '& .MuiStepIcon-root.Mui-completed': { color: 'success.main' },
          '& .MuiStepIcon-root.Mui-active': { color: 'primary.main' },
        }}>
          {steps.map((s, i) => (
            <Step key={i} completed={stage > i && !(rejected && i === 1)}>
              <StepLabel error={rejected && i === 1}
                optional={s.note && (
                  <Typography variant="caption" component="div" color={stage === i ? 'primary.main' : 'text.secondary'} sx={{ textAlign: 'center' }}>
                    {s.note}
                  </Typography>
                )}>
                {s.label}
              </StepLabel>
            </Step>
          ))}
        </Stepper>
        {d.has_blocking_violations && <Alert severity="error" sx={{ mt: 2 }}>This proposal breaches scheme policy and cannot be submitted or approved.</Alert>}
        {['COMMUNICATED', 'IMPLEMENTED'].includes(d.status) && !d.signed_acceptances.length && (
          <Alert severity="warning" sx={{ mt: 2, alignItems: 'center' }}
            action={<Stack direction="row" gap={1}>
              {proposalPdf && (
                <Button color="inherit" size="small" startIcon={<PdfIcon />}
                  onClick={() => downloadProposalPdf(d).catch((e) => setError(errorMessage(e)))}>Download proposal PDF</Button>
              )}
              {section !== 'signed' && <Button color="inherit" size="small" variant="outlined" onClick={() => setSection('signed')}>Upload signed copy</Button>}
            </Stack>}>
            {d.status === 'IMPLEMENTED'
              ? 'Implemented in the LMS, but the borrower-signed copy is still pending. Upload the scan once it is received.'
              : 'Get the proposal signed by the borrower and upload the scan. LMS implementation can be recorded before it arrives; the proposal then stays flagged until it is uploaded.'}
          </Alert>
        )}
      </Paper>

      <Tabs value={section} onChange={(_, v: Section) => setSection(v)} variant="scrollable" scrollButtons="auto"
        sx={{ mb: 2, borderBottom: 1, borderColor: 'divider' }}>
        {sections.map((s) => (
          <Tab key={s.key} value={s.key} label={s.key === 'signed' && signedPending
            ? <Badge color="warning" variant="dot" sx={{ '& .MuiBadge-badge': { right: -6 } }}>{s.label}</Badge>
            : s.label} />
        ))}
      </Tabs>

      {section === 'signed' && (
        <SignedAcceptancePanel d={d} onChanged={(nd) => { setD(nd); setInfo('Signed copy uploaded.'); }} />
      )}

      {section === 'comparison' && <Paper sx={{ p: 2, mb: 2 }}>
        <ImpactStrip d={d} />
        <Typography variant="subtitle1" gutterBottom>Loan terms comparison</Typography>
        {/* Sticky header: the window scrolls; there is no top bar, so the header sticks to the window's top edge. */}
        <Table size="small" stickyHeader sx={{ '& thead th': { top: 0 },'& td': { fontVariantNumeric: 'tabular-nums' } }}>
          <TableHead><TableRow><TableCell>Particulars</TableCell><TableCell align="right">Existing</TableCell><TableCell align="right">{label}</TableCell><TableCell align="right">Change</TableCell></TableRow></TableHead>
          <TableBody>
            {groupMetrics(d.comparison.metrics).map(([group, rows]) => (
              <Fragment key={group}>
                <TableRow>
                  <TableCell colSpan={4} sx={{ pt: 2, pb: 0.5, borderBottom: 0, color: 'text.secondary', fontSize: 12, fontWeight: 600, letterSpacing: 0.5, textTransform: 'uppercase' }}>
                    {group}
                  </TableCell>
                </TableRow>
                {rows.map((m) => {
                  const color = m.direction === 'BENEFIT' ? cc.benefit : m.direction === 'COST' ? cc.cost : undefined;
                  const total = m.metric === 'total_future_repayment';
                  const ch = formatChange(m);
                  const totalSx = total ? { fontWeight: 700, borderTop: 2, borderTopColor: 'divider', bgcolor: 'action.hover' } : {};
                  return (
                    <TableRow key={m.metric}>
                      <TableCell sx={totalSx}>
                        {METRIC_TIP[m.metric] ? (
                          <Tooltip title={METRIC_TIP[m.metric]} placement="top-start" arrow>
                            <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5, cursor: 'help' }}>
                              {m.label}<InfoOutlinedIcon sx={{ fontSize: 15, opacity: 0.6 }} />
                            </Box>
                          </Tooltip>
                        ) : m.label}
                        {m.metric === 'principal_outstanding' && Number(d.comparison.overdue_capitalised) > 0 && (
                          <Typography variant="caption" color="text.secondary" component="div">
                            {label} figure includes {inr(d.comparison.overdue_capitalised, 2)} overdue capitalised (moved from overdue into principal)
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell align="right" sx={totalSx}>{formatValue(m.metric, m.existing)}</TableCell>
                      <TableCell align="right" sx={{ ...totalSx, color, fontWeight: total ? 700 : color ? 600 : 400 }}>{formatValue(m.metric, m.proposed)}</TableCell>
                      <TableCell align="right" sx={{ ...totalSx, color: ch.none ? 'text.secondary' : color }}>{ch.text}</TableCell>
                    </TableRow>
                  );
                })}
              </Fragment>
            ))}
          </TableBody>
        </Table>
        <Stack gap={1} sx={{ mt: 2 }}>
          {d.proposed.violations.map((v) => <Alert key={v.code} severity={v.severity === 'ERROR' ? 'error' : 'warning'}>{v.message}</Alert>)}
          {[...d.existing.notes, ...d.proposed.notes].map((n, i) => <Alert key={i} severity="info">{n}</Alert>)}
        </Stack>
      </Paper>}

      {section === 'benefit' && <Paper sx={{ p: 2, mb: 2 }}>
        <Typography variant="subtitle1" gutterBottom>Borrower benefit dashboard</Typography>
        <BenefitPanel benefit={d.benefit} comparison={d.comparison} />
      </Paper>}

      {section === 'explanation' && (
        <ExplanationView text={text} onChange={setText} onSave={saveText} editable={editable}
          edited={d.explanation_edited} generated={d.generated_explanation}
          customerName={d.customer_name} loanNumber={d.loan_account_number}
          vehicle={(d.loan_snapshot?.vehicle_registration_number as string | undefined) ?? null}
          schedule={d.proposed_schedule} currentEmi={Number(d.existing.emi)}
          extraInterest={d.comparison ? Number(d.comparison.additional_interest) : null} />
      )}


      {section === 'schedules' && <ScheduleView schedules={[
        { name: 'Existing', rows: d.existing_schedule, color: cc.existing },
        { name: label, rows: d.proposed_schedule, color: cc.scheme[d.scheme_type] ?? cc.resch, period: reliefPeriod(d.proposed) },
      ]} />}

      {section === 'history' && <Paper sx={{ p: 2, mb: 2 }}>
        <Typography variant="subtitle1" gutterBottom>Approval history</Typography>
        <Table size="small">
          <TableHead><TableRow><TableCell>When</TableCell><TableCell>Action</TableCell><TableCell>From → To</TableCell><TableCell>By</TableCell><TableCell>Remarks</TableCell></TableRow></TableHead>
          <TableBody>
            {/* Creation is not a workflow action; shown first so the whole lifecycle is in one place. */}
            <TableRow>
              <TableCell sx={{ whiteSpace: 'nowrap' }}>
                {fmtDateTime(d.created_at, true)}
                <Typography variant="caption" color="text.secondary" component="div">{timeAgo(d.created_at)}</Typography>
              </TableCell>
              <TableCell>Created</TableCell>
              <TableCell><Typography variant="body2" color="text.secondary" component="span">—</Typography> → <StatusChip status="DRAFT" /></TableCell>
              <TableCell>{d.created_by}<Typography variant="caption" color="text.secondary" component="div">Maker</Typography></TableCell>
              <TableCell sx={{ color: 'text.secondary' }}>Revision {d.revision_no}</TableCell>
            </TableRow>
            {d.workflow.history.map((h, i) => (
              <TableRow key={i}>
                <TableCell sx={{ whiteSpace: 'nowrap' }}>
                  {fmtDateTime(h.acted_at, true)}
                  <Typography variant="caption" color="text.secondary" component="div">{timeAgo(h.acted_at)}</Typography>
                </TableCell>
                <TableCell>
                  {ACTION_LABEL[h.action] ?? statusLabel(h.action)}
                  {h.segregation_override && (
                    <Tooltip title="Allowed only through the administrator maker-checker override; recorded in the audit trail.">
                      <Chip size="small" color="warning" variant="outlined" label="Admin override" sx={{ ml: 1, height: 20 }} />
                    </Tooltip>
                  )}
                </TableCell>
                <TableCell sx={{ whiteSpace: 'nowrap' }}>
                  {h.from_status === h.to_status
                    ? <StatusChip status={h.to_status} />
                    : <><StatusChip status={h.from_status} /> → <StatusChip status={h.to_status} /></>}
                </TableCell>
                <TableCell>
                  {h.acted_by}
                  {(h.actor_role || h.actor_code) && (
                    <Typography variant="caption" color="text.secondary" component="div">
                      {[h.actor_role, h.actor_code && `Emp. ${h.actor_code}`].filter(Boolean).join(' · ')}
                    </Typography>
                  )}
                </TableCell>
                <TableCell sx={h.remarks ? undefined : { color: 'text.secondary' }}>{h.remarks || '—'}</TableCell>
              </TableRow>
            ))}
            {(() => {
              // The step the proposal is waiting for, and for how long (since the last action).
              const step = d.status === 'UNDER_REVIEW' ? (wf.checker_verified ? 'Approval' : 'Checker verification')
                : d.status === 'COMMUNICATED' && !d.signed_acceptances.length ? 'LMS implementation and borrower-signed copy'
                : d.status === 'IMPLEMENTED' && !d.signed_acceptances.length ? 'Borrower-signed copy'
                : PENDING_STEP[d.status];
              if (!step) return null;
              const since = wf.history.length ? wf.history[wf.history.length - 1].acted_at : d.created_at;
              const ago = timeAgo(since);
              return (
                <TableRow sx={{ '& td': { color: 'text.secondary', fontStyle: 'italic', borderBottom: 0 } }}>
                  <TableCell>{ago === 'just now' ? 'Waiting' : `Waiting ${ago.replace(' ago', '')}`}</TableCell>
                  <TableCell colSpan={4}>Pending: {step}</TableCell>
                </TableRow>
              );
            })()}
            {d.workflow.implementation_reference && (
              <TableRow><TableCell colSpan={5}>LMS implementation reference: <b>{d.workflow.implementation_reference}</b></TableCell></TableRow>
            )}
          </TableBody>
        </Table>
      </Paper>}

      <Dialog open={Boolean(dialog)} onClose={() => setDialog(null)} fullWidth maxWidth="sm">
        <DialogTitle>{dialog && ACTION_LABEL[dialog]}{dialog && selfReview && REVIEW_ACTIONS.includes(dialog) && ' (administrator override)'}</DialogTitle>
        <DialogContent>
          {dialog && selfReview && REVIEW_ACTIONS.includes(dialog) && (
            <Alert severity="warning" sx={{ mb: 2 }}>
              You created this proposal. Confirming uses your <b>administrator override</b> of maker-checker separation and is
              recorded in the audit trail under your name. Where possible, leave this step to another checker or approver.
            </Alert>
          )}
          {dialog === 'APPROVE' && (
            <Alert severity="warning" sx={{ mb: 2 }}>
              Approval locks this proposal. It does not change the live loan; implementation in the LMS is a separate controlled step.
            </Alert>
          )}
          {dialog === 'IMPLEMENT' && (
            <TextField sx={{ mb: 2, mt: 1 }} label="LMS implementation reference" value={ref} onChange={(e) => setRef(e.target.value)} required />
          )}
          {dialog === 'IMPLEMENT' && !d.signed_acceptances.length && (
            <Alert severity="warning" sx={{ mb: 2 }}>
              The borrower-signed copy has not been uploaded yet. You can still record implementation; the proposal will be
              flagged <b>Signed copy pending</b> until the scan is uploaded.
            </Alert>
          )}
          <TextField sx={{ mt: 1 }} label={dialog && NEEDS_REMARKS.includes(dialog) ? 'Remarks (required)' : 'Remarks'} multiline minRows={3}
            value={remarks} onChange={(e) => setRemarks(e.target.value)} />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDialog(null)}>Cancel</Button>
          <Button variant="contained" onClick={act} color={dialog === 'REJECT' ? 'error'
              : dialog && (NEUTRAL.includes(dialog) || (selfReview && REVIEW_ACTIONS.includes(dialog))) ? 'warning' : 'primary'}
            disabled={Boolean(dialog && NEEDS_REMARKS.includes(dialog) && !remarks.trim()) || (dialog === 'IMPLEMENT' && !ref.trim())}>
            Confirm
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
}
