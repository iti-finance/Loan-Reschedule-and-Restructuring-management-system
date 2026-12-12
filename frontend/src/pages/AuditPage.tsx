import DownloadIcon from '@mui/icons-material/FileDownloadOutlined';
import ExpandLessIcon from '@mui/icons-material/ExpandLess';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import {
  Autocomplete, Box, Button, Chip, Collapse, Link, MenuItem, Paper, Stack, Table, TableBody, TableCell, TableContainer,
  TableHead, TablePagination, TableRow, TextField, Tooltip, Typography,
} from '@mui/material';
import { Fragment, useEffect, useMemo, useState } from 'react';
import { Link as RouterLink } from 'react-router-dom';
import { api, download, errorMessage } from '../api/client';
import type { Branch } from '../api/types';
import { ErrorAlert, PageHeader } from '../components/common';
import { fmtDateTime, placeName } from '../utils/format';

interface Row {
  id: number; at: string; user: string | null; action: string; entity_type: string | null; entity_id: string | null;
  entity_label: string | null; old: unknown; new: unknown; ip: string | null;
}
interface Facets { actions: string[]; entity_types: string[]; users: { username: string; full_name: string }[] }

type Period = 'any' | 'today' | '7d' | '30d' | 'custom';
const PERIODS: { value: Period; label: string }[] = [
  { value: 'any', label: 'Any time' }, { value: 'today', label: 'Today' }, { value: '7d', label: 'Last 7 days' },
  { value: '30d', label: 'Last 30 days' }, { value: 'custom', label: 'Custom range' },
];

const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const fromInput = (s: string) => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };

/** The period as [since, until) instants. Days are the user's local days, sent with their UTC offset baked in. */
function periodBounds(p: Period, from: string, to: string): { since?: string; until?: string } {
  const today = startOfDay(new Date());
  const iso = (d?: Date) => d?.toISOString();
  if (p === 'today') return { since: iso(today) };
  if (p === '7d') return { since: iso(addDays(today, -6)) };
  if (p === '30d') return { since: iso(addDays(today, -29)) };
  if (p === 'custom') return { since: from ? iso(fromInput(from)) : undefined, until: to ? iso(addDays(fromInput(to), 1)) : undefined };
  return {};
}

const words = (s: string) => s.toLowerCase().replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase());

/** Colour of an action's badge by category: sign-in grey, failures red, removals ochre, workflow teal, data changes blue. */
function actionTone(a: string): { color: 'default' | 'error' | 'warning' | 'success' | 'info' | 'primary'; variant: 'filled' | 'outlined' } {
  if (/FAILED|LOCKED/.test(a)) return { color: 'error', variant: 'filled' };
  if (/^(LOGIN|LOGOUT|PASSWORD)/.test(a)) return { color: 'default', variant: 'outlined' };
  if (/DELETED|REJECT|CLEARED|RETURN/.test(a)) return { color: 'warning', variant: 'outlined' };
  if (/^(WORKFLOW|PROPOSAL|SIGNED|SIMULATION|BATCH|ACCESS_APPROVED)/.test(a)) return { color: 'success', variant: 'outlined' };
  if (/EXPORTED|VIEWED/.test(a)) return { color: 'default', variant: 'outlined' };
  return { color: 'info', variant: 'outlined' };
}

const FIELD_LABELS: Record<string, string> = {
  branch_id: 'Home branch', additional_branch_ids: 'Additional branches', is_active: 'Active', role: 'Role',
  full_name: 'Full name', password_reset: 'Password reset',
};
const fieldLabel = (k: string) => FIELD_LABELS[k] ?? k.replace(/_/g, ' ');

type Change = { key: string; from?: unknown; to?: unknown; kind: 'changed' | 'set' | 'removed' };

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Only the fields that differ; for a creation or deletion, the values recorded. `null` = old and new are identical. */
function changes(old: unknown, nw: unknown): Change[] | null {
  const o = isObj(old) ? old : null, n = isObj(nw) ? nw : null;
  const skip = (k: string, v: unknown) => k === 'password_reset' && !v;
  if (o && n) {
    const keys = [...new Set([...Object.keys(o), ...Object.keys(n)])];
    const out = keys.filter((k) => !same(o[k], n[k]) && !skip(k, n[k])).map((k) => ({ key: k, from: o[k], to: n[k], kind: 'changed' as const }));
    return out.length ? out : null;
  }
  if (n) return Object.entries(n).filter(([k, v]) => !skip(k, v)).map(([k, v]) => ({ key: k, to: v, kind: 'set' as const }));
  if (o) return Object.entries(o).map(([k, v]) => ({ key: k, from: v, kind: 'removed' as const }));
  return [];
}

