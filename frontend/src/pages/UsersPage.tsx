import {
  Alert, Autocomplete, Avatar, Badge, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, IconButton,
  InputAdornment, ListItemIcon, Menu, MenuItem, Paper, Radio, RadioGroup, Stack, Switch, Tab, Table, TableBody, TableCell, TableContainer,
  TableHead, TablePagination, TableRow, Tabs, TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography,
} from '@mui/material';
import { visuallyHidden } from '@mui/utils';
import AddIcon from '@mui/icons-material/PersonAdd';
import DownloadIcon from '@mui/icons-material/Download';
import UploadIcon from '@mui/icons-material/UploadFile';
import SearchIcon from '@mui/icons-material/Search';
import CloseIcon from '@mui/icons-material/Close';
import GenerateIcon from '@mui/icons-material/AutorenewOutlined';
import CopyIcon from '@mui/icons-material/ContentCopyOutlined';
import CheckIcon from '@mui/icons-material/Check';
import MoreIcon from '@mui/icons-material/MoreHoriz';
import EditIcon from '@mui/icons-material/EditOutlined';
import BlockIcon from '@mui/icons-material/BlockOutlined';
import ReactivateIcon from '@mui/icons-material/CheckCircleOutline';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useAuth } from '../auth/AuthContext';
import { Controller, useForm } from 'react-hook-form';
import { useSearchParams } from 'react-router-dom';
import { api, download, errorMessage } from '../api/client';
import type { AccessRequest, Branch, Permission, RoleDetail, User } from '../api/types';
import { ErrorAlert, PageHeader } from '../components/common';
import PasswordField from '../components/PasswordField';
import RolesPanel from '../components/RolesPanel';
import { branchLabel, userBranches } from '../utils/branches';
import { fmtDate, fmtDateTime, placeName, timeAgo } from '../utils/format';

interface F {
  full_name: string; email: string; employee_code: string; designation: string;
  role_code: string; location: 'HO' | 'BRANCH'; branch_id: string; extra_branch_ids: number[]; password: string; is_active: boolean;
}


/** A random 12-character temporary password that meets the policy (upper, lower, digit, special). Look-alike
 *  characters (0/O, 1/l/I) are left out, since it is read out or typed by hand. */
function generatePassword(length = 12): string {
  const sets = ['ABCDEFGHJKLMNPQRSTUVWXYZ', 'abcdefghijkmnopqrstuvwxyz', '23456789', '@#$%&*!?'];
  const all = sets.join('');
  const pick = (s: string) => s[crypto.getRandomValues(new Uint32Array(1))[0] % s.length];
  const chars = [...sets.map(pick), ...Array.from({ length: length - sets.length }, () => pick(all))];
  for (let i = chars.length - 1; i > 0; i--) {  // shuffle, so the required classes are not always first
    const j = crypto.getRandomValues(new Uint32Array(1))[0] % (i + 1);
    [chars[i], chars[j]] = [chars[j], chars[i]];
  }
  return chars.join('');
}

/** How many of the user form's 6 grid columns a field takes (one column on phones). */
const span = (n: number) => ({ gridColumn: { xs: 'auto', sm: `span ${n}` } });

