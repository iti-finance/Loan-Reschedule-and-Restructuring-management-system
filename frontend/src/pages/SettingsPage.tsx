import {
  Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, Paper, Stack, Tab, Table,
  TableBody, TableCell, TableHead, TableRow, Tabs, TextField, Tooltip, Typography,
} from '@mui/material';
import AddIcon from '@mui/icons-material/Add';
import EditIcon from '@mui/icons-material/EditOutlined';
import DeleteIcon from '@mui/icons-material/DeleteOutline';
import { useCallback, useEffect, useState } from 'react';
import { api, errorMessage } from '../api/client';
import type { Product, State } from '../api/types';
import BranchesPanel from '../components/BranchesPanel';
import { ErrorAlert, PageHeader } from '../components/common';

type Kind = 'products' | 'states';
type Item = Product | State;

const TEXT: Record<Kind, { one: string; info: string; usage: string }> = {
  products: {
    one: 'product',
    info: 'Products are used on loan accounts, in bulk uploads (Loan_Product) and in scheme eligibility. '
      + 'The code cannot be changed once created; the name can.',
    usage: 'Loans',
  },
  states: {
    one: 'state',
    info: 'A loan\'s state comes from its branch. Scheme eligibility picks from this list. '
      + 'States are also added automatically when a branch with a new state is created or uploaded. '
      + 'Renaming a state renames it on its branches too.',
    usage: 'Branches',
  },
};

function EditDialog({ kind, item, onClose, onSaved }: { kind: Kind; item: Item | null; onClose: () => void; onSaved: () => void }) {
  const [code, setCode] = useState(item?.code || '');
  const [name, setName] = useState(item?.name || '');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const isProduct = kind === 'products';
  const codeOk = isProduct ? /^[A-Za-z0-9_]{1,20}$/.test(code.trim()) : /^[A-Za-z0-9_]{0,10}$/.test(code.trim());
  const valid = name.trim().length >= 2 && codeOk;

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const body = isProduct
        ? (item ? { name: name.trim() } : { code: code.trim(), name: name.trim() })
        : { name: name.trim(), code: code.trim() || null };
      if (item) await api.patch(`/settings/${kind}/${item.id}`, body);
      else await api.post(`/settings/${kind}`, body);
      onSaved();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="xs">
      <DialogTitle>{item ? `Edit ${TEXT[kind].one}` : `New ${TEXT[kind].one}`}</DialogTitle>
      <DialogContent dividers>
        <ErrorAlert error={error} />
        <Stack gap={2}>
          <TextField label={isProduct ? 'Code' : 'Code (optional)'} value={code} autoFocus={!item}
            onChange={(e) => setCode(e.target.value.toUpperCase())}
            InputProps={{ readOnly: isProduct && Boolean(item) }}
            error={code !== '' && !codeOk}
            helperText={isProduct
              ? (item ? 'The product code cannot be changed' : 'Letters, digits and _ (max 20), e.g. CV')
              : 'Short code, e.g. MH (max 10)'} />
          <TextField label="Name" value={name} autoFocus={Boolean(item)} onChange={(e) => setName(e.target.value)}
            helperText={isProduct ? 'e.g. Commercial Vehicle' : 'Full state name as used on branches, e.g. Maharashtra'} />
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" onClick={save} disabled={!valid || saving}>{saving ? 'Saving…' : 'Save'}</Button>
      </DialogActions>
    </Dialog>
  );
}

function MasterPanel({ kind }: { kind: Kind }) {
  const [rows, setRows] = useState<Item[]>([]);
  const [editing, setEditing] = useState<Item | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<Item[]>(`/settings/${kind}`).then((r) => setRows(r.data)).catch((e) => setError(errorMessage(e)));
  }, [kind]);
  useEffect(() => { load(); }, [load]);

  const usage = (r: Item) => ('loan_count' in r ? r.loan_count : (r as State).branch_count) ?? 0;
  const remove = async (r: Item) => {
    if (!window.confirm(`Delete ${TEXT[kind].one} "${r.name}"?`)) return;
    setError(null);
    try {
      await api.delete(`/settings/${kind}/${r.id}`);
      load();
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  return (
    <Box>
      <Stack direction="row" alignItems="flex-start" gap={2} sx={{ mb: 2 }}>
        <Alert severity="info" sx={{ flex: 1, py: 0 }}>{TEXT[kind].info}</Alert>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => setEditing(null)} sx={{ flexShrink: 0 }}>
          New {TEXT[kind].one}
        </Button>
      </Stack>
      <ErrorAlert error={error} />
      <Paper>
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>Code</TableCell><TableCell>Name</TableCell>
              <TableCell align="right">{TEXT[kind].usage}</TableCell><TableCell align="right" width={110} />
            </TableRow>
          </TableHead>
          <TableBody>
            {rows.map((r) => (
              <TableRow key={r.id} hover>
                <TableCell>{r.code || '—'}</TableCell>
                <TableCell>{r.name}</TableCell>
                <TableCell align="right">{usage(r)}</TableCell>
                <TableCell align="right">
                  <Tooltip title="Edit"><IconButton size="small" onClick={() => setEditing(r)}><EditIcon fontSize="small" /></IconButton></Tooltip>
                  <Tooltip title={usage(r) ? `In use by ${usage(r)} ${TEXT[kind].usage.toLowerCase()}: cannot delete` : 'Delete'}>
                    <span>
                      <IconButton size="small" disabled={usage(r) > 0} onClick={() => remove(r)}><DeleteIcon fontSize="small" /></IconButton>
                    </span>
                  </Tooltip>
                </TableCell>
              </TableRow>
            ))}
            {!rows.length && (
              <TableRow><TableCell colSpan={4}>
                <Typography variant="body2" color="text.secondary" sx={{ py: 2, textAlign: 'center' }}>
                  No {kind} yet.
                </Typography>
              </TableCell></TableRow>
            )}
          </TableBody>
        </Table>
      </Paper>
      {editing !== undefined && <EditDialog kind={kind} item={editing} onClose={() => setEditing(undefined)}
        onSaved={() => { setEditing(undefined); load(); }} />}
    </Box>
  );
}

export default function SettingsPage() {
  const [tab, setTab] = useState<Kind | 'branches'>('branches');
  return (
    <Box>
      <PageHeader title="Settings" subtitle="Masters used across loans, uploads and scheme eligibility" />
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
        <Tab value="branches" label="Branches" />
        <Tab value="products" label="Products" />
        <Tab value="states" label="States" />
      </Tabs>
      {tab === 'branches' ? <BranchesPanel /> : <MasterPanel key={tab} kind={tab} />}
    </Box>
  );
}
