import {
  Accordion, AccordionDetails, AccordionSummary, Alert, Box, Button, Checkbox, Chip, ChipProps, CircularProgress, FormControlLabel, IconButton, Paper, Stack, Tab, Table, TableBody, TableCell,
  TableContainer, TableHead, TableRow, Tabs, Tooltip, Typography,
} from '@mui/material';
import { alpha } from '@mui/material/styles';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import DeleteSweepIcon from '@mui/icons-material/DeleteSweep';
import DownloadIcon from '@mui/icons-material/Download';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import UploadIcon from '@mui/icons-material/UploadFile';
import { ChangeEvent, DragEvent, ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api, download, errorMessage } from '../api/client';
import { ErrorAlert, PageHeader, StatusChip } from '../components/common';
import { fmtDate } from '../utils/format';

interface RowResult {
  row: number; loan_account_number: string | null; valid: boolean; action: string | null; errors: string[];
  /** File rows covered by this result: a schedule upload has one result per loan, e.g. "2–61". */
  row_range?: string;
  /** Imported anyway, but flagged (e.g. no future EMIs, so the loan cannot be rescheduled). */
  warnings?: string[];
  notes?: string[]; imported?: boolean;
}

interface Upload {
  id: number; upload_type?: string; file_name: string; status: string; total_rows: number; valid_rows: number;
  error_rows: number; imported_rows: number; created_at: string; uploaded_by: string; error_message?: string; rows?: RowResult[];
}

type Kind = 'loans' | 'schedules';

/** Everything that differs between the two upload tabs. Columns mirror backend app/services/uploads.py. */
const KINDS: Record<Kind, {
  tab: string; uploadType: string; endpoint: string; template: [string, string]; fileLabel: string;
  mandatory: string[]; optional: string[]; help: ReactNode; columnHelp: ReactNode; resultUnit: string;
  importLabel: (n: number) => string; clearConfirm: string;
}> = {
  loans: {
    tab: 'Loans',
    uploadType: 'LOANS',
    endpoint: '/uploads/loans',
    template: ['/uploads/templates/loans', 'lrms_loan_template.xlsx'],
    fileLabel: 'loan file',
    mandatory: [
      'Loan_No', 'Customer_Name', 'Hub_Branch', 'Original_Loan_Amount', 'First_Disbursement_Date', 'Emi_Start_Date',
      'Emi_End_Date', 'Emi_Receivable_Due_During_Period_No_Of_Emi', 'Emi_Received_During_The_Period_No_Of_Emi',
      'Current_Interest_Rate', 'Original_Loan_Tenure', 'Loan_Product', 'Original_Emi_Amount', 'Loan_Balance',
      'O_S_Principal', 'O_S_Interest', 'Loan_Dpd', 'Data_As_Of_Date',
    ],
    optional: [
      'Customer_Id', 'Spoke_Branch', 'State', 'Vehicle_No', 'Contact_Number', 'Old_New', 'Manufacturer', 'Loan_Status',
      'Closure_Date', 'Due_Day', 'Emi_Balance_Outstanding_No_Of_Emi', 'Last_Payment_Received_Date', 'Npa_Flag',
      'Npa Sub Classification', 'NACH', 'NACH end date', 'Penal_Interest', 'Bounce_Charges', 'Other_Charges',
    ],
    help: <>
      Step 1 validates every row (mandatory columns, formats, duplicates). Step 2 imports only valid rows.
      Hub_Branch must already exist in Settings &gt; Branches (by code or name): add or upload new branches there first,
      otherwise the row is rejected. A Loan_Product not yet in LRMS is created on import.
    </>,
    columnHelp: <>
      Dates must be DD-MM-YYYY (e.g. 05-08-2024). Loan_Balance = future principal outstanding · O_S_Principal / O_S_Interest = overdue principal / interest ·
      Emi_Receivable… = EMIs due till date · Emi_Received… = EMIs paid till date.
      Future EMIs = Original_Loan_Tenure − EMIs due; the next due date is derived from Due_Day and Data_As_Of_Date.
      EMIs are taken as monthly at a fixed rate.
    </>,
    resultUnit: 'row',
    importLabel: (n) => `Import ${n} valid rows`,
    clearConfirm: 'Clear the loan upload history? Imported loans are kept; only the upload records and their row results are deleted. Uploads still importing are kept.',
  },
  schedules: {
    tab: 'Repayment schedules',
    uploadType: 'SCHEDULE',
    endpoint: '/uploads/schedules',
    template: ['/uploads/templates/schedules', 'lrms_repayment_schedule_template.xlsx'],
    fileLabel: 'repayment schedule file',
    mandatory: ['Loan No', 'Instl Date', 'Instl No', 'Instl Amount', 'Prin Comp', 'Int Comp', 'Bill Flag'],
    optional: [],
    help: <>
      One row per instalment, all instalments of a loan in the same file. Step 1 checks every loan's schedule
      (results are one line per loan); Step 2 imports the valid ones. The loan must already be in LRMS, and
      its existing schedule is replaced.
    </>,
    columnHelp: <>
      Instl Date = EMI due date (DD-MM-YYYY or DD/MM/YYYY) · Instl No = instalment number · Instl Amount = EMI ·
      Prin Comp / Int Comp = principal / interest due · Bill Flag Y = EMI already generated in the LMS, N = not yet generated.
      Only N instalments are used as the existing schedule in simulations. A moratorium instalment may have
      Instl Amount 0 and a negative Prin Comp. Opening / closing principal are derived from the end of the schedule.
    </>,
    resultUnit: 'loan',
    importLabel: (n) => `Import ${n} valid loan schedule${n === 1 ? '' : 's'}`,
    clearConfirm: 'Clear the repayment schedule upload history? Imported schedules are kept; only the upload records and their results are deleted. Uploads still importing are kept.',
  },
};

