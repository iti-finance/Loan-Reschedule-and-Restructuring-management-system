import {
  Alert, Autocomplete, Box, Button, Chip, Collapse, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel,
  IconButton, InputAdornment, Link, ListItemIcon, ListItemText, Menu, MenuItem, Paper, Stack, Switch, Table, TableBody,
  TableCell, TableHead, TableRow, TableSortLabel, TextField, Tooltip, Typography,
} from '@mui/material';
import MoreIcon from '@mui/icons-material/MoreHoriz';
import InfoIcon from '@mui/icons-material/InfoOutlined';
import ExpandIcon from '@mui/icons-material/ExpandMore';
import CollapseIcon from '@mui/icons-material/ExpandLess';
import { Link as RouterLink } from 'react-router-dom';
import { placeName } from '../utils/format';
import AddIcon from '@mui/icons-material/Add';
import DeleteIcon from '@mui/icons-material/DeleteOutline';
import DownloadIcon from '@mui/icons-material/Download';
import EditIcon from '@mui/icons-material/EditOutlined';
import SearchIcon from '@mui/icons-material/Search';
import UploadIcon from '@mui/icons-material/UploadFile';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { api, download, errorMessage } from '../api/client';
import type { State } from '../api/types';
import { ErrorAlert } from './common';

interface BranchRow {
  id: number; code: string; name: string; state: string; region?: string | null; is_active: boolean;
  loan_count: number; user_count: number;
}

interface UploadResult {
  created: { row: number; code: string; name: string; state: string }[];
  updated: { row: number; code: string; name: string; state: string }[];
  unchanged: { row: number; code: string }[];
  skipped: { row: number; branch: string; reason: string }[];
}

const CODE_RE = /^[A-Za-z0-9_-]{1,20}$/;

