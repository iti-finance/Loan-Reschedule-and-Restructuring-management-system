import UploadIcon from '@mui/icons-material/UploadFileOutlined';
import DownloadIcon from '@mui/icons-material/FileDownloadOutlined';
import {
  Alert, Box, Button, Checkbox, Chip, CircularProgress, IconButton, Link, ListItemText, MenuItem, Paper, Stack, Table,
  TableBody, TableCell, TableContainer, TableHead, TablePagination, TableRow, TextField, ToggleButton,
  ToggleButtonGroup, Tooltip, Typography,
} from '@mui/material';
import { alpha } from '@mui/material/styles';
import { DragEvent, useEffect, useMemo, useRef, useState } from 'react';
import { Link as RouterLink } from 'react-router-dom';
import { api, download, downloadPost, errorMessage } from '../api/client';
import type { Branch } from '../api/types';
import { ErrorAlert, PageHeader, StatusChip } from '../components/common';
import { CsvPick } from '../components/bulk/MultiPick';
import { fmtDate, inr, placeName, titleCase } from '../utils/format';

interface Proposal {
  simulation_id: number; simulation_ref: string; scheme_type: string; status: string; approved_on: string | null;
  loan_account_number: string; customer_name: string; branch: string;
  existing_emi: string | null; proposed_emi: string | null; existing_tenure: number | null; proposed_tenure: number | null;
  emi_after_period?: string | null; moratorium_months?: number; reduced_emi_months?: number; pre_moratorium_months?: number;
}
interface CheckResult {
  rows: number; repeated: number; loans: number; found: Proposal[]; not_found: string[];
  no_approved: { loan_account_number: string; reason: string }[];
}

type Output = 'single' | 'per_loan' | 'zip';
type ListTab = 'found' | 'no_approved' | 'not_found';
interface Options { output: Output; withExisting: boolean }

const LIMITS = { loans: 2000, per_loan_sheets: 500, pdfs: 500 };
const OUTPUTS: { value: Output; label: string; note: string; limit: number }[] = [
  { value: 'single', label: 'Excel · all instalments on one sheet', note: 'Easy to filter and total; with a summary sheet', limit: LIMITS.loans },
  { value: 'per_loan', label: 'Excel · one sheet per loan', note: `Up to ${LIMITS.per_loan_sheets} loans`, limit: LIMITS.per_loan_sheets },
  { value: 'zip', label: 'ZIP · one PDF per loan', note: `Ready to share with branches; up to ${LIMITS.pdfs} loans`, limit: LIMITS.pdfs },
];