/** New user, edit user, or approve an access request (= create the user it asks for). */
function UserDialog({ user, request, branches, roles, onClose, onSaved }: {
  user: User | null; request?: AccessRequest; branches: Branch[]; roles: RoleDetail[];
  onClose: () => void; onSaved: (message: string) => void;
}) {
  const [error, setError] = useState<string | null>(null);
  // the branch the requester typed, matched to a real branch when the names agree
  const typedBranch = request?.branch_text?.trim().toLowerCase();
  const guessBranch = typedBranch ? branches.find((b) => b.name.toLowerCase() === typedBranch || b.code.toLowerCase() === typedBranch) : undefined;
  const restricted = (code: string) => Boolean(roles.find((r) => r.code === code)?.branch_restricted);
  const initialRole = user?.role.code || roles.find((r) => r.code === 'MAKER')?.code || roles[0]?.code || '';
  const { register, handleSubmit, control, watch, setValue, formState: { isSubmitting } } = useForm<F>({
    defaultValues: {
      full_name: user?.full_name || request?.full_name || '', email: user?.email || request?.email || '',
      employee_code: user?.employee_code || request?.employee_code || '', designation: user?.designation || request?.designation || '',
      role_code: initialRole,
      // A role limited to branches always opens on Branch (even a user saved earlier without one), so the
      // branch fields are shown and can be filled in.
      location: (user ? user.branch : guessBranch) || restricted(initialRole) ? 'BRANCH' : 'HO',
      branch_id: user?.branch ? String(user.branch.id) : guessBranch ? String(guessBranch.id) : '',
      extra_branch_ids: (user?.additional_branches ?? []).map((b) => b.id),
      password: '', is_active: user?.is_active ?? true,
    },
  });
  const location = watch('location');
  const password = watch('password');
  // Role and Access scope take a third of the row each beside Home branch; half each when there is no home branch
  const scopeSpan = location === 'BRANCH' ? 2 : 3;
  const [copied, setCopied] = useState(false);
  const copyDetails = async () => {
    await navigator.clipboard.writeText(`Sign in at: ${window.location.origin}\nEmail: ${watch('email').trim()}\nTemporary password: ${password}\n`
      + 'You will be asked to choose a new password at first sign-in.');
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };
  const homeBranch = watch('branch_id');
  const roleRestricted = restricted(watch('role_code'));
  const creating = !user;
  // editing your own account: role and active switch are locked (the server refuses both as well)
  const me = useAuth().user;
  const self = Boolean(user) && me?.id === user?.id;

  const submit = async (f: F) => {
    setError(null);
    const opt = (v: string) => (v.trim() ? v.trim() : null);
    if (f.location === 'BRANCH' && !f.branch_id) { setError('Choose the branch the user works at.'); return; }
    const branchId = f.location === 'BRANCH' ? Number(f.branch_id) : null;
    // additional branches only for branch users, never repeating the home branch
    const extraIds = branchId === null ? [] : f.extra_branch_ids.filter((id) => id !== branchId);
    try {
      if (user) {
        await api.patch(`/users/${user.id}`, {
          full_name: f.full_name, email: opt(f.email), designation: opt(f.designation), role_code: f.role_code,
          branch_id: branchId, additional_branch_ids: extraIds, is_active: f.is_active, reset_password: opt(f.password),
        });
        onSaved(`Saved ${user.full_name}.`);
        return;
      }
      const body = {
        full_name: f.full_name, email: f.email.trim(), employee_code: opt(f.employee_code),
        designation: opt(f.designation), role_code: f.role_code, branch_id: branchId, additional_branch_ids: extraIds,
        send_invite: false, password: f.password,
      };
      await api.post(request ? `/access-requests/${request.id}/approve` : '/users', body);
      onSaved(`${request ? 'Request approved: ' : ''}account for ${body.full_name} created. Share the temporary password with them securely.`);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md">
      <DialogTitle sx={{ pb: 1, pr: 6 }}>
        {user ? `Edit ${user.full_name}` : request ? `Approve access for ${request.full_name}` : 'New user'}
        <IconButton aria-label="Close" onClick={onClose} sx={{ position: 'absolute', right: 10, top: 10, color: 'text.secondary' }}>
          <CloseIcon fontSize="small" />
        </IconButton>
      </DialogTitle>
      <DialogContent dividers sx={{ pt: 2 }}>
        <ErrorAlert error={error} />
        {request && (
          <Alert severity="info" sx={{ mb: 2 }}>
            Requested {fmtDateTime(request.created_at)}
            {request.branch_text && <> · branch given: <b>{request.branch_text}</b></>}
            {request.note && <> · note: “{request.note}”</>}
            . Choose the role and branch: the requester could not.
          </Alert>
        )}
        {/* 6-column grid: two fields per row, except Role · Access scope · Home branch, which share one row */}
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: 'repeat(6, 1fr)' }, columnGap: 2, rowGap: 1.75, pt: 0.5 }}>
          {/* no username field: the server makes one from the email (it is shown as @username in the list) */}
          <TextField size="small" label="Email (login ID)" type="email" required autoFocus={creating && !request} {...register('email')}
            helperText="The user signs in with this email" sx={span(3)} />
          <TextField size="small" label="Full name" required {...register('full_name')} sx={span(3)} />
          <TextField size="small" label="Employee code" {...register('employee_code')} InputProps={{ readOnly: Boolean(user) }} sx={span(3)} />
          <TextField size="small" label="Designation" {...register('designation')} sx={span(3)} />
          <Controller name="role_code" control={control} render={({ field }) => (
            <TextField size="small" select label="Role" {...field} disabled={self} sx={span(scopeSpan)}
              helperText={self ? 'You cannot change your own role' : undefined}
              onChange={(e) => { field.onChange(e); if (restricted(e.target.value)) setValue('location', 'BRANCH'); }}>
              {roles.map((r) => <MenuItem key={r.code} value={r.code}>{r.name}</MenuItem>)}
            </TextField>)} />
          <Controller name="location" control={control} render={({ field }) => (
            <TextField size="small" select label="Data scope" {...field} sx={span(scopeSpan)}
              helperText={location === 'HO'
                ? 'Sees the data of all branches'
                : roleRestricted ? 'Sees only the data of the home and additional branches'
                : 'This role sees all branches; the branch is for reference'}>
              <MenuItem value="HO" disabled={roleRestricted}>
                Head office (all branches){roleRestricted && <Typography component="span" variant="caption" color="text.secondary" sx={{ ml: 1 }}>(not for this role)</Typography>}
              </MenuItem>
              <MenuItem value="BRANCH">Branch</MenuItem>
            </TextField>)} />
          {location === 'BRANCH' && (
            <Controller name="branch_id" control={control} render={({ field }) => (
              <Autocomplete size="small" sx={span(2)} options={branches.filter((b) => b.is_active !== false || String(b.id) === field.value)}
                value={branches.find((b) => String(b.id) === field.value) ?? null}
                onChange={(_, b) => field.onChange(b ? String(b.id) : '')}
                getOptionLabel={(b) => branchLabel(b)}
                isOptionEqualToValue={(a, b) => a.id === b.id}
                renderInput={(p) => <TextField {...p} label="Home branch" required placeholder="Type to search" />} />
            )} />
          )}
          {location === 'BRANCH' && (
            <Controller name="extra_branch_ids" control={control} render={({ field }) => {
              // inactive branches are not offered, except ones the user already has
              const had = new Set((user?.additional_branches ?? []).map((b) => b.id));
              const options = branches.filter((b) => String(b.id) !== homeBranch && (b.is_active !== false || had.has(b.id)));
              return (
                <Autocomplete multiple size="small" sx={{ gridColumn: '1 / -1' }} options={options} disableCloseOnSelect
                  value={options.filter((b) => field.value.includes(b.id))}
                  onChange={(_, list) => field.onChange(list.map((b) => b.id))}
                  getOptionLabel={(b) => branchLabel(b)}
                  isOptionEqualToValue={(a, b) => a.id === b.id}
                  renderTags={(list, getTagProps) => list.map((b, i) => <Chip size="small" label={placeName(b.name)} {...getTagProps({ index: i })} key={b.id} />)}
                  renderInput={(p) => <TextField {...p} label="Additional branches (optional)" placeholder={field.value.length ? '' : 'Type to add more branches'}
                    helperText={roleRestricted ? 'The user also sees and works on the loans and proposals of these branches' : 'For reference: this role already sees all branches'} />} />
              );
            }} />
          )}
          {user && (
            <PasswordField size="small" autoComplete="new-password" label="Reset password (optional)" {...register('password')} sx={span(3)}
              helperText="Min 8 chars incl. upper, lower, digit, special. User must change it at next login." />
          )}
          {user && <Controller name="is_active" control={control} render={({ field }) => (
            <Tooltip title={self ? 'You cannot deactivate your own account' : ''}>
              <FormControlLabel label="Active" disabled={self} sx={{ ...span(3), alignSelf: 'start', ml: 0 }}
                control={<Switch checked={field.value} onChange={(e) => field.onChange(e.target.checked)} />} />
            </Tooltip>)} />}
        </Box>
        {creating && (
          // New accounts get a temporary password, which the user must change at first sign-in.
          <Box sx={{ mt: 2, pt: 2, borderTop: 1, borderColor: 'divider' }}>
            <Stack direction={{ xs: 'column', sm: 'row' }} gap={1.25} alignItems={{ sm: 'flex-start' }}>
              <PasswordField size="small" autoComplete="new-password" label="Temporary password" required {...register('password')}
                sx={{ flex: 1, maxWidth: { sm: 360 } }}
                helperText="Min 8 chars incl. upper, lower, digit, special. They must change it at first sign-in." />
              <Button variant="outlined" startIcon={<GenerateIcon />} sx={{ height: 40, flexShrink: 0 }}
                onClick={() => { setValue('password', generatePassword(), { shouldDirty: true }); setCopied(false); }}>
                Generate
              </Button>
              <Tooltip title={password ? 'Copies the sign-in address, email and temporary password to share securely' : 'Enter or generate a password first'}>
                <span>
                  <Button startIcon={copied ? <CheckIcon /> : <CopyIcon />} disabled={!password} onClick={copyDetails}
                    sx={{ height: 40, flexShrink: 0 }}>
                    {copied ? 'Copied' : 'Copy sign-in details'}
                  </Button>
                </span>
              </Tooltip>
            </Stack>
          </Box>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={isSubmitting} onClick={handleSubmit(submit)}>
          {request ? 'Approve & create user' : creating ? 'Create user' : 'Save changes'}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

interface BulkResult {
  delivery: 'invite' | 'password';
  created: { row: number; username: string; full_name: string; email: string; role: string; branch: string; additional_branches?: string[]; temporary_password?: string }[];
  skipped: { row: number; user: string; reason: string }[];
}

const csvCell = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`;
const BOM = String.fromCharCode(0xfeff);   // so Excel opens the CSV as UTF-8

/** Create many users at once from the Excel template. */
function BulkUsersDialog({ invites, onClose, onDone }: { invites: boolean; onClose: () => void; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [delivery, setDelivery] = useState<'invite' | 'password'>(invites ? 'invite' : 'password');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BulkResult | null>(null);

  const upload = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    const form = new FormData();
    form.append('file', file);
    form.append('delivery', delivery);
    try {
      const { data } = await api.post<BulkResult>('/users/bulk-upload', form);
      setResult(data);
      if (data.created.length) onDone();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const template = () => download('/users/bulk-template.xlsx', 'users_upload_template.xlsx').catch((e) => setError(errorMessage(e)));
  const saveCredentials = () => {
    if (!result) return;
    const lines = [['Full name', 'Email (login ID)', 'Username', 'Role', 'Location', 'Temporary password'].map(csvCell).join(',')]
      .concat(result.created.map((c) => [c.full_name, c.email, c.username, c.role, [c.branch, ...(c.additional_branches ?? [])].join(', '), c.temporary_password].map(csvCell).join(',')));
    const url = URL.createObjectURL(new Blob([BOM + lines.join('\r\n')], { type: 'text/csv' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `new_user_credentials_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };
  const passwords = result?.delivery === 'password' && result.created.length > 0;

  return (
    <Dialog open onClose={() => !busy && onClose()} fullWidth maxWidth={result ? 'md' : 'sm'}>
      <DialogTitle>Bulk upload users</DialogTitle>
      <DialogContent dividers>
        <ErrorAlert error={error} />
        {!result ? <>
          <Typography variant="body2" sx={{ mb: 1 }}>
            1. Download the template and fill in one user per row: full name, email (their sign-in ID), role, and
            Head office or the branch. The template lists the roles and branches it accepts.
          </Typography>
          <Button size="small" startIcon={<DownloadIcon />} onClick={template} sx={{ mb: 2 }}>Download template</Button>
          <Typography variant="body2" sx={{ mb: 1 }}>2. Upload the filled-in file (Excel or CSV, up to 500 users).</Typography>
          <Button component="label" variant="outlined" size="small" startIcon={<UploadIcon />} sx={{ mb: 0.5 }}>
            {file ? 'Choose another file' : 'Choose file'}
            <input hidden type="file" accept=".xlsx,.xls,.csv" onChange={(e) => { setFile(e.target.files?.[0] ?? null); e.target.value = ''; }} />
          </Button>
          {file && <Typography variant="body2" sx={{ ml: 1, display: 'inline' }}><b>{file.name}</b></Typography>}
          <Typography variant="subtitle2" sx={{ mt: 2.5, mb: 0.5 }}>3. How will they get their password?</Typography>
          <RadioGroup value={delivery} onChange={(e) => setDelivery(e.target.value as 'invite' | 'password')}>
            <Tooltip title={invites ? '' : 'Email is not set up on the server (SMTP), so invitations cannot be sent'} placement="top-start">
              <FormControlLabel value="invite" disabled={!invites} control={<Radio size="small" />}
                label={<span><b>Send invitation emails</b> (recommended): each user chooses their own password</span>} />
            </Tooltip>
            <FormControlLabel value="password" control={<Radio size="small" />}
              label={<span><b>Generate temporary passwords</b>: a different one for each user, shown once after the upload; they must change it at first sign-in</span>} />
          </RadioGroup>
          <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 1 }}>
            Rows with a problem (unknown role or branch, email already in use, missing branch for a branch role…) are
            skipped and listed; the other users are created.
          </Typography>
        </> : <>
          <Alert severity={result.created.length ? 'success' : 'warning'} sx={{ mb: 2 }}>
            {result.created.length} user{result.created.length === 1 ? '' : 's'} created
            {result.skipped.length ? `, ${result.skipped.length} row${result.skipped.length === 1 ? '' : 's'} skipped` : ''}.
            {result.delivery === 'invite' && result.created.length > 0 && ' Invitation emails are on their way.'}
          </Alert>
          {passwords && (
            <Alert severity="warning" sx={{ mb: 2 }} action={<Button color="inherit" size="small" startIcon={<DownloadIcon />} onClick={saveCredentials}>Download</Button>}>
              The temporary passwords are shown <b>only now</b>. Download them and share each one with its user securely.
            </Alert>
          )}
          {result.created.length > 0 && <>
            <Typography variant="subtitle2" sx={{ mb: 0.5 }}>Created</Typography>
            <Box sx={{ maxHeight: 240, overflow: 'auto', mb: 2 }}>
              <Table size="small" stickyHeader>
                <TableHead><TableRow>
                  <TableCell>Row</TableCell><TableCell>Name</TableCell><TableCell>Email (login)</TableCell><TableCell>Role</TableCell>
                  <TableCell>Location</TableCell>{passwords && <TableCell>Temporary password</TableCell>}
                </TableRow></TableHead>
                <TableBody>
                  {result.created.map((c) => (
                    <TableRow key={c.row}>
                      <TableCell>{c.row}</TableCell><TableCell>{c.full_name}</TableCell><TableCell>{c.email}</TableCell>
                      <TableCell>{c.role}</TableCell><TableCell>{[c.branch, ...(c.additional_branches ?? [])].map(placeName).join(', ')}</TableCell>
                      {passwords && <TableCell sx={{ fontFamily: 'monospace' }}>{c.temporary_password}</TableCell>}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </Box>
          </>}
          {result.skipped.length > 0 && <>
            <Typography variant="subtitle2" sx={{ mb: 0.5 }}>Skipped</Typography>
            <Box sx={{ maxHeight: 240, overflow: 'auto' }}>
              <Table size="small" stickyHeader>
                <TableHead><TableRow><TableCell>Row</TableCell><TableCell>User</TableCell><TableCell>Reason</TableCell></TableRow></TableHead>
                <TableBody>
                  {result.skipped.map((s) => (
                    <TableRow key={s.row}><TableCell>{s.row}</TableCell><TableCell>{s.user}</TableCell>
                      <TableCell sx={{ color: 'warning.main' }}>{s.reason}</TableCell></TableRow>
                  ))}
                </TableBody>
              </Table>
            </Box>
          </>}
        </>}
      </DialogContent>
      <DialogActions>
        {result ? <>
          <Button onClick={() => { setResult(null); setFile(null); }}>Upload another file</Button>
          <Button variant="contained" onClick={onClose}>Done</Button>
        </> : <>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="contained" disabled={!file || busy} onClick={upload}>{busy ? 'Creating users…' : 'Upload & create users'}</Button>
        </>}
      </DialogActions>
    </Dialog>
  );
}

function RejectDialog({ request, onClose, onDone }: { request: AccessRequest; onClose: () => void; onDone: (m: string) => void }) {
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const reject = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.post(`/access-requests/${request.id}/reject`, { reason: reason.trim() || null });
      onDone(`Request from ${request.full_name} rejected.`);
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  };
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>Reject access request</DialogTitle>
      <DialogContent>
        <ErrorAlert error={error} />
        <Typography variant="body2" sx={{ mb: 2 }}>{request.full_name} · {request.email}</Typography>
        <TextField label="Reason (optional)" multiline minRows={2} value={reason} onChange={(e) => setReason(e.target.value)}
          inputProps={{ maxLength: 300 }} helperText="Emailed to the requester when email is set up, and kept in the audit trail" />
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button color="error" variant="contained" disabled={busy} onClick={reject}>Reject request</Button>
      </DialogActions>
    </Dialog>
  );
}

