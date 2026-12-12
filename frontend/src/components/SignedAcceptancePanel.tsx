import {
  Alert, Box, Button, Chip, IconButton, Paper, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Tooltip,
  Typography, alpha,
} from '@mui/material';
import CloseIcon from '@mui/icons-material/Close';
import FileIcon from '@mui/icons-material/InsertDriveFileOutlined';
import PdfIcon from '@mui/icons-material/PictureAsPdf';
import UploadIcon from '@mui/icons-material/UploadFile';
import ViewIcon from '@mui/icons-material/Visibility';
import { DragEvent, useRef, useState } from 'react';
import { api, download, errorMessage } from '../api/client';
import type { SimulationDetail } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { canDownloadProposal } from '../utils/branches';
import { fmtDate, fmtDateTime, isoDay } from '../utils/format';
import DatePickerField from './DatePickerField';

const UPLOAD_STATES = ['APPROVED', 'COMMUNICATED', 'IMPLEMENTED'];
const MAX_MB = 10;
const ACCEPT = '.pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png';
const OK_TYPE = /\.(pdf|jpe?g|png)$/i;

const size = (n: number) => (n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

/** Download the proposal PDF that the borrower signs. */
export function downloadProposalPdf(d: Pick<SimulationDetail, 'id' | 'simulation_ref'>) {
  return download(`/simulations/${d.id}/proposal.pdf`, `${d.simulation_ref}.pdf`, undefined, true);
}

/** Borrower-signed copy of the approved proposal: upload a scan, view earlier uploads.
 *  It may arrive after LMS implementation; until then the proposal is flagged \"signed copy pending\". */
export default function SignedAcceptancePanel({ d, onChanged }: { d: SimulationDetail; onChanged: (d: SimulationDetail) => void }) {
  const { can, user } = useAuth();
  const input = useRef<HTMLInputElement>(null);
  const today = isoDay(new Date());  // local day; toISOString would give the UTC day (yesterday before 5:30 am IST)
  // The borrower can only sign after approval.
  const earliest = d.workflow.decided_at ? isoDay(new Date(d.workflow.decided_at)) : undefined;
  const [file, setFile] = useState<File | null>(null);
  const [signedOn, setSignedOn] = useState(today);
  const [remarks, setRemarks] = useState('');
  const [busy, setBusy] = useState(false);
  const [drag, setDrag] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const docs = d.signed_acceptances;
  const canUpload = UPLOAD_STATES.includes(d.status) && (can('workflow:submit') || can('workflow:implement'));
  if (!['APPROVED', 'COMMUNICATED', 'IMPLEMENTED'].includes(d.status) && !docs.length) return null;

  const pick = (f: File | undefined) => {
    setError(null);
    if (!f) return;
    if (!OK_TYPE.test(f.name)) { setError('Choose a PDF, JPG or PNG file.'); return; }
    if (f.size > MAX_MB * 1024 * 1024) { setError(`File exceeds ${MAX_MB} MB`); return; }
    setFile(f);
  };
  const clear = () => { setFile(null); if (input.current) input.current.value = ''; };
  const onDrop = (e: DragEvent) => { e.preventDefault(); setDrag(false); pick(e.dataTransfer.files?.[0]); };

  const upload = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    const form = new FormData();
    form.append('file', file);
    if (signedOn) form.append('signed_on', signedOn);
    if (remarks.trim()) form.append('remarks', remarks.trim());
    try {
      const { data } = await api.post<SimulationDetail>(`/simulations/${d.id}/signed-acceptances`, form);
      onChanged(data);
      clear();
      setSignedOn(today);
      setRemarks('');
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const view = (id: number, name: string) =>
    download(`/simulations/${d.id}/signed-acceptances/${id}`, name, undefined, true).catch((e) => setError(errorMessage(e)));
  const dateOk = !signedOn || ((!earliest || signedOn >= earliest) && signedOn <= today);

  return (
    <Paper sx={{ p: 2, mb: 2 }}>
      <Stack direction="row" alignItems="center" gap={1} sx={{ mb: 1, flexWrap: 'wrap' }}>
        <Typography variant="subtitle1">Borrower-signed proposal</Typography>
        {docs.length ? <Chip size="small" color="success" label="Received" /> : <Chip size="small" color="warning" label="Pending" />}
        <Box sx={{ flexGrow: 1 }} />
        {canDownloadProposal(user, can) && (
          <Button size="small" startIcon={<PdfIcon />} onClick={() => downloadProposalPdf(d).catch((e) => setError(errorMessage(e)))}>
            Download proposal PDF
          </Button>
        )}
      </Stack>
      {canUpload && !docs.length && (
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          Upload the scan of the proposal signed by the borrower. Make sure the signature is visible on every page.
          {d.status === 'IMPLEMENTED' && ' This proposal is already implemented in the LMS; it stays flagged until the signed copy is uploaded.'}
        </Typography>
      )}
      {error && <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>{error}</Alert>}

      {canUpload && (
        <Box sx={{ mb: docs.length ? 2 : 0 }}>
          {/* Drop zone: drag a file in, or click to browse. */}
          <Box component="label" onDragOver={(e: DragEvent) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={onDrop}
            sx={{
              display: 'flex', alignItems: 'center', gap: 1.5, p: 2, mb: 2, cursor: 'pointer', borderRadius: 1,
              border: 2, borderStyle: 'dashed', borderColor: drag ? 'primary.main' : 'divider',
              bgcolor: (t) => (drag ? alpha(t.palette.primary.main, 0.06) : 'transparent'),
              '&:hover': { borderColor: 'primary.light' },
            }}>
            <input ref={input} hidden type="file" accept={ACCEPT} onChange={(e) => pick(e.target.files?.[0])} />
            {file ? (
              <>
                <FileIcon color="primary" />
                <Box sx={{ minWidth: 0, flexGrow: 1 }}>
                  <Typography variant="body2" fontWeight={600} noWrap>{file.name}</Typography>
                  <Typography variant="caption" color="text.secondary">{size(file.size)} · click to choose another file</Typography>
                </Box>
                <Tooltip title="Remove">
                  <IconButton size="small" onClick={(e) => { e.preventDefault(); clear(); }} aria-label="Remove file"><CloseIcon fontSize="small" /></IconButton>
                </Tooltip>
              </>
            ) : (
              <>
                <UploadIcon color="action" />
                <Box>
                  <Typography variant="body2"><b>Drop the signed file here</b> or <Box component="span" sx={{ color: 'primary.main', textDecoration: 'underline' }}>browse</Box></Typography>
                  <Typography variant="caption" color="text.secondary">PDF, JPG or PNG · up to {MAX_MB} MB</Typography>
                </Box>
              </>
            )}
          </Box>

          <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '220px 1fr auto' }, gap: 2, alignItems: 'start' }}>
            <DatePickerField label="Signed on" value={signedOn} onChange={setSignedOn} min={earliest} max={today}
              minReason={earliest ? `Before approval (${fmtDate(earliest)})` : undefined} maxReason="Future date"
              error={!dateOk} helperText={!dateOk ? `Between ${earliest ? fmtDate(earliest) : 'approval'} and today` : undefined} />
            <Box>
              <Typography component="label" htmlFor="signed-remarks" variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.5, fontWeight: 500 }}>
                Remarks (optional)
              </Typography>
              <TextField id="signed-remarks" size="small" fullWidth placeholder="e.g. Signed at branch in presence of RM"
                value={remarks} onChange={(e) => setRemarks(e.target.value)} />
            </Box>
            <Button variant="contained" disabled={!file || busy || !dateOk} onClick={upload} sx={{ height: 40, mt: { md: 3 } }}>
              {busy ? 'Uploading…' : 'Upload'}
            </Button>
          </Box>
        </Box>
      )}

      {docs.length > 0 && (
        <Table size="small">
          <TableHead><TableRow>
            <TableCell>File</TableCell><TableCell>Signed on</TableCell><TableCell>Uploaded by</TableCell>
            <TableCell>Uploaded at</TableCell><TableCell>Remarks</TableCell><TableCell />
          </TableRow></TableHead>
          <TableBody>
            {docs.map((x, i) => (
              <TableRow key={x.id}>
                <TableCell>
                  {x.file_name} <Typography component="span" variant="caption" color="text.secondary">({size(x.file_size)})</Typography>
                  {i === 0 && docs.length > 1 && <Chip size="small" label="Latest" sx={{ ml: 1 }} />}
                </TableCell>
                <TableCell>{x.signed_on ? fmtDate(x.signed_on) : '-'}</TableCell>
                <TableCell>{x.uploaded_by}</TableCell>
                <TableCell>{fmtDateTime(x.uploaded_at, true)}</TableCell>
                <TableCell>{x.remarks || '-'}</TableCell>
                <TableCell align="right">
                  <Button size="small" startIcon={<ViewIcon />} onClick={() => view(x.id, x.file_name)}>View</Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </Paper>
  );
}
