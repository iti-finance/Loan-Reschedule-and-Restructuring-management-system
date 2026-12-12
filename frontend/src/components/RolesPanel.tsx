import {
  Alert, Box, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, IconButton,
  InputAdornment, ListItemIcon, Menu, MenuItem, Paper, Stack, Switch, Table, TableBody, TableCell, TableHead, TableRow,
  TextField, Tooltip, Typography,
} from '@mui/material';
import { visuallyHidden } from '@mui/utils';
import AddIcon from '@mui/icons-material/AddModerator';
import CloseIcon from '@mui/icons-material/Close';
import LockIcon from '@mui/icons-material/LockOutlined';
import MoreIcon from '@mui/icons-material/MoreHoriz';
import EditIcon from '@mui/icons-material/EditOutlined';
import CopyIcon from '@mui/icons-material/ContentCopyOutlined';
import { useState } from 'react';
import { api, errorMessage } from '../api/client';
import type { Permission, RoleDetail } from '../api/types';
import { ErrorAlert } from './common';

const AREAS: Record<string, string> = {
  dashboard: 'Dashboard', loan: 'Loans', simulation: 'Simulations', workflow: 'Approval workflow',
  proposal: 'Borrower proposals', report: 'Reports & MIS', scheme: 'Schemes & configuration',
  user: 'Users, roles & masters', audit: 'Audit trail',
};
const area = (code: string) => code.split(':')[0];

function groupPermissions(perms: Permission[]): [string, Permission[]][] {
  const groups = new Map<string, Permission[]>();
  for (const p of perms) groups.set(area(p.code), [...(groups.get(area(p.code)) || []), p]);
  const order = Object.keys(AREAS);
  return [...groups.entries()].sort(([a], [b]) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99));
}