function ValueText({ k, v, branches }: { k: string; v: unknown; branches: Map<number, string> }) {
  const branch = (id: unknown) => (typeof id === 'number' ? branches.get(id) ?? `#${id}` : String(id));
  let text: string;
  if (v === null || v === undefined || v === '' || (Array.isArray(v) && !v.length)) {
    text = k === 'branch_id' ? 'Head office' : '—';
  } else if (k === 'branch_id' || k.endsWith('branch_ids')) {
    text = Array.isArray(v) ? v.map(branch).join(', ') : branch(v);
  } else if (typeof v === 'boolean') {
    text = v ? 'true' : 'false';
  } else if (typeof v === 'object') {
    text = JSON.stringify(v);
  } else {
    text = String(v);
  }
  return <Box component="span" sx={{ fontWeight: 500, wordBreak: 'break-word' }}>{text}</Box>;
}

const MAX_LINES = 4;

function ChangeCell({ row, branches, open, onToggle }: { row: Row; branches: Map<number, string>; open: boolean; onToggle: () => void }) {
  const list = changes(row.old, row.new);
  const hasRaw = row.old != null || row.new != null;
  if (list && !list.length && !hasRaw) return <Typography variant="body2" color="text.disabled">—</Typography>;
  const shown = list ? list.slice(0, open ? list.length : MAX_LINES) : [];
  return (
    <Box sx={{ fontSize: 13, lineHeight: 1.55 }}>
      {list === null && <Typography variant="body2" color="text.secondary" fontStyle="italic">No field changes</Typography>}
      {shown.map((c) => (
        <Box key={c.key}>
          <Box component="span" sx={{ color: 'text.secondary' }}>{fieldLabel(c.key)}: </Box>
          {c.kind === 'changed' && <><ValueText k={c.key} v={c.from} branches={branches} /><Box component="span" sx={{ color: 'text.secondary', mx: 0.5 }}>→</Box><ValueText k={c.key} v={c.to} branches={branches} /></>}
          {c.kind === 'set' && <ValueText k={c.key} v={c.to} branches={branches} />}
          {c.kind === 'removed' && <Box component="span" sx={{ textDecoration: 'line-through', color: 'text.secondary' }}><ValueText k={c.key} v={c.from} branches={branches} /></Box>}
        </Box>
      ))}
      {hasRaw && (
        <Link component="button" type="button" variant="caption" underline="hover" onClick={onToggle}
          sx={{ display: 'inline-flex', alignItems: 'center', mt: 0.25 }}>
          {open ? <ExpandLessIcon sx={{ fontSize: 16 }} /> : <ExpandMoreIcon sx={{ fontSize: 16 }} />}
          {open ? 'Hide raw JSON' : list && list.length > MAX_LINES ? `${list.length - MAX_LINES} more · raw JSON` : 'View raw JSON'}
        </Link>
      )}
    </Box>
  );
}

function entityHref(r: Row): string | null {
  if (!r.entity_id) return null;
  if (r.entity_type === 'simulation') return `/simulations/${r.entity_id}`;
  if (r.entity_type === 'loan_account') return `/loans/${r.entity_id}`;
  if (r.entity_type === 'simulation_batch') return `/bulk-simulations/${r.entity_id}`;
  return null;
}