function BranchDialog({ item, states, onClose, onSaved }: {
  item: BranchRow | null; states: string[]; onClose: () => void; onSaved: () => void;
}) {
  const [code, setCode] = useState(item?.code || '');
  const [name, setName] = useState(item?.name || '');
  const [state, setState] = useState(item?.state || '');
  const [region, setRegion] = useState(item?.region || '');
  const [active, setActive] = useState(item?.is_active ?? true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const codeOk = Boolean(item) || CODE_RE.test(code.trim());
  const valid = codeOk && name.trim().length >= 2 && state.trim().length >= 2;

  const save = async () => {
    setSaving(true);
    setError(null);
    const body = { name: name.trim(), state: state.trim(), region: region.trim() || null, is_active: active };
    try {
      if (item) await api.patch(`/settings/branches/${item.id}`, body);
      else await api.post('/settings/branches', { ...body, code: code.trim() });
      onSaved();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="xs">
      <DialogTitle>{item ? `Edit branch ${item.code}` : 'New branch'}</DialogTitle>
      <DialogContent dividers>
        <ErrorAlert error={error} />
        <Stack gap={2}>
          <TextField label="Branch code" value={code} autoFocus={!item} required
            onChange={(e) => setCode(e.target.value.toUpperCase())} InputProps={{ readOnly: Boolean(item) }}
            error={code !== '' && !codeOk}
            helperText={item ? 'The code cannot be changed: loans and uploads refer to it (Hub_Branch)'
              : 'Letters, digits, _ or - (max 20), e.g. PUN01. Same as Hub_Branch in loan uploads'} />
          <TextField label="Branch name" value={name} required autoFocus={Boolean(item)} onChange={(e) => setName(e.target.value)} />
          <Autocomplete freeSolo options={states} value={state} onInputChange={(_, v) => setState(v)}
            renderInput={(p) => <TextField {...p} label="State" required
              helperText="Pick from the list or type a new state (it is added to Settings > States)" />} />
          <TextField label="Region (optional)" value={region} onChange={(e) => setRegion(e.target.value)} placeholder="e.g. West" />
          {item && (
            <Box>
              <FormControlLabel control={<Switch checked={active} onChange={(e) => setActive(e.target.checked)} />}
                label={active ? 'Active' : 'Inactive'} />
              <Typography variant="caption" color="text.secondary" component="div">
                {active ? 'Offered for new loans and users.'
                  : 'Retired: keeps its existing loans and users, but no new loans or users can be assigned to it.'}
              </Typography>
            </Box>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" onClick={save} disabled={!valid || saving}>{saving ? 'Saving…' : 'Save'}</Button>
      </DialogActions>
    </Dialog>
  );
}

function UploadDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<UploadResult | null>(null);

  const template = () => download('/settings/branches/template.xlsx', 'branches_upload_template.xlsx')
    .catch((e) => setError(errorMessage(e)));
  const upload = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    const form = new FormData();
    form.append('file', file);
    try {
      const { data } = await api.post<UploadResult>('/settings/branches/upload', form);
      setResult(data);
      if (data.created.length || data.updated.length) onDone();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const changed = result ? [...result.created.map((x) => ({ ...x, what: 'Added' })), ...result.updated.map((x) => ({ ...x, what: 'Updated' }))]
    .sort((a, b) => a.row - b.row) : [];

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md">
      <DialogTitle>Upload branches</DialogTitle>
      <DialogContent dividers>
        <ErrorAlert error={error} />
        {!result ? (
          <Stack gap={2}>
            <Typography variant="body2">
              1. Download the template. It already lists your current branches, so you can edit them there and add new rows below.
              {' '}A row with a <b>new code adds a branch</b>; a row with an <b>existing code updates</b> its name, state, region and status
              {' '}(Status: Active or Inactive; blank leaves it unchanged).
              {' '}Codes cannot be renamed. Up to 2,000 rows.
            </Typography>
            <Box><Button variant="outlined" startIcon={<DownloadIcon />} onClick={template}>Download template</Button></Box>
            <Typography variant="body2">2. Fill in Branch_Code, Branch_Name, State (Region optional) and choose the file (Excel or CSV).</Typography>
            <Stack direction="row" gap={1.5} alignItems="center">
              <Button variant="outlined" component="label" startIcon={<UploadIcon />}>
                Choose file
                <input hidden type="file" accept=".xlsx,.csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
              </Button>
              <Typography variant="body2" color={file ? 'text.primary' : 'text.secondary'}>{file ? file.name : 'No file chosen'}</Typography>
            </Stack>
          </Stack>
        ) : (
          <Stack gap={2}>
            <Stack direction="row" gap={1} flexWrap="wrap">
              <Chip color="success" label={`${result.created.length} added`} />
              <Chip color="primary" variant="outlined" label={`${result.updated.length} updated`} />
              <Chip variant="outlined" label={`${result.unchanged.length} unchanged`} />
              <Chip color={result.skipped.length ? 'warning' : 'default'} variant="outlined" label={`${result.skipped.length} skipped`} />
            </Stack>
            {result.skipped.length > 0 && (
              <Box>
                <Typography variant="subtitle2" sx={{ mb: 0.5 }}>Skipped rows: fix them in the file and upload it again</Typography>
                <Table size="small">
                  <TableHead><TableRow><TableCell width={70}>Row</TableCell><TableCell>Branch</TableCell><TableCell>Reason</TableCell></TableRow></TableHead>
                  <TableBody>
                    {result.skipped.map((s) => (
                      <TableRow key={s.row}><TableCell>{s.row}</TableCell><TableCell>{s.branch}</TableCell>
                        <TableCell sx={{ color: 'warning.dark' }}>{s.reason}</TableCell></TableRow>
                    ))}
                  </TableBody>
                </Table>
              </Box>
            )}
            {changed.length > 0 && (
              <Box>
                <Typography variant="subtitle2" sx={{ mb: 0.5 }}>Added and updated</Typography>
                <Table size="small">
                  <TableHead><TableRow><TableCell width={70}>Row</TableCell><TableCell>Code</TableCell><TableCell>Name</TableCell>
                    <TableCell>State</TableCell><TableCell /></TableRow></TableHead>
                  <TableBody>
                    {changed.map((c) => (
                      <TableRow key={c.row}><TableCell>{c.row}</TableCell><TableCell>{c.code}</TableCell><TableCell>{c.name}</TableCell>
                        <TableCell>{placeName(c.state)}</TableCell>
                        <TableCell><Chip size="small" color={c.what === 'Added' ? 'success' : 'primary'} variant="outlined" label={c.what} /></TableCell></TableRow>
                    ))}
                  </TableBody>
                </Table>
              </Box>
            )}
          </Stack>
        )}
      </DialogContent>
      <DialogActions>
        {result ? (
          <>
            <Button onClick={() => { setResult(null); setFile(null); }}>Upload another file</Button>
            <Button variant="contained" onClick={onClose}>Done</Button>
          </>
        ) : (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button variant="contained" disabled={!file || busy} onClick={upload}>{busy ? 'Uploading…' : 'Upload'}</Button>
          </>
        )}
      </DialogActions>
    </Dialog>
  );
}

const BANNER_KEY = 'lrrms.branches.rulesHidden';
type SortKey = 'code' | 'name' | 'state' | 'loan_count' | 'user_count';
type StatusFilter = 'all' | 'active' | 'inactive';
const mono = { fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace', fontSize: 13, letterSpacing: 0.2 };
const CONTROL_H = 40;
// Toolbar inputs: one height and radius, and the placeholder at full contrast (it is a value, "All states", not a hint).
const field = {
  '& .MuiInputBase-root': { height: CONTROL_H, borderRadius: 1 },
  '& .MuiInputBase-input::placeholder': { color: 'text.primary', opacity: 1 },
};
const button = { height: CONTROL_H, borderRadius: 1, whiteSpace: 'nowrap', flexShrink: 0 };
const UNASSIGNED = '__unassigned__';

/** Settings > Branches: the branch master, used on loans (Hub_Branch), users and branch-limited roles. */
export default function BranchesPanel() {
  const [rows, setRows] = useState<BranchRow[]>([]);
  const [states, setStates] = useState<string[]>([]);
  const [search, setSearch] = useState('');
  const [stateFilter, setStateFilter] = useState<string | null>(null);
  const [status, setStatus] = useState<StatusFilter>('all');
  const [region, setRegion] = useState('');   // '' = all, UNASSIGNED = no region, else that region
  const [sort, setSort] = useState<{ key: SortKey; dir: 'asc' | 'desc' }>({ key: 'name', dir: 'asc' });
  const [editing, setEditing] = useState<BranchRow | null | undefined>(undefined);
  const [uploading, setUploading] = useState(false);
  const [menu, setMenu] = useState<HTMLElement | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);
  const [typed, setTyped] = useState('');
  const [deleting, setDeleting] = useState(false);
  const [rulesHidden, setRulesHidden] = useState(() => localStorage.getItem(BANNER_KEY) === '1');
  const [info, setInfo] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.get<BranchRow[]>('/settings/branches').then((r) => setRows(r.data)).catch((e) => setError(errorMessage(e)));
    api.get<State[]>('/masters/states').then((r) => setStates(r.data.map((s) => s.name))).catch(() => undefined);
  }, []);
  useEffect(() => { load(); }, [load]);

  const toggleRules = () => {
    const next = !rulesHidden;
    setRulesHidden(next);
    localStorage.setItem(BANNER_KEY, next ? '1' : '0');
  };
  const template = () => download('/settings/branches/template.xlsx', 'branches_upload_template.xlsx')
    .catch((e) => setError(errorMessage(e)));

  const branchStates = useMemo(() => [...new Set(rows.map((r) => r.state))].sort(), [rows]);
  const regions = useMemo(() => [...new Set(rows.map((r) => r.region).filter((x): x is string => Boolean(x)))].sort(), [rows]);
  const filtered = Boolean(search.trim() || stateFilter || status !== 'all' || region);
  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = rows.filter((r) => (!q || [r.code, r.name, r.state, r.region ?? ''].some((v) => v.toLowerCase().includes(q)))
      && (!stateFilter || r.state === stateFilter)
      && (status === 'all' || (status === 'active') === r.is_active)
      && (!region || (region === UNASSIGNED ? !r.region : r.region === region)));
    const k = sort.key;
    const dir = sort.dir === 'asc' ? 1 : -1;
    return [...list].sort((a, b) => dir * (typeof a[k] === 'number'
      ? (a[k] as number) - (b[k] as number)
      : String(a[k]).localeCompare(String(b[k]), undefined, { sensitivity: 'base' })));
  }, [rows, search, stateFilter, status, region, sort]);
  const sortBy = (key: SortKey) => setSort((s) => ({ key, dir: s.key === key && s.dir === 'asc' ? 'desc' : 'asc' }));
  const Head = ({ k, label, align }: { k: SortKey; label: string; align?: 'right' }) => (
    <TableCell align={align} sortDirection={sort.key === k ? sort.dir : false}>
      <TableSortLabel active={sort.key === k} direction={sort.key === k ? sort.dir : 'asc'} onClick={() => sortBy(k)}
        sx={align === 'right' ? { flexDirection: 'row-reverse', '& .MuiTableSortLabel-icon': { ml: 0, mr: 0.5 } } : undefined}>{label}</TableSortLabel>
    </TableCell>
  );

  const linked = (r: BranchRow) => [r.loan_count && `${r.loan_count} loan${r.loan_count === 1 ? '' : 's'}`,
    r.user_count && `${r.user_count} user${r.user_count === 1 ? '' : 's'}`].filter(Boolean).join(' and ');
  const remove = async (r: BranchRow) => {
    if (!window.confirm(`Delete branch "${r.name}" (${r.code})?`)) return;
    setError(null);
    try {
      await api.delete(`/settings/branches/${r.id}`);
      load();
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  // "Delete all" acts on the branches shown (all, or those matching the filters); branches in use are kept.
  const deletable = shown.filter((r) => !linked(r));
  const deleteAll = async () => {
    setDeleting(true);
    setError(null);
    setInfo(null);
    try {
      const { data } = await api.post<{ deleted: string[]; skipped: { branch: string; reason: string }[] }>(
        '/settings/branches/bulk-delete', { ids: deletable.map((r) => r.id) });
      setInfo(`${data.deleted.length} branch${data.deleted.length === 1 ? '' : 'es'} deleted.`
        + (data.skipped.length ? ` ${data.skipped.length} kept: ${data.skipped.map((s) => `${s.branch} – ${s.reason}`).join('; ')}.` : ''));
      setConfirmAll(false);
      load();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setDeleting(false);
    }
  };

  return (
    <Box>
      {/* The rules, short; hidden once read (remembered on this browser). */}
      <Box sx={{ mb: 2 }}>
        <Collapse in={!rulesHidden}>
          <Alert severity="info" sx={{ py: 0.5 }} action={<Button color="inherit" size="small" onClick={toggleRules} endIcon={<CollapseIcon fontSize="small" />}>Hide</Button>}>
            <Box component="ul" sx={{ m: 0, pl: 2.25, '& li': { mb: 0.25 } }}>
              <li>The <b>code</b> is the Hub_Branch used in loan uploads and cannot be changed later; name, state, region and status can.</li>
              <li>Loan uploads do not add branches: a loan whose Hub_Branch is not listed here is rejected. Add branches here or
                {' '}<Link component="button" type="button" onClick={template} sx={{ verticalAlign: 'baseline' }}>download the template</Link> and upload it.</li>
              <li>Branches with loans or users cannot be deleted: set them <b>Inactive</b> to retire them (no new loans or users).</li>
            </Box>
          </Alert>
        </Collapse>
        {rulesHidden && (
          <Button size="small" onClick={toggleRules} startIcon={<InfoIcon fontSize="small" />} endIcon={<ExpandIcon fontSize="small" />}
            sx={{ color: 'text.secondary', px: 1, ml: -1 }}>
            Show branch rules
          </Button>
        )}
      </Box>
      <ErrorAlert error={error} />
      {info && <Alert severity="success" sx={{ mb: 2 }} onClose={() => setInfo(null)}>{info}</Alert>}

      {/* One row: filters on the left (they shrink), actions on the right (they never wrap below). */}
      <Stack direction="row" alignItems="center" gap={1.5} sx={{ mb: 1.5, flexWrap: { xs: 'wrap', lg: 'nowrap' } }}>
        <Stack direction="row" alignItems="center" gap={1.5} sx={{ flex: 1, minWidth: 0, flexWrap: { xs: 'wrap', lg: 'nowrap' } }}>
          <TextField size="small" placeholder="Search code, name, state or region" value={search} onChange={(e) => setSearch(e.target.value)}
            sx={{ ...field, flex: '1 1 220px', minWidth: 180, maxWidth: 320, '& .MuiInputBase-input::placeholder': { opacity: 0.6 } }}
            InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> }} />
          {branchStates.length > 1 && (  // with every branch in one state, a state filter has nothing to choose
            <Autocomplete size="small" options={branchStates} value={stateFilter} onChange={(_, v) => setStateFilter(v)}
              getOptionLabel={(s) => placeName(s)} sx={{ ...field, width: 170, flexShrink: 0 }}
              renderInput={(p) => <TextField {...p} placeholder="All states" />} />
          )}
          <TextField size="small" select value={status} onChange={(e) => setStatus(e.target.value as StatusFilter)} sx={{ ...field, width: 140, flexShrink: 0 }}>
            <MenuItem value="all">All statuses</MenuItem>
            <MenuItem value="active">Active</MenuItem>
            <MenuItem value="inactive">Inactive</MenuItem>
          </TextField>
          <TextField size="small" select value={region} onChange={(e) => setRegion(e.target.value)} sx={{ ...field, width: 160, flexShrink: 0 }}
            SelectProps={{ displayEmpty: true }}>
            <MenuItem value="">All regions</MenuItem>
            <MenuItem value={UNASSIGNED}>Unassigned region</MenuItem>
            {regions.map((r) => <MenuItem key={r} value={r}>{placeName(r)}</MenuItem>)}
          </TextField>
          <Typography variant="body2" color="text.secondary" noWrap sx={{ flexShrink: 0 }}>
            {filtered ? `${shown.length} of ${rows.length}` : `${rows.length} branches`}
          </Typography>
        </Stack>
        <Button variant="outlined" startIcon={<UploadIcon />} onClick={() => setUploading(true)} sx={button}>Upload branches</Button>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => setEditing(null)} sx={button}>New branch</Button>
        <Tooltip title="More actions">
          <IconButton onClick={(e) => setMenu(e.currentTarget)} aria-label="More actions"
            sx={{ ...button, width: CONTROL_H, border: 1, borderColor: 'divider' }}><MoreIcon /></IconButton>
        </Tooltip>
        <Menu anchorEl={menu} open={Boolean(menu)} onClose={() => setMenu(null)}
          anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }} transformOrigin={{ vertical: 'top', horizontal: 'right' }}>
          <MenuItem onClick={() => { setMenu(null); template(); }}>
            <ListItemIcon><DownloadIcon fontSize="small" /></ListItemIcon>
            <ListItemText primary="Download branches (Excel)" secondary="Also the upload template" />
          </MenuItem>
          <Tooltip placement="left" title={deletable.length ? '' : 'Disabled: every branch shown has loans or users. Set them Inactive instead.'}>
            <span>
              <MenuItem disabled={!deletable.length} onClick={() => { setMenu(null); setTyped(''); setConfirmAll(true); }} sx={{ color: 'error.main' }}>
                <ListItemIcon><DeleteIcon fontSize="small" color="error" /></ListItemIcon>
                <ListItemText primary={filtered ? 'Delete all shown…' : 'Delete all…'}
                  secondary={`${deletable.length} without loans or users`} />
              </MenuItem>
            </span>
          </Tooltip>
        </Menu>
      </Stack>

      <Paper>
        <Table size="small">
          <TableHead>
            <TableRow>
              <Head k="code" label="Code" /><Head k="name" label="Name" /><Head k="state" label="State" />
              <TableCell>Region</TableCell><TableCell>Status</TableCell>
              <Head k="loan_count" label="Loans" align="right" /><Head k="user_count" label="Users" align="right" />
              <TableCell align="right" width={100} />
            </TableRow>
          </TableHead>
          <TableBody>
            {shown.map((r) => (
              <TableRow key={r.id} hover sx={r.is_active ? undefined : { '& td': { color: 'text.secondary' } }}>
                <TableCell sx={mono}>{r.code}</TableCell>
                <TableCell>{placeName(r.name)}</TableCell>
                <TableCell>{placeName(r.state)}</TableCell>
                <TableCell>{r.region ? placeName(r.region) : (
                  <Tooltip title="Set the region">
                    <Link component="button" type="button" variant="body2" color="text.disabled" underline="hover" onClick={() => setEditing(r)}>Unassigned</Link>
                  </Tooltip>
                )}</TableCell>
                <TableCell>
                  {r.is_active ? <Chip size="small" color="success" variant="outlined" label="Active" />
                    : <Tooltip title="No new loans or users can be assigned to this branch"><Chip size="small" variant="outlined" label="Inactive" /></Tooltip>}
                </TableCell>
                <TableCell align="right">
                  {r.loan_count
                    ? <Tooltip title="Open these loans"><Link component={RouterLink} to={`/loans?branch=${r.id}`} underline="hover">{r.loan_count}</Link></Tooltip>
                    : 0}
                </TableCell>
                <TableCell align="right">
                  {r.user_count
                    ? <Tooltip title="Open these users"><Link component={RouterLink} to={`/users?branch=${r.id}`} underline="hover">{r.user_count}</Link></Tooltip>
                    : 0}
                </TableCell>
                <TableCell align="right">
                  <Tooltip title="Edit"><IconButton size="small" onClick={() => setEditing(r)}><EditIcon fontSize="small" /></IconButton></Tooltip>
                  <Tooltip title={linked(r) ? `Cannot delete: ${linked(r)} linked. Set it Inactive to retire it.` : 'Delete'}>
                    <span>
                      <IconButton size="small" disabled={Boolean(linked(r))} onClick={() => remove(r)}><DeleteIcon fontSize="small" /></IconButton>
                    </span>
                  </Tooltip>
                </TableCell>
              </TableRow>
            ))}
            {!shown.length && (
              <TableRow><TableCell colSpan={8}>
                <Typography variant="body2" color="text.secondary" sx={{ py: 2, textAlign: 'center' }}>
                  {rows.length ? 'No branch matches the filters.' : 'No branches yet. Add one, or upload them from Excel.'}
                </Typography>
              </TableCell></TableRow>
            )}
          </TableBody>
        </Table>
      </Paper>

      {editing !== undefined && <BranchDialog item={editing} states={states} onClose={() => setEditing(undefined)}
        onSaved={() => { setEditing(undefined); load(); }} />}
      {uploading && <UploadDialog onClose={() => setUploading(false)} onDone={load} />}
      {confirmAll && (
        <Dialog open onClose={() => !deleting && setConfirmAll(false)} fullWidth maxWidth="sm">
          <DialogTitle>Delete {deletable.length} branch{deletable.length === 1 ? '' : 'es'}?</DialogTitle>
          <DialogContent dividers>
            <Typography variant="body2" sx={{ mb: 1.5 }}>
              {filtered ? 'Every branch matching the current filters' : 'Every branch'} that has no loans or users will be deleted.
              {' '}They disappear from all lists; uploading the branch list again brings them back.
            </Typography>
            {shown.length > deletable.length && (
              <Alert severity="info" sx={{ mb: 1.5 }}>
                {shown.length - deletable.length} branch{shown.length - deletable.length === 1 ? ' has' : 'es have'} loans or users and will be kept.
              </Alert>
            )}
            <Typography variant="caption" color="text.secondary" component="div" sx={{ mb: 2, ...mono }}>
              {deletable.slice(0, 30).map((r) => r.code).join(', ')}{deletable.length > 30 ? ` and ${deletable.length - 30} more` : ''}
            </Typography>
            <TextField size="small" fullWidth autoFocus label="Type DELETE to confirm" value={typed} onChange={(e) => setTyped(e.target.value)} />
          </DialogContent>
          <DialogActions>
            <Button onClick={() => setConfirmAll(false)} disabled={deleting}>Cancel</Button>
            <Button variant="contained" color="error" onClick={deleteAll} disabled={deleting || typed.trim() !== 'DELETE'}>
              {deleting ? 'Deleting…' : `Delete ${deletable.length}`}
            </Button>
          </DialogActions>
        </Dialog>
      )}
    </Box>
  );
}