const REQUEST_STATUS = {
  PENDING: <Chip size="small" color="warning" label="Pending" />,
  APPROVED: <Chip size="small" color="success" label="Approved" />,
  REJECTED: <Chip size="small" label="Rejected" />,
};

/** Branch names are stored as entered (often ALL CAPS); shown in title case so every row reads alike. */
const initialsOf = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('') || '?';
const EMPTY = <Box component="span" sx={{ color: 'text.disabled' }}>—</Box>;

type StatusKey = 'active' | 'pending' | 'disabled';
const statusOf = (u: User): StatusKey => (!u.is_active ? 'disabled' : u.activation_pending ? 'pending' : 'active');
const STATUS_LABEL: Record<StatusKey, string> = { active: 'Active', pending: 'Invitation pending', disabled: 'Disabled' };

/** The Users tab: search and filters, one row per user with its actions, and pages of rows. */
function UsersTable({ users, roles, branches, branchFilter, onBranchFilter, onEdit, onSetActive }: {
  users: User[]; roles: RoleDetail[]; branches: Branch[];
  /** From the URL (?branch=): Settings > Branches links here with a branch picked. */
  branchFilter: number | null; onBranchFilter: (id: number | null) => void;
  onEdit: (u: User) => void; onSetActive: (u: User, active: boolean) => void;
}) {
  const me = useAuth().user;
  const [query, setQuery] = useState('');
  const [role, setRole] = useState('');
  const [status, setStatus] = useState<StatusKey | ''>('');
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(25);
  const [menu, setMenu] = useState<{ anchor: HTMLElement; user: User } | null>(null);
  const [confirm, setConfirm] = useState<User | null>(null);

  const q = query.trim().toLowerCase();
  const rows = useMemo(() => users.filter((u) =>
    (!q || [u.full_name, u.username, u.email, u.employee_code].some((v) => v?.toLowerCase().includes(q)))
    && (!role || u.role.code === role)
    && (!status || statusOf(u) === status)
    && (!branchFilter || userBranches(u).some((b) => b.id === branchFilter))), [users, q, role, status, branchFilter]);
  // a filter change can leave the current page past the end
  const lastPage = Math.max(0, Math.ceil(rows.length / size) - 1);
  const current = Math.min(page, lastPage);
  const pageRows = rows.slice(current * size, current * size + size);
  const filtered = Boolean(q || role || status || branchFilter);
  const reset = () => { setQuery(''); setRole(''); setStatus(''); onBranchFilter(null); setPage(0); };

  return (
    <Paper>
      {/* toolbar: the same pattern as Settings > Branches */}
      <Stack direction="row" gap={1.25} flexWrap="wrap" alignItems="center" sx={{ p: 1.5, borderBottom: 1, borderColor: 'divider' }}>
        <TextField placeholder="Search name, email, username or emp. code" value={query} sx={{ flex: '1 1 260px', maxWidth: 380 }}
          onChange={(e) => { setQuery(e.target.value); setPage(0); }}
          InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> }} />
        <TextField select value={role} onChange={(e) => { setRole(e.target.value); setPage(0); }} sx={{ width: 170 }}
          SelectProps={{ displayEmpty: true }} aria-label="Role">
          <MenuItem value="">All roles</MenuItem>
          {roles.map((r) => <MenuItem key={r.code} value={r.code}>{r.name}</MenuItem>)}
        </TextField>
        <TextField select value={status} onChange={(e) => { setStatus(e.target.value as StatusKey | ''); setPage(0); }} sx={{ width: 190 }}
          SelectProps={{ displayEmpty: true }} aria-label="Status">
          <MenuItem value="">All statuses</MenuItem>
          {(Object.keys(STATUS_LABEL) as StatusKey[]).map((s) => <MenuItem key={s} value={s}>{STATUS_LABEL[s]}</MenuItem>)}
        </TextField>
        <TextField select value={branchFilter ?? ''} onChange={(e) => { onBranchFilter(Number(e.target.value) || null); setPage(0); }}
          sx={{ width: 200 }} SelectProps={{ displayEmpty: true }} aria-label="Branch">
          <MenuItem value="">All branches</MenuItem>
          {branches.map((b) => <MenuItem key={b.id} value={b.id}>{placeName(b.name)}</MenuItem>)}
        </TextField>
        {filtered && <Button onClick={reset}>Reset</Button>}
        <Typography variant="caption" color="text.secondary" sx={{ ml: 'auto' }}>
          {filtered ? `${rows.length} of ${users.length} users` : `${users.length} users`}
        </Typography>
      </Stack>

      <TableContainer>
        <Table size="small" sx={{ '& tbody td': { height: 54 } /* same height with or without a row button */ }}>
          <TableHead><TableRow>
            <TableCell>User</TableCell><TableCell>Email (login)</TableCell><TableCell>Emp. code</TableCell><TableCell>Role</TableCell>
            <TableCell>Branch</TableCell><TableCell>Status</TableCell><TableCell>Last login</TableCell>
            <TableCell align="right"><Box component="span" sx={visuallyHidden}>Actions</Box></TableCell>
          </TableRow></TableHead>
          <TableBody>
            {pageRows.map((u) => {
              const self = me?.id === u.id;
              const st = statusOf(u);
              const list = userBranches(u);
              return (
                <TableRow key={u.id} hover sx={{ cursor: 'pointer' }} onClick={() => onEdit(u)}>
                  <TableCell>
                    <Stack direction="row" alignItems="center" gap={1.25}>
                      <Avatar sx={{ width: 30, height: 30, fontSize: 12, fontWeight: 600, bgcolor: 'primary.main', color: 'primary.contrastText' }}>
                        {initialsOf(u.full_name)}
                      </Avatar>
                      <Box sx={{ minWidth: 0 }}>
                        <Stack direction="row" alignItems="center" gap={0.75}>
                          <Typography variant="body2" sx={{ fontWeight: 600 }} noWrap>{u.full_name}</Typography>
                          {self && <Chip size="small" label="You" variant="outlined" sx={{ height: 18, fontSize: 10.5, '& .MuiChip-label': { px: 0.6 } }} />}
                        </Stack>
                        <Typography variant="caption" color="text.secondary" noWrap>@{u.username}</Typography>
                      </Box>
                    </Stack>
                  </TableCell>
                  <TableCell>{u.email || <Chip size="small" color="warning" label="No email: cannot sign in" />}</TableCell>
                  <TableCell sx={{ fontFamily: 'ui-monospace, SFMono-Regular, Consolas, monospace', fontSize: 12.5 }}>{u.employee_code || EMPTY}</TableCell>
                  <TableCell><Chip size="small" label={u.role.name} /></TableCell>
                  <TableCell>
                    {list.length ? (
                      list.length === 1 ? placeName(list[0].name) : (
                        <>
                          {placeName(list[0].name)}{' '}
                          <Tooltip title={<>Also: {list.slice(1).map((b) => placeName(b.name)).join(', ')}</>}>
                            <Chip size="small" variant="outlined" label={`+${list.length - 1}`} onClick={(e) => e.stopPropagation()}
                              sx={{ height: 20, fontSize: 11, ml: 0.25, '& .MuiChip-label': { px: 0.75 } }} />
                          </Tooltip>
                        </>
                      )
                    ) : u.role.branch_restricted ? (
                      <Tooltip title={`The ${u.role.name} role works within branches: this user sees no data until a home branch is set. Click the row to set it.`}>
                        <Chip size="small" color="warning" variant="outlined" label="No branch set" />
                      </Tooltip>
                    ) : 'Head office'}
                  </TableCell>
                  <TableCell>
                    {st === 'disabled' ? <Chip size="small" label="Disabled" />
                      : st === 'pending' ? <Chip size="small" color="warning" variant="outlined" label="Invitation pending" />
                      : <Chip size="small" color="success" label="Active" />}
                  </TableCell>
                  <TableCell>{u.last_login_at ? fmtDate(u.last_login_at) : <Box component="span" sx={{ color: 'text.disabled' }}>Never</Box>}</TableCell>
                  <TableCell align="right" onClick={(e) => e.stopPropagation()} sx={{ whiteSpace: 'nowrap', py: 0 }}>
                    <IconButton size="small" aria-label={`Actions for ${u.full_name}`} aria-haspopup="menu"
                      onClick={(e) => setMenu({ anchor: e.currentTarget, user: u })}>
                      <MoreIcon fontSize="small" />
                    </IconButton>
                  </TableCell>
                </TableRow>
              );
            })}
            {!pageRows.length && (
              <TableRow><TableCell colSpan={8} sx={{ py: 4, textAlign: 'center', color: 'text.secondary' }}>
                {filtered ? 'No users match these filters.' : 'No users yet.'}
              </TableCell></TableRow>
            )}
          </TableBody>
        </Table>
      </TableContainer>
      <TablePagination component="div" count={rows.length} page={current} rowsPerPage={size} rowsPerPageOptions={[10, 25, 50, 100]}
        onPageChange={(_, p) => setPage(p)} onRowsPerPageChange={(e) => { setSize(Number(e.target.value)); setPage(0); }} />

      <Menu anchorEl={menu?.anchor} open={Boolean(menu)} onClose={() => setMenu(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }} transformOrigin={{ vertical: 'top', horizontal: 'right' }}>
        {menu && [
          <MenuItem key="edit" onClick={() => { onEdit(menu.user); setMenu(null); }}>
            <ListItemIcon><EditIcon fontSize="small" /></ListItemIcon>Edit user
          </MenuItem>,
          menu.user.is_active ? (
            // an administrator cannot lock themselves out (the server refuses it too)
            <MenuItem key="off" disabled={me?.id === menu.user.id} onClick={() => { setConfirm(menu.user); setMenu(null); }}
              sx={{ color: 'error.main' }}>
              <ListItemIcon sx={{ color: 'inherit' }}><BlockIcon fontSize="small" /></ListItemIcon>
              {me?.id === menu.user.id ? 'Deactivate (not your own account)' : 'Deactivate'}
            </MenuItem>
          ) : (
            <MenuItem key="on" onClick={() => { onSetActive(menu.user, true); setMenu(null); }}>
              <ListItemIcon><ReactivateIcon fontSize="small" /></ListItemIcon>Reactivate
            </MenuItem>
          ),
        ]}
      </Menu>

      <Dialog open={Boolean(confirm)} onClose={() => setConfirm(null)} maxWidth="xs" fullWidth>
        <DialogTitle>Deactivate {confirm?.full_name}?</DialogTitle>
        <DialogContent>
          <Typography variant="body2">
            They will no longer be able to sign in. Their proposals, approvals and audit history stay as they are,
            and you can reactivate the account at any time.
          </Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirm(null)}>Cancel</Button>
          <Button color="error" variant="outlined" onClick={() => { if (confirm) onSetActive(confirm, false); setConfirm(null); }}>Deactivate</Button>
        </DialogActions>
      </Dialog>
    </Paper>
  );
}