function EntityCell({ r }: { r: Row }) {
  if (!r.entity_type) return <Typography variant="body2" color="text.disabled">—</Typography>;
  const href = entityHref(r);
  const name = r.entity_label;
  return (
    <Box>
      {name && (href
        ? <Link component={RouterLink} to={href} underline="hover" variant="body2" fontWeight={500}>{name}</Link>
        : <Typography variant="body2" fontWeight={500}>{name}</Typography>)}
      <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
        {words(r.entity_type)}{r.entity_id ? <> · <Box component="span" sx={{ fontFamily: 'monospace' }}>#{r.entity_id}</Box></> : null}
        {!name && href && <> · <Link component={RouterLink} to={href} underline="hover">open</Link></>}
      </Typography>
    </Box>
  );
}

export default function AuditPage() {
  const [rows, setRows] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(50);
  const [actions, setActions] = useState<string[]>([]);
  const [entity, setEntity] = useState('');
  const [users, setUsers] = useState<string[]>([]);
  const [period, setPeriod] = useState<Period>('any');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [entityId, setEntityId] = useState('');
  const [facets, setFacets] = useState<Facets>({ actions: [], entity_types: [], users: [] });
  const [branches, setBranches] = useState<Map<number, string>>(new Map());
  const [open, setOpen] = useState<Set<number>>(new Set());
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.get<Facets>('/audit-logs/facets').then((r) => setFacets(r.data)).catch((e) => setError(errorMessage(e)));
    api.get<Branch[]>('/masters/branches').then((r) => setBranches(new Map(r.data.map((b) => [b.id, placeName(b.name)])))).catch(() => undefined);
  }, []);

  const names = useMemo(() => new Map(facets.users.map((u) => [u.username, u.full_name])), [facets.users]);

  const params = useMemo(() => ({
    action: actions.join(',') || undefined, entity_type: entity || undefined, user: users.join(',') || undefined,
    entity_id: entityId.trim() || undefined, ...periodBounds(period, from, to),
  }), [actions, entity, users, entityId, period, from, to]);

  useEffect(() => {
    const t = setTimeout(() => {
      setLoading(true);
      api.get('/audit-logs', { params: { page: page + 1, page_size: pageSize, ...params } })
        .then((r) => { setRows(r.data.items); setTotal(r.data.total); setError(null); setOpen(new Set()); })
        .catch((e) => setError(errorMessage(e)))
        .finally(() => setLoading(false));
    }, 300);
    return () => clearTimeout(t);
  }, [page, pageSize, params]);

  const filtered = Boolean(actions.length || entity || users.length || entityId || period !== 'any');
  const reset = () => { setActions([]); setEntity(''); setUsers([]); setEntityId(''); setPeriod('any'); setFrom(''); setTo(''); setPage(0); };
  const change = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPage(0); };
  const toggle = (id: number) => setOpen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  const exportCsv = async () => {
    setExporting(true);
    try { await download('/audit-logs/export.csv', 'audit_trail.csv', params); } catch (e) { setError(errorMessage(e)); } finally { setExporting(false); }
  };

  return (
    <Box>
      <PageHeader title="Audit trail" subtitle="Append-only record of sign-ins, data changes, calculations and approvals"
        actions={
          <Tooltip title={total > 100000 ? 'Exports the newest 100,000 matching entries' : 'Exports every entry matching the filters'}>
            <span>
              <Button variant="contained" startIcon={<DownloadIcon />} onClick={exportCsv} disabled={exporting || !total}>
                {exporting ? 'Exporting…' : 'Export CSV'}
              </Button>
            </span>
          </Tooltip>
        } />
      <ErrorAlert error={error} />
      <Paper sx={{ p: 1.5, mb: 2 }}>
        <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" alignItems="center">
          <Autocomplete multiple size="small" options={facets.actions} value={actions} onChange={(_, v) => change(setActions)(v)}
            getOptionLabel={words} limitTags={2} disableCloseOnSelect sx={{ flex: '2 1 260px', minWidth: 220 }}
            renderTags={(v, getTagProps) => v.map((a, i) => <Chip {...getTagProps({ index: i })} key={a} size="small" label={words(a)} />)}
            renderInput={(p) => <TextField {...p} label="Action" placeholder={actions.length ? '' : 'All actions'} />} />
          <TextField select size="small" label="Entity type" value={entity} onChange={(e) => change(setEntity)(e.target.value)}
            sx={{ flex: '1 1 160px', minWidth: 150, maxWidth: 220 }} SelectProps={{ displayEmpty: true }} InputLabelProps={{ shrink: true }}>
            <MenuItem value="">All types</MenuItem>
            {facets.entity_types.map((t) => <MenuItem key={t} value={t}>{words(t)}</MenuItem>)}
          </TextField>
          <Autocomplete multiple size="small" options={facets.users.map((u) => u.username)} value={users}
            onChange={(_, v) => change(setUsers)(v)} limitTags={1} disableCloseOnSelect sx={{ flex: '1 1 200px', minWidth: 180, maxWidth: 280 }}
            getOptionLabel={(u) => names.get(u) ?? u}
            renderOption={(p, u) => <li {...p} key={u}><Box><Typography variant="body2">{names.get(u) ?? u}</Typography><Typography variant="caption" color="text.secondary">@{u}</Typography></Box></li>}
            renderTags={(v, getTagProps) => v.map((u, i) => <Chip {...getTagProps({ index: i })} key={u} size="small" label={names.get(u) ?? u} />)}
            renderInput={(p) => <TextField {...p} label="User" placeholder={users.length ? '' : 'All users'} />} />
          <TextField select size="small" label="Date" value={period} onChange={(e) => change(setPeriod)(e.target.value as Period)}
            sx={{ flex: '0 1 150px', minWidth: 140 }}>
            {PERIODS.map((p) => <MenuItem key={p.value} value={p.value}>{p.label}</MenuItem>)}
          </TextField>
          {period === 'custom' && (
            <>
              <TextField type="date" size="small" label="From" value={from} onChange={(e) => change(setFrom)(e.target.value)}
                InputLabelProps={{ shrink: true }} inputProps={{ max: to || undefined }} sx={{ width: 150 }} />
              <TextField type="date" size="small" label="To" value={to} onChange={(e) => change(setTo)(e.target.value)}
                InputLabelProps={{ shrink: true }} inputProps={{ min: from || undefined }} sx={{ width: 150 }} />
            </>
          )}
          <TextField size="small" label="Entity ID" value={entityId} placeholder="e.g. 128"
            onChange={(e) => change(setEntityId)(e.target.value.replace(/[^\d#]/g, ''))} sx={{ width: 120 }} />
          {filtered && <Button size="small" onClick={reset}>Reset</Button>}
          <Typography variant="body2" color="text.secondary" sx={{ ml: 'auto', whiteSpace: 'nowrap' }}>
            {loading ? 'Loading…' : `${total.toLocaleString('en-IN')} ${total === 1 ? 'entry' : 'entries'}`}
          </Typography>
        </Stack>
      </Paper>
      <Paper>
        <TableContainer>
          <Table size="small" sx={{ '& td': { verticalAlign: 'top', py: 1 } }}>
            <TableHead>
              <TableRow>
                <TableCell sx={{ width: 150 }}>When</TableCell><TableCell sx={{ width: 170 }}>User</TableCell>
                <TableCell sx={{ width: 190 }}>Action</TableCell><TableCell sx={{ width: 200 }}>Entity</TableCell>
                <TableCell>Change</TableCell><TableCell sx={{ width: 120 }}>IP address</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.map((r) => {
                const tone = actionTone(r.action);
                const isOpen = open.has(r.id);
                return (
                  <Fragment key={r.id}>
                    <TableRow hover sx={isOpen ? { '& td': { borderBottom: 0 } } : undefined}>
                      <TableCell sx={{ whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>{fmtDateTime(r.at, true)}</TableCell>
                      <TableCell>
                        {r.user ? (
                          <>
                            <Typography variant="body2">{names.get(r.user) ?? r.user}</Typography>
                            {names.has(r.user) && <Typography variant="caption" color="text.secondary">@{r.user}</Typography>}
                          </>
                        ) : <Typography variant="body2" color="text.disabled">System</Typography>}
                      </TableCell>
                      <TableCell>
                        <Tooltip title={r.action}>
                          <Chip size="small" label={words(r.action)} color={tone.color} variant={tone.variant}
                            onClick={() => { if (!actions.includes(r.action)) change(setActions)([...actions, r.action]); }} />
                        </Tooltip>
                      </TableCell>
                      <TableCell><EntityCell r={r} /></TableCell>
                      <TableCell><ChangeCell row={r} branches={branches} open={isOpen} onToggle={() => toggle(r.id)} /></TableCell>
                      <TableCell sx={{ fontFamily: 'monospace', fontSize: 12, color: r.ip ? 'text.primary' : 'text.disabled' }}>{r.ip || '—'}</TableCell>
                    </TableRow>
                    {(r.old != null || r.new != null) && (
                      <TableRow>
                        <TableCell colSpan={6} sx={{ py: 0, ...(isOpen ? {} : { borderBottom: 0 }) }}>
                          <Collapse in={isOpen} unmountOnExit>
                            <Box sx={{ display: 'grid', gridTemplateColumns: { md: '1fr 1fr' }, gap: 1.5, pb: 1.5 }}>
                              {(['old', 'new'] as const).map((k) => (
                                <Box key={k}>
                                  <Typography variant="caption" color="text.secondary">{k === 'old' ? 'Before' : 'After'}</Typography>
                                  <Box component="pre" sx={{ m: 0, p: 1, bgcolor: 'action.hover', borderRadius: 1, fontSize: 11.5, overflowX: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
                                    {r[k] == null ? '—' : JSON.stringify(r[k], null, 2)}
                                  </Box>
                                </Box>
                              ))}
                            </Box>
                          </Collapse>
                        </TableCell>
                      </TableRow>
                    )}
                  </Fragment>
                );
              })}
              {!rows.length && !loading && (
                <TableRow><TableCell colSpan={6} sx={{ textAlign: 'center', py: 4, color: 'text.secondary' }}>
                  {filtered ? 'No entries match these filters.' : 'No audit entries yet.'}
                </TableCell></TableRow>
              )}
            </TableBody>
          </Table>
        </TableContainer>
        <TablePagination component="div" count={total} page={page} rowsPerPage={pageSize} rowsPerPageOptions={[25, 50, 100]}
          onPageChange={(_, p) => setPage(p)} onRowsPerPageChange={(e) => { setPageSize(Number(e.target.value)); setPage(0); }} />
      </Paper>
    </Box>
  );
}