function RoleDialog({ role, template, permissions, onClose, onSaved }: {
  role: RoleDetail | null;
  /** "Duplicate": a new role that starts from this one's scope and permissions. */
  template?: RoleDetail;
  permissions: Permission[]; onClose: () => void; onSaved: () => void;
}) {
  const locked = Boolean(role?.is_system);
  const start = role ?? template;
  const [code, setCode] = useState(role?.code || '');
  const [name, setName] = useState(role?.name || (template ? `${template.name} (copy)` : ''));
  const [description, setDescription] = useState(start?.description || '');
  const [branchRestricted, setBranchRestricted] = useState(Boolean(start?.branch_restricted));
  const [selected, setSelected] = useState<Set<string>>(new Set(start?.permissions || []));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Head-office-only permissions (e.g. the proposal PDF) cannot be given to a role limited to branches.
  const hoOnly = new Set(permissions.filter((p) => p.head_office_only).map((p) => p.code));
  const blocked = (c: string) => branchRestricted && hoOnly.has(c);
  const toggle = (codes: string[], on: boolean) => {
    const next = new Set(selected);
    codes.filter((c) => !blocked(c)).forEach((c) => (on ? next.add(c) : next.delete(c)));
    setSelected(next);
  };
  const restrict = (on: boolean) => {
    setBranchRestricted(on);
    if (on) setSelected(new Set([...selected].filter((c) => !hoOnly.has(c))));
  };

  const save = async () => {
    setError(null);
    setSaving(true);
    try {
      if (role) {
        await api.patch(`/roles/${role.id}`, locked
          ? { name, description }
          : { name, description, branch_restricted: branchRestricted, permissions: [...selected].filter((c) => !blocked(c)) });
      } else {
        await api.post('/roles', { code, name, description, branch_restricted: branchRestricted, permissions: [...selected].filter((c) => !blocked(c)) });
      }
      onSaved();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!role || !window.confirm(`Delete role "${role.name}"? This cannot be undone.`)) return;
    setError(null);
    try {
      await api.delete(`/roles/${role.id}`);
      onSaved();
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  // built-in workflow roles and roles still assigned to users cannot be deleted (the server refuses both)
  const deleteBlock = role?.built_in ? `${role.name} is a built-in workflow role: it cannot be deleted`
    : role?.user_count ? `Assigned to ${role.user_count} user${role.user_count === 1 ? '' : 's'}: move them to another role first` : '';
  const available = permissions.map((p) => p.code).filter((c) => !blocked(c));

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md">
      <DialogTitle sx={{ pr: 6 }}>
        {role ? `Edit role: ${role.name}` : template ? `New role from ${template.name}` : 'New role'}
        <IconButton aria-label="Close" onClick={onClose} sx={{ position: 'absolute', right: 10, top: 10, color: 'text.secondary' }}>
          <CloseIcon fontSize="small" />
        </IconButton>
      </DialogTitle>
      <DialogContent dividers>
        <ErrorAlert error={error} />
        {locked && <Alert severity="info" sx={{ mb: 2 }}>The Admin role always has every permission, so its access cannot be reduced. You can change its name and description.</Alert>}
        <Stack gap={2}>
          <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { md: '1fr 2fr' } }}>
            {role ? (
              // fixed once created: shown disabled with a lock, so it does not look editable
              <TextField label="Role code" value={code} disabled helperText="Cannot be changed"
                InputProps={{ endAdornment: <InputAdornment position="end"><LockIcon fontSize="small" /></InputAdornment> }} />
            ) : (
              <TextField label="Role code" value={code} onChange={(e) => setCode(e.target.value.toUpperCase())}
                helperText="Letters, digits and _ (e.g. BRANCH_HEAD)" />
            )}
            <TextField label="Role name" value={name} onChange={(e) => setName(e.target.value)} />
          </Box>
          <TextField label="Description" value={description} onChange={(e) => setDescription(e.target.value)}
            placeholder="One line on what this role does" />
          <FormControlLabel disabled={locked}
            control={<Switch checked={branchRestricted} onChange={(e) => restrict(e.target.checked)} />}
            label={<Typography variant="body2"><b>Data scope: own branches only.</b> Users see and work on the loans, proposals and reports
              of their home and additional branches. <i>Head office only</i> permissions are then not available.
              Off = all branches (head office).</Typography>} />
          <Stack direction="row" alignItems="center" gap={1} sx={{ mt: 1 }}>
            <Typography variant="subtitle2">Permissions ({locked ? permissions.length : selected.size} of {permissions.length})</Typography>
            {!locked && <>
              <Button size="small" onClick={() => toggle(available, true)}>Select all</Button>
              <Button size="small" onClick={() => setSelected(new Set())}>Clear all</Button>
            </>}
          </Stack>
          <Box sx={{ display: 'grid', gap: 1.5, gridTemplateColumns: { md: '1fr 1fr' } }}>
            {groupPermissions(permissions).map(([key, perms]) => {
              const codes = perms.map((p) => p.code).filter((c) => !blocked(c));
              const count = locked ? codes.length : codes.filter((c) => selected.has(c)).length;
              return (
                <Paper key={key} variant="outlined" sx={{ p: 1.5 }}>
                  <FormControlLabel disabled={locked || codes.length === 0} sx={{ fontWeight: 600 }}
                    control={<Checkbox checked={codes.length > 0 && count === codes.length} indeterminate={count > 0 && count < codes.length}
                      onChange={(e) => toggle(codes, e.target.checked)} />}
                    label={<Typography fontWeight={600}>{AREAS[key] || key}</Typography>} />
                  <Stack sx={{ pl: 3 }}>
                    {perms.map((p) => (
                      <FormControlLabel key={p.code} disabled={locked || blocked(p.code)}
                        control={<Checkbox size="small" checked={locked || (!blocked(p.code) && selected.has(p.code))} onChange={(e) => toggle([p.code], e.target.checked)} />}
                        label={<Typography variant="body2">{p.description}{' '}
                          <Typography component="span" sx={{ fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 11, color: 'text.disabled' }}>{p.code}</Typography>
                          {p.head_office_only && <Chip size="small" variant="outlined" label="Head office only" sx={{ ml: 0.75, height: 20, fontSize: 11 }} />}
                          {blocked(p.code) && <Typography component="span" variant="caption" color="text.secondary" sx={{ display: 'block' }}>Not available: this role is limited to branches</Typography>}
                        </Typography>} />
                    ))}
                  </Stack>
                </Paper>
              );
            })}
          </Box>
        </Stack>
      </DialogContent>
      <DialogActions>
        {role && !locked && (
          <Tooltip title={deleteBlock}>
            <span style={{ marginRight: 'auto' }}>
              <Button color="error" onClick={remove} disabled={Boolean(deleteBlock)}>Delete role</Button>
            </span>
          </Tooltip>
        )}
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" onClick={save} disabled={saving}>Save</Button>
      </DialogActions>
    </Dialog>
  );
}