/** Which result rows to list; set by clicking a summary chip or the "Errors & flags only" checkbox. */
type RowFilter = 'all' | 'valid' | 'errors' | 'flagged' | 'imported' | 'issues';

const isFlagged = (r: RowResult) => r.valid && (r.warnings || []).length > 0;
const isError = (r: RowResult) => !r.valid || r.imported === false;
const MATCH: Record<RowFilter, (r: RowResult) => boolean> = {
  all: () => true,
  valid: (r) => r.valid,
  errors: isError,
  flagged: isFlagged,
  imported: (r) => r.imported === true,
  issues: (r) => isError(r) || isFlagged(r),
};

export default function BulkUploadPage() {
  const [params, setParams] = useSearchParams();
  const kind: Kind = params.get('tab') === 'schedules' ? 'schedules' : 'loans';
  const cfg = KINDS[kind];

  // A file dropped next to the drop zone would make the browser open it and leave the app.
  useEffect(() => {
    const block = (e: globalThis.DragEvent) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types).includes('Files')) e.preventDefault();
    };
    window.addEventListener('dragover', block);
    window.addEventListener('drop', block);
    return () => { window.removeEventListener('dragover', block); window.removeEventListener('drop', block); };
  }, []);

  return (
    <Box>
      <PageHeader title="Bulk upload" subtitle="Excel/CSV upload with validation before import"
        actions={<Button startIcon={<DownloadIcon />} onClick={() => download(...cfg.template)}>Download template</Button>} />
      <Tabs value={kind} onChange={(_, v: Kind) => setParams(v === 'loans' ? {} : { tab: v })} sx={{ mb: 2 }}>
        <Tab value="loans" label={KINDS.loans.tab} />
        <Tab value="schedules" label={KINDS.schedules.tab} />
      </Tabs>
      {/* key: each tab keeps its own upload, results and history */}
      <UploadPanel key={kind} kind={kind} />
    </Box>
  );
}

