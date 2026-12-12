import { Alert, Button, CircularProgress, Link, Stack, Typography } from '@mui/material';
import { useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { Link as RouterLink, useNavigate, useSearchParams } from 'react-router-dom';
import { api, errorCode, errorMessage } from '../api/client';
import AuthShell from '../components/AuthShell';
import PasswordField from '../components/PasswordField';
import PasswordRules, { meetsRules } from '../components/PasswordRules';

interface Form { new_password: string; confirm: string }

/** Both one-time-link pages: a password reset, or an invitation to set up a new account (first password). */
const MODES = {
  reset: {
    path: '/reset-password', api: '/auth/reset-password', invalidCode: 'RESET_LINK_INVALID',
    title: 'Choose a new password', button: 'Reset password', done: 'Password reset. Sign in with your new password.',
    expired: 'This reset link is invalid, already used or expired. Links work once, for a limited time.',
  },
  activate: {
    path: '/activate', api: '/auth/activate', invalidCode: 'INVITE_LINK_INVALID',
    title: 'Set up your account', button: 'Create password', done: 'Account ready. Sign in with your email and new password.',
    expired: 'This invitation link is invalid, already used or expired. Ask your administrator to resend the invitation.',
  },
} as const;

export default function ResetPasswordPage({ mode = 'reset' }: { mode?: keyof typeof MODES }) {
  const m = MODES[mode];
  const nav = useNavigate();
  const [params] = useSearchParams();
  // Read the token once, then take it out of the address bar so it isn't left in history or shared by accident.
  const [token] = useState(() => params.get('token') ?? '');
  const [state, setState] = useState<'checking' | 'ready' | 'invalid'>(token ? 'checking' : 'invalid');
  const [who, setWho] = useState<{ email: string; full_name?: string }>({ email: '' });
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, watch, formState: { errors, isSubmitting } } = useForm<Form>();
  const pw = watch('new_password') ?? '';

  useEffect(() => {
    window.history.replaceState(null, '', m.path);
    if (!token) return;
    api.post<{ email: string; full_name?: string }>(`${m.api}/check`, { token })
      .then((r) => { setWho(r.data); setState('ready'); })
      .catch(() => setState('invalid'));
  }, [token, m]);

  const onSubmit = async (f: Form) => {
    setError(null);
    try {
      await api.post(m.api, { token, new_password: f.new_password });
      nav('/login', { replace: true, state: { message: m.done } });
    } catch (e) {
      if (errorCode(e) === m.invalidCode) setState('invalid');
      else setError(errorMessage(e));
    }
  };

  if (state === 'checking') {
    return <AuthShell title={m.title}><Stack alignItems="center" sx={{ py: 3 }}><CircularProgress /></Stack></AuthShell>;
  }
  if (state === 'invalid') {
    return (
      <AuthShell title="Link expired">
        <Alert severity="warning" sx={{ mb: 2 }}>{m.expired}</Alert>
        <Stack gap={1.5}>
          {mode === 'reset' && <Button variant="contained" component={RouterLink} to="/forgot-password">Request a new link</Button>}
          <Typography variant="body2" sx={{ textAlign: 'center' }}>
            <Link component={RouterLink} to="/login" underline="hover">Back to sign in</Link>
          </Typography>
        </Stack>
      </AuthShell>
    );
  }

  const subtitle = mode === 'activate'
    ? <>Welcome{who.full_name ? `, ${who.full_name}` : ''}. You'll sign in as <b>{who.email}</b>.</>
    : <>For <b>{who.email}</b>. You'll be signed out everywhere else.</>;

  return (
    <AuthShell title={m.title} subtitle={subtitle}>
      {error && <Alert severity="error" sx={{ mb: 2 }} role="alert">{error}</Alert>}
      <form onSubmit={handleSubmit(onSubmit)} noValidate>
        <Stack gap={2}>
          <PasswordField label={mode === 'activate' ? 'Password' : 'New password'} autoFocus autoComplete="new-password"
            {...register('new_password', { validate: (v) => meetsRules(v) || 'Meet every rule below' })}
            error={!!errors.new_password} helperText={errors.new_password?.message} />
          <PasswordRules value={pw} />
          <PasswordField label="Confirm password" autoComplete="new-password"
            {...register('confirm', { validate: (v) => v === pw || 'Passwords do not match' })}
            error={!!errors.confirm} helperText={errors.confirm?.message} />
          <Button type="submit" variant="contained" size="large" disabled={isSubmitting}
            startIcon={isSubmitting ? <CircularProgress size={16} color="inherit" /> : undefined}>
            {isSubmitting ? 'Saving…' : m.button}
          </Button>
        </Stack>
      </form>
    </AuthShell>
  );
}