export default function RolesPanel({ roles, permissions, onChanged }: {
  roles: RoleDetail[]; permissions: Permission[]; onChanged: () => void;
}) {
  const [editing, setEditing] = useState<RoleDetail | null | undefined>(undefined);
  const [template, setTemplate] = useState<RoleDetail | undefined>(undefined);
  const [menu, setMenu] = useState<{ anchor: HTMLElement; role: RoleDetail } | null>(null);
  const close = () => { setEditing(undefined); setTemplate(undefined); };
  return (
    <Box>
      <Box sx={{ display: 'flex', alignItems: 'center', mb: 2 }}>
        <Typography variant="body2" color="text.secondary" sx={{ flex: 1 }}>
          A role is a set of permissions. Changes apply to every user in the role at their next action.
          Workflow rules still apply to every role: the maker of a proposal can never check or approve it.
          Permissions marked <b>Head office only</b> (such as downloading the proposal PDF) work only for users without a home branch.
        </Typography>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => setEditing(null)}>New role</Button>
      </Box>
      <Paper>
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>Role</TableCell><TableCell>Code</TableCell><TableCell>Description</TableCell>
              <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>Permissions</TableCell><TableCell align="right">Users</TableCell>
              <TableCell>Data scope</TableCell>
              <TableCell align="right"><Box component="span" sx={visuallyHidden}>Actions</Box></TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {roles.map((r) => (
              <TableRow key={r.id} hover sx={{ cursor: 'pointer' }} onClick={() => setEditing(r)}>
                <TableCell sx={{ whiteSpace: 'nowrap' }}>
                  {r.name}
                  {r.is_system ? <Chip size="small" color="primary" label="Full access" sx={{ ml: 1 }} />
                    : r.built_in && <Chip size="small" variant="outlined" label="Built-in" sx={{ ml: 1 }} />}
                </TableCell>
                <TableCell sx={{ fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 12.5 }}>{r.code}</TableCell>
                <TableCell sx={{ color: r.description ? undefined : 'text.disabled' }}>{r.description || '—'}</TableCell>
                <TableCell align="right" sx={{ fontVariantNumeric: 'tabular-nums' }}>{r.permissions.length} / {permissions.length}</TableCell>
                <TableCell align="right" sx={{ fontVariantNumeric: 'tabular-nums' }}>{r.user_count}</TableCell>
                <TableCell>{r.branch_restricted ? <Chip size="small" color="warning" label="Own branches" /> : <Chip size="small" label="All branches" />}</TableCell>
                <TableCell align="right" onClick={(e) => e.stopPropagation()} sx={{ py: 0 }}>
                  <IconButton size="small" aria-label={`Actions for ${r.name}`} aria-haspopup="menu"
                    onClick={(e) => setMenu({ anchor: e.currentTarget, role: r })}>
                    <MoreIcon fontSize="small" />
                  </IconButton>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Paper>
      <Menu anchorEl={menu?.anchor} open={Boolean(menu)} onClose={() => setMenu(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }} transformOrigin={{ vertical: 'top', horizontal: 'right' }}>
        <MenuItem onClick={() => { if (menu) setEditing(menu.role); setMenu(null); }}>
          <ListItemIcon><EditIcon fontSize="small" /></ListItemIcon>Edit role
        </MenuItem>
        <MenuItem onClick={() => { if (menu) { setTemplate(menu.role); setEditing(null); } setMenu(null); }}>
          <ListItemIcon><CopyIcon fontSize="small" /></ListItemIcon>Duplicate as new role
        </MenuItem>
      </Menu>
      {editing !== undefined && (
        <RoleDialog role={editing} template={editing === null ? template : undefined} permissions={permissions} onClose={close}
          onSaved={() => { close(); onChanged(); }} />
      )}
    </Box>
  );
}