function UploadPanel({ kind }: { kind: Kind }) {
  const cfg = KINDS[kind];
  const [current, setCurrent] = useState<Upload | null>(null);
  const [history, setHistory] = useState<Upload[]>([]);
  const [updateExisting, setUpdateExisting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<RowFilter>('all');

  const loadHistory = useCallback(() => {
    api.get('/uploads', { params: { upload_type: cfg.uploadType } }).then((r) => setHistory(r.data.items));
  }, [cfg.uploadType]);
  useEffect(loadHistory, [loadHistory]);

  // poll while processing in background
  useEffect(() => {
    if (current?.status !== 'PROCESSING') return;
    const t = setInterval(async () => {
      const { data } = await api.get<Upload>(`/uploads/${current.id}`);
      setCurrent(data);
      if (data.status !== 'PROCESSING') loadHistory();
    }, 2000);
    return () => clearInterval(t);
  }, [current, loadHistory]);

  const [dragging, setDragging] = useState(false);
  const dragDepth = useRef(0);          // dragenter/leave fire for child elements too
  const inputRef = useRef<HTMLInputElement>(null);

  const uploadFile = async (f: File) => {
    setError(null);
    if (!/\.(csv|xlsx)$/i.test(f.name)) {
      setError(`"${f.name}" is not supported. Upload an .xlsx or .csv file (use Download template).`);
      return;
    }
    setBusy(true);
    const fd = new FormData();
    fd.append('file', f);
    if (kind === 'loans') fd.append('update_existing', String(updateExisting));
    try {
      const { data } = await api.post<Upload>(cfg.endpoint, fd);
      setCurrent(data);
      setFilter('all');
      loadHistory();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const onFile = (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (f) uploadFile(f);
  };

  const isFileDrag = (e: DragEvent) => Array.from(e.dataTransfer.types).includes('Files');
  const onDragEnter = (e: DragEvent) => {
    if (!isFileDrag(e)) return;
    e.preventDefault();
    dragDepth.current += 1;
    setDragging(true);
  };
  const onDragOver = (e: DragEvent) => {
    if (!isFileDrag(e)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = busy ? 'none' : 'copy';
  };
  const onDragLeave = (e: DragEvent) => {
    if (!isFileDrag(e)) return;
    dragDepth.current = Math.max(0, dragDepth.current - 1);
    if (dragDepth.current === 0) setDragging(false);
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    dragDepth.current = 0;
    setDragging(false);
    if (busy) return;
    const files = Array.from(e.dataTransfer.files);
    if (files.length > 1) {
      setError('Drop one file at a time.');
      return;
    }
    if (files[0]) uploadFile(files[0]);
  };

  const process = async () => {
    if (!current) return;
    try {
      await api.post(`/uploads/${current.id}/process`);
      setCurrent({ ...current, status: 'PROCESSING' });
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const [clearing, setClearing] = useState(false);
  const clearHistory = async () => {
    if (!window.confirm(cfg.clearConfirm)) return;
    setError(null);
    setClearing(true);
    try {
      await api.delete('/uploads', { params: { upload_type: cfg.uploadType } });
      if (current && current.status !== 'PROCESSING') setCurrent(null);
      loadHistory();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setClearing(false);
    }
  };

  const [deleting, setDeleting] = useState<number | null>(null);
  const deleteUpload = async (h: Upload) => {
    if (!window.confirm(`Delete the upload record "${h.file_name}" (${fmtDate(h.created_at)})? `
      + 'Imported data is kept; only this upload record and its results are deleted.')) return;
    setError(null);
    setDeleting(h.id);
    try {
      await api.delete(`/uploads/${h.id}`);
      if (current?.id === h.id) setCurrent(null);
      loadHistory();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setDeleting(null);
    }
  };

  const open = async (id: number) => {
    setCurrent((await api.get<Upload>(`/uploads/${id}`)).data);
    setFilter('all');
  };
  const flagged = (current?.rows || []).filter(isFlagged).length;
  const rows = (current?.rows || []).filter(MATCH[filter]);
  // Summary chip that filters the rows below; clicking the active one again shows all rows.
  const FilterChip = ({ value, label, color }: { value: RowFilter; label: string; color: ChipProps['color'] }) => {
    const active = filter === value;
    return (
      <Chip label={label} size="small" color={color} clickable aria-pressed={active}
        onClick={() => setFilter(active ? 'all' : value)}
        sx={active ? { outline: '2px solid', outlineColor: 'text.primary', outlineOffset: 1, fontWeight: 700 } : undefined} />
    );
  };
  const perLoan = cfg.resultUnit === 'loan';

  return (
    <>
      <ErrorAlert error={error} />
      <Paper sx={{ p: 2, mb: 2 }}>
        <input ref={inputRef} hidden type="file" accept=".csv,.xlsx" onChange={onFile} />
        <Box
          role="button" tabIndex={0} aria-label={`Upload ${cfg.fileLabel}: drag and drop or click to browse`}
          onClick={() => !busy && inputRef.current?.click()}
          onKeyDown={(e) => { if (!busy && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); inputRef.current?.click(); } }}
          onDragEnter={onDragEnter} onDragOver={onDragOver} onDragLeave={onDragLeave} onDrop={onDrop}
          sx={(t) => ({
            border: '2px dashed', borderRadius: 2, px: 2, py: 1.5, mb: 1, maxWidth: 560,
            cursor: busy ? 'progress' : 'pointer', transition: 'all .15s',
            borderColor: dragging ? 'primary.main' : 'divider',
            bgcolor: dragging ? alpha(t.palette.primary.main, 0.08) : 'transparent',
            '&:hover, &:focus-visible': busy ? {} : { borderColor: 'primary.main', bgcolor: alpha(t.palette.primary.main, 0.04), outline: 'none' },
          })}
        >
          {busy ? (
            <Stack direction="row" alignItems="center" gap={1.5}>
              <CircularProgress size={24} />
              <Typography variant="body2">Uploading and validating…</Typography>
            </Stack>
          ) : (
            <Stack direction="row" alignItems="center" gap={1.5}>
              <UploadIcon color={dragging ? 'primary' : 'action'} sx={{ fontSize: 28 }} />
              <Box>
                <Typography variant="body2" fontWeight={600}>
                  {dragging ? 'Drop the file to upload' : `Drag and drop your ${cfg.fileLabel} here`}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  or <Box component="span" sx={{ color: 'primary.main', fontWeight: 600 }}>click to browse</Box> · .xlsx or .csv, one file at a time
                </Typography>
              </Box>
            </Stack>
          )}
        </Box>
        {kind === 'loans' && (
          <Stack direction="row" gap={2} alignItems="center" flexWrap="wrap">
            <FormControlLabel control={<Checkbox checked={updateExisting} onChange={(e) => setUpdateExisting(e.target.checked)} />}
              label="Update loans that already exist" />
          </Stack>
        )}
        <Typography variant="caption" color="text.secondary" component="div">{cfg.help}</Typography>
        <Accordion disableGutters elevation={0} sx={{ mt: 1, '&:before': { display: 'none' }, bgcolor: 'transparent' }}>
          <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ px: 0, minHeight: 0, '& .MuiAccordionSummary-content': { my: 0.5 } }}>
            <Typography variant="body2" color="primary">Template columns ({cfg.mandatory.length + cfg.optional.length})</Typography>
          </AccordionSummary>
          <AccordionDetails sx={{ px: 0 }}>
            <Typography variant="caption" color="text.secondary">Mandatory</Typography>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mb: 1 }}>
              {cfg.mandatory.map((c) => <Chip key={c} size="small" color="primary" label={c} />)}
            </Box>
            {cfg.optional.length > 0 && <>
              <Typography variant="caption" color="text.secondary">Optional</Typography>
              <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mb: 1 }}>
                {cfg.optional.map((c) => <Chip key={c} size="small" variant="outlined" label={c} />)}
              </Box>
            </>}
            <Typography variant="caption" color="text.secondary" component="div">{cfg.columnHelp}</Typography>
          </AccordionDetails>
        </Accordion>
      </Paper>

      {current && (
        <Paper sx={{ p: 2, mb: 2 }}>
          <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap" sx={{ mb: 1 }}>
            <Box sx={{ flexGrow: 1 }}>
              <Typography variant="subtitle1">{current.file_name}</Typography>
              <Typography variant="body2" color="text.secondary">Uploaded by {current.uploaded_by}</Typography>
              {perLoan && <Typography variant="caption" color="text.secondary">Counts are per loan</Typography>}
            </Box>
            <StatusChip status={current.status} />
            <FilterChip value="all" label={`Total ${current.total_rows}`} color="default" />
            <FilterChip value="valid" label={`Valid ${current.valid_rows}`} color="success" />
            <FilterChip value="errors" label={`Errors ${current.error_rows}`} color={current.error_rows ? 'error' : 'default'} />
            {flagged > 0 && <FilterChip value="flagged" label={`Flagged ${flagged}`} color="warning" />}
            {current.status === 'COMPLETED' && <FilterChip value="imported" label={`Imported ${current.imported_rows}`} color="primary" />}
            <FormControlLabel label="Errors & flags only" control={
              <Checkbox size="small" checked={filter === 'issues'} onChange={(e) => setFilter(e.target.checked ? 'issues' : 'all')} />} />
            {current.status === 'VALIDATED' && current.valid_rows > 0 && (
              <Button variant="contained" onClick={process}>{cfg.importLabel(current.valid_rows)}</Button>
            )}
          </Stack>
          {current.status === 'PROCESSING' && <Alert severity="info">Import running in the background…</Alert>}
          {current.error_message && <Alert severity="error">{current.error_message}</Alert>}
          <TableContainer sx={{ maxHeight: 420 }}>
            <Table size="small" stickyHeader>
              <TableHead><TableRow>
                <TableCell>{perLoan ? 'Rows' : 'Row'}</TableCell><TableCell>{perLoan ? 'Loan No' : 'Loan_No'}</TableCell>
                <TableCell>Result</TableCell><TableCell>Details</TableCell>
              </TableRow></TableHead>
              <TableBody>
                {rows.map((r) => (
                  <TableRow key={r.row}>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>{r.row_range ?? r.row}</TableCell>
                    <TableCell>{r.loan_account_number || '-'}</TableCell>
                    <TableCell>
                      {r.valid ? <Chip size="small" color={r.imported === false ? 'error' : isFlagged(r) ? 'warning' : 'success'}
                        label={(r.imported === false ? 'Import failed' : r.imported ? `Imported (${r.action})` : `Valid – ${r.action}`)
                          + (r.imported !== false && isFlagged(r) ? ' · flagged' : '')} />
                        : <Chip size="small" color="error" label="Invalid" />}
                    </TableCell>
                    <TableCell>
                      {r.errors.length > 0 && <Box sx={{ color: 'error.main' }}>{r.errors.join('; ')}</Box>}
                      {(r.warnings || []).length > 0 && <Box sx={{ color: 'warning.dark' }}>⚠ {(r.warnings || []).join('; ')}</Box>}
                      {(r.notes || []).length > 0 && (
                        <Box sx={{ color: 'text.secondary' }}>
                          {(r.notes || []).map((n) => (current.status === 'COMPLETED' && r.imported ? n.replace(' will be ', ' ') : n)).join('; ')}
                        </Box>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        </Paper>
      )}

      <Paper sx={{ p: 2 }}>
        <Stack direction="row" alignItems="center" sx={{ mb: 1 }}>
          <Typography variant="subtitle1" sx={{ flexGrow: 1 }}>Upload history</Typography>
          <Button size="small" color="error" startIcon={<DeleteSweepIcon />} disabled={history.length === 0 || clearing}
            onClick={clearHistory}>
            Clear
          </Button>
        </Stack>
        <Table size="small">
          <TableHead><TableRow>
            <TableCell>Date</TableCell><TableCell>File</TableCell><TableCell>Uploaded by</TableCell><TableCell>Status</TableCell>
            <TableCell align="right">{perLoan ? 'Loans' : 'Rows'}</TableCell><TableCell align="right">Valid</TableCell>
            <TableCell align="right">Errors</TableCell><TableCell align="right">Imported</TableCell>
            <TableCell padding="checkbox" />
          </TableRow></TableHead>
          <TableBody>
            {history.map((h) => (
              <TableRow key={h.id} hover sx={{ cursor: 'pointer' }} onClick={() => open(h.id)}>
                <TableCell>{fmtDate(h.created_at)}</TableCell><TableCell>{h.file_name}</TableCell>
                <TableCell>{h.uploaded_by}</TableCell>
                <TableCell><StatusChip status={h.status} /></TableCell>
                <TableCell align="right">{h.total_rows}</TableCell><TableCell align="right">{h.valid_rows}</TableCell>
                <TableCell align="right">{h.error_rows}</TableCell><TableCell align="right">{h.imported_rows}</TableCell>
                <TableCell padding="checkbox" onClick={(e) => e.stopPropagation()}>
                  <Tooltip title={h.status === 'PROCESSING' ? 'Still importing' : 'Delete this upload record'}>
                    <span>
                      <IconButton size="small" color="error" aria-label={`Delete upload ${h.file_name}`}
                        disabled={h.status === 'PROCESSING' || deleting === h.id || clearing}
                        onClick={() => deleteUpload(h)}>
                        <DeleteOutlineIcon fontSize="small" />
                      </IconButton>
                    </span>
                  </Tooltip>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Paper>
    </>
  );
}