type TabKey = 'users' | 'requests' | 'roles';

export default function UsersPage() {
  const [sp, setSp] = useSearchParams();
  const tab: TabKey = (['users', 'requests', 'roles'] as const).find((t) => t === sp.get('tab')) ?? 'users';
  const setTab = (t: TabKey) => setSp(t === 'users' ? {} : { tab: t }, { replace: true });
  // ?branch=<id> (the Users count in Settings > Branches): only users who have that branch, home or additional
  const branchFilter = Number(sp.get('branch')) || null;
  const [users, setUsers] = useState<User[]>([]);
  const [roles, setRoles] = useState<RoleDetail[]>([]);
  const [permissions, setPermissions] = useState<Permission[]>([]);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [requests, setRequests] = useState<AccessRequest[]>([]);
  const [showAll, setShowAll] = useState(false);
  const [invites, setInvites] = useState(false);
  const [editing, setEditing] = useState<User | null | undefined>(undefined);
  const [approving, setApproving] = useState<AccessRequest | null>(null);
  const [rejecting, setRejecting] = useState<AccessRequest | null>(null);
  const [bulk, setBulk] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<User[]>('/users').then((r) => setUsers(r.data)).catch((e) => setError(errorMessage(e)));
    api.get<RoleDetail[]>('/roles').then((r) => setRoles(r.data)).catch((e) => setError(errorMessage(e)));
    api.get<AccessRequest[]>('/access-requests').then((r) => setRequests(r.data)).catch((e) => setError(errorMessage(e)));
    window.dispatchEvent(new Event('lrrms:access-requests'));  // refresh the sidebar badge
  }, []);
  useEffect(() => {
    load();
    api.get<Branch[]>('/masters/branches').then((r) => setBranches(r.data));
    api.get<Permission[]>('/permissions').then((r) => setPermissions(r.data)).catch((e) => setError(errorMessage(e)));
    api.get<{ invites: boolean }>('/auth/password-reset/options').then((r) => setInvites(Boolean(r.data.invites))).catch(() => undefined);
  }, [load]);

  const pending = requests.filter((r) => r.status === 'PENDING');
  const shown = showAll ? requests : pending;
  const done = (m: string) => { setEditing(undefined); setApproving(null); setRejecting(null); setMsg(m); load(); };

  const setActive = async (u: User, active: boolean) => {
    setError(null);
    try {
      await api.patch(`/users/${u.id}`, { is_active: active });
      setMsg(active ? `${u.full_name} can sign in again.` : `${u.full_name} is deactivated and can no longer sign in.`);
      load();
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  return (
    <Box>
      <PageHeader title="Users" subtitle="Manage user accounts, access requests, and the roles that decide what each user can do"
        actions={tab === 'users' && <>
          <Button variant="outlined" startIcon={<UploadIcon />} onClick={() => setBulk(true)}>Bulk upload</Button>
          <Button variant="contained" startIcon={<AddIcon />} onClick={() => setEditing(null)}>New user</Button>
        </>} />
      <ErrorAlert error={error} />
      {msg && <Alert severity="success" sx={{ mb: 2 }} onClose={() => setMsg(null)}>{msg}</Alert>}
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
        <Tab value="users" label={`Users (${users.length})`} />
        <Tab value="requests" label={
          <Badge color="warning" badgeContent={pending.length} sx={{ '& .MuiBadge-badge': { right: -12 } }}>Access requests</Badge>
        } />
        <Tab value="roles" label={`Roles & permissions (${roles.length})`} />
      </Tabs>
      {tab === 'roles' && <RolesPanel roles={roles} permissions={permissions} onChanged={load} />}

      {tab === 'requests' && (
        <Paper>
          <Box sx={{ p: 1.5, display: 'flex', alignItems: 'center', gap: 1.5, borderBottom: 1, borderColor: 'divider' }}>
            <ToggleButtonGroup size="small" exclusive value={showAll ? 'all' : 'pending'} onChange={(_, v) => v && setShowAll(v === 'all')}>
              <ToggleButton value="pending" sx={{ px: 1.5 }}>Pending ({pending.length})</ToggleButton>
              <ToggleButton value="all" sx={{ px: 1.5 }}>All ({requests.length})</ToggleButton>
            </ToggleButtonGroup>
            <Typography variant="caption" color="text.secondary">
              Requests come from “Request access” on the sign-in page. Approving creates the account; you choose the role.
            </Typography>
          </Box>
          <Table size="small">
            <TableHead><TableRow>
              <TableCell>Requested</TableCell><TableCell>Name</TableCell><TableCell>Email</TableCell><TableCell>Emp. code</TableCell>
              <TableCell>Designation</TableCell><TableCell>Branch given</TableCell><TableCell>Note</TableCell><TableCell>Status</TableCell>
              <TableCell align="right">Actions</TableCell>
            </TableRow></TableHead>
            <TableBody>
              {shown.map((r) => (
                <TableRow key={r.id} hover>
                  <TableCell sx={{ whiteSpace: 'nowrap' }}>
                    <Tooltip title={fmtDateTime(r.created_at)}><span>{timeAgo(r.created_at)}</span></Tooltip>
                  </TableCell>
                  <TableCell>{r.full_name}</TableCell><TableCell>{r.email}</TableCell><TableCell>{r.employee_code || '–'}</TableCell>
                  <TableCell>{r.designation || '–'}</TableCell><TableCell>{r.branch_text || '–'}</TableCell>
                  <TableCell sx={{ maxWidth: 220 }}>{r.note || '–'}</TableCell>
                  <TableCell>
                    <Tooltip title={r.decided_at ? `${r.decided_by ?? ''} · ${fmtDateTime(r.decided_at)}${r.decision_reason ? ` · ${r.decision_reason}` : ''}` : ''}>
                      <span>{REQUEST_STATUS[r.status]}</span>
                    </Tooltip>
                  </TableCell>
                  <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                    {r.status === 'PENDING' && <>
                      <Button size="small" color="error" onClick={() => setRejecting(r)} sx={{ mr: 0.5 }}>Reject</Button>
                      <Button size="small" variant="outlined" onClick={() => setApproving(r)}>Approve…</Button>
                    </>}
                  </TableCell>
                </TableRow>
              ))}
              {!shown.length && (
                <TableRow><TableCell colSpan={9} sx={{ py: 4, textAlign: 'center', color: 'text.secondary' }}>
                  {showAll ? 'No access requests yet.' : 'No pending requests.'}
                </TableCell></TableRow>
              )}
            </TableBody>
          </Table>
        </Paper>
      )}

      {tab === 'users' && (
        <UsersTable users={users} roles={roles} branches={branches}
          branchFilter={branchFilter} onBranchFilter={(id) => setSp(id ? { branch: String(id) } : {}, { replace: true })}
          onEdit={setEditing} onSetActive={setActive} />
      )}
      {editing !== undefined && <UserDialog user={editing} branches={branches} roles={roles}
        onClose={() => setEditing(undefined)} onSaved={done} />}
      {approving && <UserDialog user={null} request={approving} branches={branches} roles={roles}
        onClose={() => setApproving(null)} onSaved={done} />}
      {bulk && <BulkUsersDialog invites={invites} onClose={() => setBulk(false)} onDone={load} />}
      {rejecting && <RejectDialog request={rejecting} onClose={() => setRejecting(null)} onDone={done} />}
    </Box>
  );
}
