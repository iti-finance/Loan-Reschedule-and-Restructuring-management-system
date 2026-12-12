import {
  Box, Button, Chip, LinearProgress, Paper, Table, TableBody, TableCell, TableContainer, TableHead, TablePagination, TableRow,
} from '@mui/material';
import AddIcon from '@mui/icons-material/Add';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, errorMessage } from '../api/client';
import type { Batch, Page } from '../api/types';
import { ErrorAlert, PageHeader, StatusChip } from '../components/common';
import { fmtDate } from '../utils/format';

const MODE = { SINGLE: 'One scheme', COMPARE: 'Compare', AUTO: 'Best fit' };

/** History of bulk simulations (branch users see only their own). */
export default function BulkSimulationsPage() {
  const nav = useNavigate();
  const [data, setData] = useState<Page<Batch> | null>(null);
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(25);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.get<Page<Batch>>('/simulation-batches', { params: { page: page + 1, page_size: size } })
      .then((r) => setData(r.data)).catch((e) => setError(errorMessage(e)));
  }, [page, size]);

  return (
    <Box>
      <PageHeader title="Bulk simulations" subtitle="Simulate schemes on many loans at once, then save the results you want as proposals"
        actions={<Button variant="contained" startIcon={<AddIcon />} onClick={() => nav('/simulate/bulk')}>New bulk simulation</Button>} />
      <ErrorAlert error={error} />
      <Paper>
        {!data && <LinearProgress />}
        <TableContainer>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Ref / name</TableCell><TableCell>Schemes</TableCell><TableCell align="right">Loans</TableCell>
                <TableCell align="right">Eligible</TableCell><TableCell align="right">Not eligible</TableCell>
                <TableCell align="right">Saved</TableCell><TableCell>Status</TableCell><TableCell>Run by</TableCell><TableCell>Date</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {data?.items.map((b) => (
                <TableRow key={b.id} hover sx={{ cursor: 'pointer' }} onClick={() => nav(`/bulk-simulations/${b.id}`)}>
                  <TableCell>{b.batch_ref}{b.name && <><br /><small>{b.name}</small></>}</TableCell>
                  <TableCell>
                    <Chip size="small" label={MODE[b.scheme_mode]} sx={{ mr: 0.5 }} />
                    {b.schemes.map((s) => `${s.scheme_name} v${s.version_no}`).join(', ')}
                  </TableCell>
                  <TableCell align="right">{b.total_loans.toLocaleString('en-IN')}</TableCell>
                  <TableCell align="right">{b.status === 'COMPLETED' ? b.eligible_count.toLocaleString('en-IN') : '–'}</TableCell>
                  <TableCell align="right">{b.status === 'COMPLETED' ? (b.ineligible_count + b.error_count).toLocaleString('en-IN') : '–'}</TableCell>
                  <TableCell align="right">{b.saved_count.toLocaleString('en-IN')}</TableCell>
                  <TableCell><StatusChip status={b.status} /></TableCell>
                  <TableCell>{b.created_by}</TableCell>
                  <TableCell>{fmtDate(b.created_at)}</TableCell>
                </TableRow>
              ))}
              {data && data.items.length === 0 && (
                <TableRow><TableCell colSpan={9} align="center" sx={{ py: 4, color: 'text.secondary' }}>No bulk simulations yet.</TableCell></TableRow>
              )}
            </TableBody>
          </Table>
        </TableContainer>
        <TablePagination component="div" count={data?.total ?? 0} page={page} rowsPerPage={size}
          onPageChange={(_, p) => setPage(p)} onRowsPerPageChange={(e) => { setSize(Number(e.target.value)); setPage(0); }} />
      </Paper>
    </Box>
  );
}