function csvDownload(name: string, lines: string[][]) {
  const cell = (v: string) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
  const blob = new Blob(['﻿' + lines.map((l) => l.map(cell).join(',')).join('\n')], { type: 'text/csv' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

/** The schedules of these loans in the chosen format (one loan + ZIP choice = that loan's PDF). */
async function downloadSchedules(numbers: string[], o: Options, single?: Proposal) {
  if (single && o.output === 'zip') {
    return download(`/simulations/${single.simulation_id}/schedules.pdf`,
      `${single.loan_account_number}_${o.withExisting ? 'schedules' : 'proposed_schedule'}.pdf`,
      o.withExisting ? undefined : { proposed_only: true });
  }
  const zip = o.output === 'zip';
  return downloadPost('/repayment-schedules/download', {
    loan_account_numbers: numbers, include_existing: o.withExisting, format: zip ? 'zip' : 'xlsx', layout: zip ? 'single' : o.output,
  }, single ? `${single.loan_account_number}_schedule.xlsx` : `repayment_schedules.${zip ? 'zip' : 'xlsx'}`);
}

const linkSx = { whiteSpace: 'nowrap', fontWeight: 500 } as const;
const ProposalLink = ({ p }: { p: Proposal }) => (
  <Link component={RouterLink} to={`/simulations/${p.simulation_id}`} underline="hover" sx={linkSx} onClick={(e) => e.stopPropagation()}>
    {p.simulation_ref}
  </Link>
);

/** New EMI, and when it is only the starting EMI (moratorium / reduced-EMI period), what follows it. */
function NewEmi({ p }: { p: Proposal }) {
  if (!p.emi_after_period) return <>{inr(p.proposed_emi)}</>;
  const mora = p.moratorium_months || p.pre_moratorium_months || 0;
  const reduced = p.reduced_emi_months || 0;
  const parts = [mora ? `${mora}-month moratorium` : '', reduced ? `${inr(p.proposed_emi)} for ${reduced} months` : ''].filter(Boolean);
  return (
    <Tooltip title={`${parts.join(', then ')}${parts.length ? ', then ' : ''}${inr(p.emi_after_period)} a month. The full schedule is in the download.`}>
      <Box component="span" sx={{ cursor: 'help' }}>
        {inr(p.proposed_emi)}
        <Typography component="span" variant="caption" color="text.secondary" sx={{ display: 'block', lineHeight: 1.2, whiteSpace: 'nowrap' }}>
          then {inr(p.emi_after_period)}
        </Typography>
      </Box>
    </Tooltip>
  );
}

/** Sticky bar at the bottom of the screen: format, schedule, and the Download button with the live count. */
function DownloadBar({ numbers, count, problems, source, o, setO, idle }: {
  numbers: string[]; count: number; problems: number; source: 'list' | 'file'; o: Options; setO: (o: Options) => void;
  /** Button text while there is nothing to download yet. */
  idle?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const opt = OUTPUTS.find((x) => x.value === o.output)!;
  const tooMany = count > opt.limit;
  const zip = o.output === 'zip';
  const go = async () => {
    setBusy(true);
    setError(null);
    try { await downloadSchedules(numbers, o); } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  };
  return (
    <Paper elevation={6} sx={{ position: 'sticky', bottom: 12, zIndex: 3, p: 1.5, mt: 2, borderRadius: 2 }}>
      <ErrorAlert error={error} />
      {/* one row: Format, Schedule, Download; wraps only on narrow screens */}
      <Stack direction="row" gap={1.5} alignItems="center" sx={{ flexWrap: { xs: 'wrap', md: 'nowrap' } }}>
        <TextField select size="small" label="Format" value={o.output} onChange={(e) => setO({ ...o, output: e.target.value as Output })}
          fullWidth={false} sx={{ flex: '0 1 280px', minWidth: 200 }} SelectProps={{ renderValue: (v) => OUTPUTS.find((x) => x.value === v)?.label }}>
          {OUTPUTS.map((x) => (
            <MenuItem key={x.value} value={x.value}>
              <ListItemText primary={x.label} secondary={x.note} secondaryTypographyProps={{ variant: 'caption' }} />
            </MenuItem>
          ))}
        </TextField>
        <TextField select size="small" label="Schedule" value={o.withExisting ? 'both' : 'proposed'}
          onChange={(e) => setO({ ...o, withExisting: e.target.value === 'both' })} fullWidth={false} sx={{ flex: '0 1 280px', minWidth: 200 }}>
          <MenuItem value="proposed">Proposed repayment schedule</MenuItem>
          <MenuItem value="both">Proposed and current loan schedule</MenuItem>
        </TextField>
        <Box sx={{ flex: '1 1 0', minWidth: 0 }}>
          {tooMany ? (
            <Typography variant="caption" color="warning.main" sx={{ display: 'block' }}>
              {count.toLocaleString('en-IN')} loans is more than this format allows ({opt.limit.toLocaleString('en-IN')}).
              {source === 'list' ? ' Narrow the filters or untick some loans.' : ' Choose “all instalments on one sheet”, or split the file.'}
            </Typography>
          ) : problems > 0 && count > 0 ? (
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
              The {problems} loan{problems === 1 ? '' : 's'} not included {problems === 1 ? 'is' : 'are'} listed in the file with the reason.
            </Typography>
          ) : null}
        </Box>
        <Button variant="contained" startIcon={busy ? <CircularProgress size={16} color="inherit" /> : <DownloadIcon />}
          disabled={!count || tooMany || busy} onClick={go} sx={{ flexShrink: 0 }}>
          {busy ? 'Preparing…' : !count ? (idle ?? 'Select loans to download')
            : `Download ${count.toLocaleString('en-IN')} ${zip ? `PDF${count === 1 ? '' : 's'} (ZIP)` : `schedule${count === 1 ? '' : 's'} (Excel)`}`}
        </Button>
      </Stack>
    </Paper>
  );
}

const APPROVED: [string, string][] = [['APPROVED', 'Approved'], ['COMMUNICATED', 'Communicated'], ['IMPLEMENTED', 'Implemented']];

/** Rescheduled / restructured loans (latest approved proposal each), filtered and ticked on screen. */
function PickLoans({ o, setO }: { o: Options; setO: (o: Options) => void }) {
  const [f, setF] = useState<Record<string, string>>({});
  const [branches, setBranches] = useState<Branch[]>([]);
  const [rows, setRows] = useState<Proposal[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(25);
  const [loading, setLoading] = useState(false);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [selectingAll, setSelectingAll] = useState(false);
  const [rowBusy, setRowBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { api.get<Branch[]>('/masters/branches').then((r) => setBranches(r.data)).catch(() => undefined); }, []);
  const params = useMemo(() => Object.fromEntries(Object.entries(f).filter(([, v]) => v)), [f]);
  useEffect(() => {
    setLoading(true);
    const t = setTimeout(() => {
      api.get<{ total: number; items: Proposal[] }>('/repayment-schedules/approved', { params: { ...params, page: page + 1, page_size: size } })
        .then((r) => { setRows(r.data.items); setTotal(r.data.total); setError(null); })
        .catch((e) => setError(errorMessage(e))).finally(() => setLoading(false));
    }, 250);
    return () => clearTimeout(t);
  }, [params, page, size]);

  const set = (k: string, v: string) => { setF((x) => ({ ...x, [k]: v })); setPage(0); };
  const onPage = rows.filter((r) => picked.has(r.loan_account_number)).length;
  const pageAll = rows.length > 0 && onPage === rows.length;
  const togglePage = () => setPicked((m) => {
    const n = new Set(m);
    rows.forEach((r) => (pageAll ? n.delete(r.loan_account_number) : n.add(r.loan_account_number)));
    return n;
  });
  const toggle = (r: Proposal) => setPicked((m) => {
    const n = new Set(m);
    if (n.has(r.loan_account_number)) n.delete(r.loan_account_number); else n.add(r.loan_account_number);
    return n;
  });
  const selectAllMatching = async () => {
    setSelectingAll(true);
    try {
      const r = await api.get<{ loan_account_numbers: string[] }>('/repayment-schedules/approved', { params: { ...params, numbers_only: true } });
      setPicked((m) => new Set([...m, ...r.data.loan_account_numbers]));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSelectingAll(false);
    }
  };
  const one = async (p: Proposal) => {
    setRowBusy(p.loan_account_number);
    try { await downloadSchedules([p.loan_account_number], o, p); } catch (e) { setError(errorMessage(e)); } finally { setRowBusy(null); }
  };
  const canSelectAll = pageAll && total > rows.length && picked.size < Math.min(total, LIMITS.loans);
  const field = { flex: '1 1 0', minWidth: 150 } as const;

  return (
    <>
      <ErrorAlert error={error} />
      <Paper>
        {/* all filters on one row; they wrap only on narrow screens */}
        <Stack direction="row" gap={1.25} alignItems="center" sx={{ p: 1.5, flexWrap: { xs: 'wrap', lg: 'nowrap' } }}>
          <TextField size="small" placeholder="Search loan no. or borrower" value={f.q || ''} onChange={(e) => set('q', e.target.value)}
            sx={{ flex: '1.3 1 0', minWidth: 170 }} />
          <CsvPick label={f.status ? 'Status' : 'All approved statuses'} options={APPROVED} value={f.status || ''}
            onChange={(v) => set('status', v)} sx={field} />
          <CsvPick label={f.branch_id ? 'Branch' : 'All branches'} options={branches.map((b) => [String(b.id), placeName(b.name)])}
            value={f.branch_id || ''} onChange={(v) => set('branch_id', v)} sx={field} />
          <Stack direction="row" alignItems="center" gap={0.5} sx={{ flexShrink: 0 }}>
            <TextField type="date" size="small" label="Approved from" InputLabelProps={{ shrink: true }} value={f.date_from || ''}
              onChange={(e) => set('date_from', e.target.value)} inputProps={{ max: f.date_to || undefined }} fullWidth={false} sx={{ width: 150 }} />
            <Typography color="text.secondary">–</Typography>
            <TextField type="date" size="small" label="Approved to" InputLabelProps={{ shrink: true }} value={f.date_to || ''}
              onChange={(e) => set('date_to', e.target.value)} inputProps={{ min: f.date_from || undefined }} fullWidth={false} sx={{ width: 150 }} />
          </Stack>
          {Object.keys(params).length > 0 && <Button size="small" sx={{ flexShrink: 0 }} onClick={() => { setF({}); setPage(0); }}>Reset</Button>}
        </Stack>
        {(picked.size > 0 || canSelectAll) && (
          <Alert severity="info" icon={false} sx={{ borderRadius: 0, py: 0, alignItems: 'center' }}
            action={picked.size > 0 && <Button size="small" color="inherit" onClick={() => setPicked(new Set())}>Clear</Button>}>
            {pageAll && canSelectAll ? (
              <>
                All {rows.length} loans on this page are selected{picked.size > rows.length ? ` (${picked.size.toLocaleString('en-IN')} in all)` : ''}.{' '}
                <Button size="small" disabled={selectingAll} onClick={selectAllMatching} sx={{ py: 0, verticalAlign: 'baseline' }}>
                  {selectingAll ? 'Selecting…' : `Select all ${Math.min(total, LIMITS.loans).toLocaleString('en-IN')} loans matching the filters`}
                </Button>
                {total > LIMITS.loans && ` (first ${LIMITS.loans.toLocaleString('en-IN')} of ${total.toLocaleString('en-IN')})`}
              </>
            ) : (
              <><b>{picked.size.toLocaleString('en-IN')}</b> loan{picked.size === 1 ? '' : 's'} selected</>
            )}
          </Alert>
        )}
        <TableContainer>
          <Table size="small" sx={{ '& tbody tr:hover .row-dl': { opacity: 1 } }}>
            <TableHead><TableRow>
              <TableCell padding="checkbox">
                <Checkbox size="small" checked={pageAll} indeterminate={onPage > 0 && !pageAll}
                  onChange={togglePage} inputProps={{ 'aria-label': 'Select the loans on this page' }} />
              </TableCell>
              <TableCell>Loan A/c</TableCell><TableCell>Borrower</TableCell><TableCell>Branch</TableCell>
              <TableCell>Type</TableCell><TableCell>Proposal</TableCell><TableCell>Status</TableCell>
              <TableCell sx={{ whiteSpace: 'nowrap' }}>Approved on</TableCell>
              <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>Existing EMI</TableCell>
              <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>New EMI</TableCell>
              <TableCell align="right">Tenure</TableCell>
              <TableCell padding="checkbox" />
            </TableRow></TableHead>
            <TableBody>
              {rows.map((p) => {
                const on = picked.has(p.loan_account_number);
                return (
                  <TableRow key={p.loan_account_number} hover selected={on} onClick={() => toggle(p)} sx={{ cursor: 'pointer' }}>
                    <TableCell padding="checkbox"><Checkbox size="small" checked={on} /></TableCell>
                    <TableCell sx={{ fontFamily: 'monospace', whiteSpace: 'nowrap' }}>{p.loan_account_number}</TableCell>
                    <TableCell>{titleCase(p.customer_name)}</TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>{placeName(p.branch)}</TableCell>
                    <TableCell>{p.scheme_type === 'RESCHEDULING' ? 'Rescheduled' : 'Restructured'}</TableCell>
                    <TableCell><ProposalLink p={p} /></TableCell>
                    <TableCell><StatusChip status={p.status} /></TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>{p.approved_on ? fmtDate(p.approved_on) : '—'}</TableCell>
                    <TableCell align="right" sx={{ fontVariantNumeric: 'tabular-nums' }}>{inr(p.existing_emi)}</TableCell>
                    <TableCell align="right" sx={{ fontVariantNumeric: 'tabular-nums' }}><NewEmi p={p} /></TableCell>
                    <TableCell align="right" sx={{ whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>{p.existing_tenure} → {p.proposed_tenure}</TableCell>
                    <TableCell padding="checkbox" onClick={(e) => e.stopPropagation()}>
                      <Tooltip title={`Download this loan's schedule (${o.output === 'zip' ? 'PDF' : 'Excel'})`}>
                        <span>
                          <IconButton size="small" className="row-dl" onClick={() => one(p)} disabled={rowBusy === p.loan_account_number}
                            aria-label={`Download the schedule of ${p.loan_account_number}`}
                            sx={{ opacity: rowBusy === p.loan_account_number ? 1 : 0, transition: 'opacity .15s', '&:focus-visible': { opacity: 1 } }}>
                            {rowBusy === p.loan_account_number ? <CircularProgress size={16} /> : <DownloadIcon fontSize="small" />}
                          </IconButton>
                        </span>
                      </Tooltip>
                    </TableCell>
                  </TableRow>
                );
              })}
              {!rows.length && !loading && (
                <TableRow><TableCell colSpan={12} sx={{ textAlign: 'center', py: 4, color: 'text.secondary' }}>
                  {Object.keys(params).length ? 'No rescheduled or restructured loans match these filters.' : 'No loans have an approved proposal yet.'}
                </TableCell></TableRow>
              )}
            </TableBody>
          </Table>
        </TableContainer>
        <TablePagination component="div" count={total} page={page} rowsPerPage={size} rowsPerPageOptions={[15, 25, 50, 100]}
          onPageChange={(_, p) => setPage(p)} onRowsPerPageChange={(e) => { setSize(Number(e.target.value)); setPage(0); }}
          labelDisplayedRows={({ from, to, count }) => `${from}–${to} of ${count.toLocaleString('en-IN')} loans`} />
      </Paper>
      <DownloadBar numbers={[...picked]} count={picked.size} problems={0} source="list" o={o} setO={setO} />
    </>
  );
}

function UploadList({ o, setO }: { o: Options; setO: (o: Options) => void }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const depth = useRef(0);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [source, setSource] = useState('');
  const [res, setRes] = useState<CheckResult | null>(null);
  const [list, setList] = useState<ListTab>('found');
  const [pasting, setPasting] = useState(false);
  const [pasted, setPasted] = useState('');
  const [error, setError] = useState<string | null>(null);

  const run = async (label: string, request: () => Promise<{ data: CheckResult }>) => {
    setError(null);
    setRes(null);
    setBusy(true);
    setSource(label);
    try {
      const r = await request();
      setRes(r.data);
      setList(r.data.found.length ? 'found' : r.data.no_approved.length ? 'no_approved' : 'not_found');
      setPasting(false);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = '';
    }
  };
  const check = (f: File) => {
    const body = new FormData();
    body.append('file', f);
    return run(f.name, () => api.post<CheckResult>('/repayment-schedules/check', body));
  };
  const checkPasted = () => run('Pasted loan numbers', () => api.post<CheckResult>('/repayment-schedules/check-pasted', { text: pasted }));
  const pastedCount = pasted.split(/[\s,;]+/).filter(Boolean).length;

  const isFiles = (e: DragEvent) => Array.from(e.dataTransfer.types).includes('Files');
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    depth.current = 0;
    setDragging(false);
    if (busy) return;
    const files = Array.from(e.dataTransfer.files);
    if (files.length > 1) { setError('Drop one file at a time.'); return; }
    if (files[0]) check(files[0]);
  };

  const problems = (res?.not_found.length ?? 0) + (res?.no_approved.length ?? 0);
  const exportProblems = () => res && csvDownload('loans_not_included.csv', [['Loan A/c', 'Reason'],
    ...res.not_found.map((x) => [x, 'Not found, or not in your branches']),
    ...res.no_approved.map((x) => [x.loan_account_number, x.reason])]);
  // summary chips double as the switch between the three lists
  const Summary = ({ value, label, n, color }: { value: ListTab; label: string; n: number; color: 'success' | 'warning' | 'error' }) => (
    <Chip size="small" clickable color={n ? color : 'default'} variant={list === value ? 'filled' : 'outlined'} aria-pressed={list === value}
      label={`${label} · ${n.toLocaleString('en-IN')}`} onClick={() => setList(value)} />
  );

  return (
    <>
      <ErrorAlert error={error} />
      <Paper sx={{ p: 2, mb: 2, display: 'grid', gap: 2.5, gridTemplateColumns: { xs: 'minmax(0, 1fr)', md: 'minmax(0, 1.6fr) minmax(0, 1fr)' } }}>
        <Box sx={{ minWidth: 0 }}>
          <input ref={inputRef} hidden type="file" accept=".csv,.xlsx" onChange={(e) => e.target.files?.[0] && check(e.target.files[0])} />
          {!pasting ? (
            <Box role="button" tabIndex={0} aria-label="Upload the list of loan account numbers: drag and drop or click to browse"
              onClick={() => !busy && inputRef.current?.click()}
              onKeyDown={(e) => { if (!busy && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); inputRef.current?.click(); } }}
              onDragEnter={(e) => { if (!isFiles(e)) return; e.preventDefault(); depth.current += 1; setDragging(true); }}
              onDragOver={(e) => { if (!isFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = busy ? 'none' : 'copy'; }}
              onDragLeave={(e) => { if (!isFiles(e)) return; depth.current = Math.max(0, depth.current - 1); if (!depth.current) setDragging(false); }}
              onDrop={onDrop}
              sx={(t) => ({
                border: '2px dashed', borderRadius: 2, px: 2, py: 2.5, cursor: busy ? 'progress' : 'pointer', transition: 'all .15s',
                borderColor: dragging ? 'primary.main' : 'divider',
                bgcolor: dragging ? alpha(t.palette.primary.main, 0.08) : 'transparent',
                '&:hover, &:focus-visible': busy ? {} : { borderColor: 'primary.main', bgcolor: alpha(t.palette.primary.main, 0.04), outline: 'none' },
              })}>
              <Stack direction="row" alignItems="center" gap={1.5}>
                {busy ? <CircularProgress size={26} /> : <UploadIcon color={dragging ? 'primary' : 'action'} sx={{ fontSize: 30 }} />}
                <Box sx={{ minWidth: 0 }}>
                  <Typography variant="body2" fontWeight={600}>
                    {busy ? 'Checking the loans…' : dragging ? 'Drop the file to check it' : 'Drag and drop your list of loan account numbers here'}
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    or <Box component="span" sx={{ color: 'primary.main', fontWeight: 600 }}>click to browse</Box>
                    {' '}· or{' '}
                    <Link component="button" type="button" variant="caption" fontWeight={600} underline="hover" sx={{ verticalAlign: 'baseline' }}
                      onClick={(e) => { e.stopPropagation(); setPasting(true); }}>paste loan numbers</Link>
                    {' '}· .xlsx or .csv, one column "Loan account number"
                  </Typography>
                </Box>
              </Stack>
            </Box>
          ) : (
            <Box>
              <TextField multiline minRows={4} maxRows={10} autoFocus value={pasted} onChange={(e) => setPasted(e.target.value)}
                label="Paste loan account numbers" placeholder={'One per line, or separated by commas or spaces\nLVAHM00422-230330244\nLVWAS17525-260446815'}
                helperText={pastedCount ? `${pastedCount.toLocaleString('en-IN')} entr${pastedCount === 1 ? 'y' : 'ies'}` : 'Copy a column from Excel or an email and paste it here'} />
              <Stack direction="row" gap={1} sx={{ mt: 1 }}>
                <Button variant="outlined" size="small" disabled={!pastedCount || busy} onClick={checkPasted}
                  startIcon={busy ? <CircularProgress size={14} /> : undefined}>Check loans</Button>
                <Button size="small" onClick={() => setPasting(false)}>Upload a file instead</Button>
              </Stack>
            </Box>
          )}
        </Box>
        <Box sx={{ minWidth: 0 }}>
          <Typography variant="body2" sx={{ mb: 0.75 }}>
            Only <b>approved</b> proposals are included (approved, communicated or implemented). When a loan has several,
            the latest approved one is used.
          </Typography>
          <Typography variant="caption" color="text.secondary" component="div" sx={{ mb: 1 }}>
            Up to <b>{LIMITS.loans.toLocaleString('en-IN')}</b> loans for Excel on one sheet;
            up to <b>{LIMITS.pdfs}</b> for one sheet per loan or a ZIP of PDFs.
          </Typography>
          <Button size="small" startIcon={<DownloadIcon />} onClick={() => download('/repayment-schedules/template.xlsx', 'repayment_schedules_loans.xlsx')}>
            Download template
          </Button>
        </Box>
      </Paper>

      {res && (
        <Paper>
          <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap" sx={{ p: 2, pb: 1.5 }}>
            <Box sx={{ mr: 1 }}>
              <Typography variant="subtitle2">{source}</Typography>
              <Typography variant="caption" color="text.secondary">
                {res.rows.toLocaleString('en-IN')} entries · {res.loans.toLocaleString('en-IN')} loans
              </Typography>
            </Box>
            <Summary value="found" label="Matched & ready" n={res.found.length} color="success" />
            <Summary value="no_approved" label="No approved proposal" n={res.no_approved.length} color="warning" />
            <Summary value="not_found" label="Not found" n={res.not_found.length} color="error" />
            {res.repeated > 0 && <Chip size="small" variant="outlined" label={`Duplicates removed · ${res.repeated}`} />}
            {problems > 0 && <Button size="small" sx={{ ml: 'auto' }} startIcon={<DownloadIcon />} onClick={exportProblems}>Skipped loans (.csv)</Button>}
          </Stack>
          <TableContainer>
            <Table size="small">
              {list === 'found' && (
                <>
                  <TableHead><TableRow>
                    <TableCell>Loan A/c</TableCell><TableCell>Borrower</TableCell><TableCell>Branch</TableCell>
                    <TableCell>Proposal</TableCell><TableCell>Status</TableCell>
                    <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>Existing EMI</TableCell>
                    <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>New EMI</TableCell>
                    <TableCell align="right">Tenure</TableCell>
                  </TableRow></TableHead>
                  <TableBody>
                    {res.found.map((p) => (
                      <TableRow key={p.loan_account_number} hover>
                        <TableCell sx={{ fontFamily: 'monospace', whiteSpace: 'nowrap' }}>{p.loan_account_number}</TableCell>
                        <TableCell>{titleCase(p.customer_name)}</TableCell><TableCell>{placeName(p.branch)}</TableCell>
                        <TableCell><ProposalLink p={p} /></TableCell>
                        <TableCell><StatusChip status={p.status} /></TableCell>
                        <TableCell align="right">{inr(p.existing_emi)}</TableCell>
                        <TableCell align="right"><NewEmi p={p} /></TableCell>
                        <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>{p.existing_tenure} → {p.proposed_tenure}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </>
              )}
              {list !== 'found' && (
                <>
                  <TableHead><TableRow><TableCell>Loan A/c</TableCell><TableCell>Reason</TableCell></TableRow></TableHead>
                  <TableBody>
                    {(list === 'not_found'
                      ? res.not_found.map((x) => ({ loan_account_number: x, reason: 'Not found, or not in your branches' }))
                      : res.no_approved).map((x) => (
                      <TableRow key={x.loan_account_number} hover>
                        <TableCell sx={{ fontFamily: 'monospace', whiteSpace: 'nowrap' }}>{x.loan_account_number}</TableCell>
                        <TableCell>{x.reason}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </>
              )}
              {((list === 'found' && !res.found.length) || (list === 'not_found' && !res.not_found.length)
                || (list === 'no_approved' && !res.no_approved.length)) && (
                <TableBody><TableRow><TableCell colSpan={8} sx={{ color: 'text.secondary', textAlign: 'center', py: 3 }}>None</TableCell></TableRow></TableBody>
              )}
            </Table>
          </TableContainer>
        </Paper>
      )}

      {/* always shown, so the format can be chosen before the file; enabled once loans are matched */}
      <DownloadBar source="file" count={res?.found.length ?? 0} problems={problems} o={o} setO={setO}
        idle={res ? undefined : 'Upload or paste loan numbers to download'}
        numbers={res ? res.found.map((p) => p.loan_account_number).concat(res.not_found, res.no_approved.map((x) => x.loan_account_number)) : []} />
    </>
  );
}

export default function RepaymentSchedulesPage() {
  const [mode, setMode] = useState<'pick' | 'upload'>('pick');
  // one choice of format and schedule for both ways of picking loans (and the row download icons)
  const [o, setO] = useState<Options>({ output: 'single', withExisting: false });
  return (
    <Box>
      <PageHeader title="Repayment schedules"
        subtitle="Download the repayment schedules of rescheduled and restructured loans (approved proposals)" />
      <ToggleButtonGroup exclusive size="small" value={mode} onChange={(_, v) => v && setMode(v)} sx={{ mb: 2 }}>
        <ToggleButton value="pick" sx={{ px: 2 }}>Choose from list</ToggleButton>
        <ToggleButton value="upload" sx={{ px: 2 }}>Upload a file</ToggleButton>
      </ToggleButtonGroup>
      {mode === 'pick' ? <PickLoans o={o} setO={setO} /> : <UploadList o={o} setO={setO} />}
    </Box>
  );
}
