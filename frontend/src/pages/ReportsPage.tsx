import {
  Alert, Box, Button, FormControlLabel, MenuItem, Paper, Switch, Table, TableBody, TableCell, TableContainer, TableHead,
  TablePagination, TableRow, TextField, Typography,
} from '@mui/material';
import XlsIcon from '@mui/icons-material/GridOn';
import PdfIcon from '@mui/icons-material/PictureAsPdf';
import { useEffect, useMemo, useState } from 'react';
import { api, download, errorMessage } from '../api/client';
import type { Branch, Product, ReportResult } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { ErrorAlert, PageHeader } from '../components/common';
import { CsvPick } from '../components/bulk/MultiPick';
import { fmtDate, inr, placeName, statusLabel, titleCase } from '../utils/format';

const STATUSES = ['DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'APPROVED', 'REJECTED', 'COMMUNICATED', 'IMPLEMENTED'];
/** One row per instalment: Excel only, with the option to add the current loan's schedule. */
const SCHEDULE_REPORT = 'REPAYMENT_SCHEDULES';

export default function ReportsPage() {
  const { can } = useAuth();
  const [catalogue, setCatalogue] = useState<{ code: string; title: string }[]>([]);
  const [code, setCode] = useState('RESCHEDULING_REGISTER');
  const [f, setF] = useState<Record<string, string>>({});
  const [branches, setBranches] = useState<Branch[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [withExisting, setWithExisting] = useState(false);
  const [data, setData] = useState<ReportResult | null>(null);
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(50);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.get('/reports').then((r) => setCatalogue(r.data));
    api.get<Branch[]>('/masters/branches').then((r) => setBranches(r.data));
    api.get<Product[]>('/masters/products').then((r) => setProducts(r.data));
  }, []);

  const isSchedule = code === SCHEDULE_REPORT;
  const params = useMemo(() => ({
    ...Object.fromEntries(Object.entries(f).filter(([, v]) => v !== '')),
    ...(isSchedule && withExisting ? { include_existing: 'true' } : {}),
  }), [f, isSchedule, withExisting]);

  useEffect(() => {
    setError(null);
    api.get<ReportResult>(`/reports/${code}`, { params: { ...params, page: page + 1, page_size: size } })
      .then((r) => setData(r.data)).catch((e) => setError(errorMessage(e)));
  }, [code, params, page, size]);

  const set = (k: string) => (e: { target: { value: string } }) => { setF({ ...f, [k]: e.target.value }); setPage(0); };
  const states = Array.from(new Set(branches.map((b) => b.state))).sort();
  // several values per filter, sent comma-separated; nothing picked = all
  const sel = (k: string, label: string, opts: [string, string][]) => (
    <CsvPick label={label} options={opts} value={f[k] || ''} onChange={(v) => set(k)({ target: { value: v } })} />
  );

  return (
    <Box>
      <PageHeader title="Reports & MIS" actions={can('report:export') && <>
        <Button startIcon={<XlsIcon />} onClick={() => download(`/reports/${code}/export`, `${code.toLowerCase()}.xlsx`, { ...params, fmt: 'xlsx' })
          .catch((e) => setError(errorMessage(e)))}>Excel</Button>
        {!isSchedule && <Button startIcon={<PdfIcon />} onClick={() => download(`/reports/${code}/export`, `${code.toLowerCase()}.pdf`, { ...params, fmt: 'pdf' })
          .catch((e) => setError(errorMessage(e)))}>PDF</Button>}
      </>} />
      <ErrorAlert error={error} />
      <Paper sx={{ p: 2, mb: 2 }}>
        <TextField select label="Report" value={code} onChange={(e) => { setCode(e.target.value); setPage(0); }} sx={{ mb: 2 }}>
          {catalogue.map((c) => <MenuItem key={c.code} value={c.code}>{c.title}</MenuItem>)}
        </TextField>
        <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: 'repeat(auto-fill, minmax(190px, 1fr))' }}>
          <TextField type="date" label="From" InputLabelProps={{ shrink: true }} value={f.date_from || ''} onChange={set('date_from')} />
          <TextField type="date" label="To" InputLabelProps={{ shrink: true }} value={f.date_to || ''} onChange={set('date_to')} />
          {sel('branch_id', 'Branch', branches.map((b) => [String(b.id), placeName(b.name)]))}
          {sel('state', 'State', states.map((s) => [s, placeName(s)]))}
          {sel('product_id', 'Product', products.map((p) => [String(p.id), titleCase(p.name)]))}
          {sel('scheme_type', 'Scheme type', [['RESCHEDULING', 'Rescheduling'], ['RESTRUCTURING', 'Restructuring']])}
          {sel('status', 'Approval status', STATUSES.map((s) => [s, statusLabel(s)]))}
          <TextField label="Loan account no." value={f.loan_account_number || ''} onChange={set('loan_account_number')} />
        </Box>
        {isSchedule && (
          <Box sx={{ mt: 1.5, display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap' }}>
            <FormControlLabel control={<Switch checked={withExisting} onChange={(e) => { setWithExisting(e.target.checked); setPage(0); }} />}
              label="Include the current loan's schedule" />
            <Alert severity="info" sx={{ py: 0, flex: '1 1 380px' }}>
              One row per instalment of each saved proposal. Bulk results that were not saved as proposals have no stored
              schedule; save them from the bulk simulation first.
            </Alert>
          </Box>
        )}
      </Paper>
      {data && (
        <Paper>
          <Typography variant="subtitle1" sx={{ p: 2, pb: 0 }}>{data.title}</Typography>
          <TableContainer sx={{ maxHeight: 560 }}>
            <Table size="small" stickyHeader>
              <TableHead><TableRow>{data.columns.map((c) => <TableCell key={c.key} align={c.money ? 'right' : 'left'}>{c.label}</TableCell>)}</TableRow></TableHead>
              <TableBody>
                {data.rows.map((r, i) => (
                  <TableRow key={i} hover>
                    {data.columns.map((c) => (
                      <TableCell key={c.key} align={c.money ? 'right' : 'left'}>
                        {c.money ? inr(r[c.key] as string) : c.key === 'due_date' ? fmtDate(r[c.key] as string) : c.key === 'status' || c.key === 'verdict' ? statusLabel(String(r[c.key] ?? '')) : String(r[c.key] ?? '-')}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
                {!data.rows.length && <TableRow><TableCell colSpan={data.columns.length}>No records for the selected filters.</TableCell></TableRow>}
              </TableBody>
            </Table>
          </TableContainer>
          <TablePagination component="div" count={data.total} page={page} rowsPerPage={size} onPageChange={(_, p) => setPage(p)}
            onRowsPerPageChange={(e) => { setSize(Number(e.target.value)); setPage(0); }} rowsPerPageOptions={[25, 50, 100, 200]} />
        </Paper>
      )}
    </Box>
  );
}
