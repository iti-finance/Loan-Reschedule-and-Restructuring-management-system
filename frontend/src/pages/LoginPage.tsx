import { Alert, Box, Button, Checkbox, CircularProgress, Dialog, DialogActions, DialogContent, DialogContentText, DialogTitle, FormControlLabel, Link, Stack, TextField, Typography } from '@mui/material';
import { KeyboardEvent, useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { Navigate, Link as RouterLink, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { activeSessionId, api, errorCode, errorMessage } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import AuthShell from '../components/AuthShell';
import PasswordField from '../components/PasswordField';

interface Form { email: string; password: string; remember: boolean }

/** "Remember me" keeps only the email on this device, never the password or the session: the session token stays
 *  per-tab (sessionStorage) and still ends after inactivity, as a lending app should. */
const REMEMBER_KEY = 'lrrms.rememberedEmail';

/** The backend's sign-in errors, in words a user can act on. */
function friendly(e: unknown): string {
  switch (errorCode(e)) {
    case 'INVALID_CREDENTIALS': return 'Email or password is incorrect.';
    case 'ACCOUNT_LOCKED': return 'Account temporarily locked after several failed sign-ins. Try again in about 15 minutes, reset your password, or contact your administrator.';
    case 'TOO_MANY_ATTEMPTS': return 'Too many failed sign-ins from this network. Wait about 15 minutes and try again, or contact your administrator.';
    case 'ACCOUNT_DISABLED': return 'This account is disabled. Contact your administrator.';
    default: return errorMessage(e);
  }
}

export default function LoginPage() {
  const { login, user } = useAuth();
  const nav = useNavigate();
  const loc = useLocation();
  const [params] = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const [otherSession, setOtherSession] = useState<string>();
  const [caps, setCaps] = useState(false);
  const [resetEnabled, setResetEnabled] = useState(false);
  const [remembered] = useState(() => localStorage.getItem(REMEMBER_KEY) ?? '');
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<Form>({
    defaultValues: { email: remembered, password: '', remember: Boolean(remembered) },
  });
  const notice = (loc.state as { message?: string } | null)?.message;

  useEffect(() => {
    api.get<{ enabled: boolean }>('/auth/password-reset/options').then((r) => setResetEnabled(r.data.enabled)).catch(() => undefined);
  }, []);

  if (user) return <Navigate to="/" replace />;

  const onSubmit = async (f: Form, replaceSession?: string) => {
    setError(null);
    try {
      const email = f.email.trim().toLowerCase();
      await login(email, f.password, replaceSession);
      // saved only after a successful sign-in, so a mistyped email is never remembered
      if (f.remember) localStorage.setItem(REMEMBER_KEY, email);
      else localStorage.removeItem(REMEMBER_KEY);
      const from = (loc.state as { from?: { pathname: string } } | null)?.from?.pathname || '/';
      nav(from, { replace: true });
    } catch (e) {
      const sessionId = activeSessionId(e);
      setOtherSession(sessionId);
      if (!sessionId) setError(friendly(e));
    }
  };
  const capsCheck = (e: KeyboardEvent) => setCaps(e.getModifierState?.('CapsLock') ?? false);

  return (
    <AuthShell title="Sign in" subtitle="Use your work email">
      {params.get('expired') && <Alert severity="info" sx={{ mb: 2 }}>Your session expired. Please sign in again.</Alert>}
      {params.get('sessionEnded') && <Alert severity="info" sx={{ mb: 2 }}>This session has ended. Sign in again to continue here.</Alert>}
      {notice && <Alert severity="success" sx={{ mb: 2 }}>{notice}</Alert>}
      {error && <Alert severity="error" sx={{ mb: 2 }} role="alert">{error}</Alert>}
      <Dialog open={Boolean(otherSession)} onClose={() => !isSubmitting && setOtherSession(undefined)}
        aria-labelledby="active-session-title" aria-describedby="active-session-description">
        <DialogTitle id="active-session-title">Already signed in elsewhere</DialogTitle>
        <DialogContent><DialogContentText id="active-session-description">
          Your account has another active session. Continuing here will sign you out of that session.
        </DialogContentText></DialogContent>
        <DialogActions>
          <Button autoFocus disabled={isSubmitting} onClick={() => setOtherSession(undefined)}>Cancel</Button>
          <Button variant="contained" disabled={isSubmitting} onClick={handleSubmit((f) => onSubmit(f, otherSession))}>
            Log out there and continue here
          </Button>
        </DialogActions>
      </Dialog>
      <form onSubmit={handleSubmit((f) => onSubmit(f))} noValidate>
        <Stack gap={2}>
          <TextField label="Work email" type="email" autoFocus={!remembered} autoComplete="username"
            {...register('email', {
              required: 'Email is required',
              pattern: { value: /^[^@\s]+@[^@\s]+\.[^@\s]+$/, message: 'Enter a valid email address' },
            })}
            error={!!errors.email} helperText={errors.email?.message} />
          <Box>
            <PasswordField label="Password" autoComplete="current-password" autoFocus={Boolean(remembered)}
              onKeyUp={capsCheck} onKeyDown={capsCheck}
              {...register('password', { required: 'Password is required' })}
              error={!!errors.password} helperText={errors.password?.message} />
            {caps && <Typography variant="caption" sx={{ color: 'warning.main', display: 'block', mt: 0.5 }} role="status">Caps Lock is on</Typography>}
          </Box>
          <FormControlLabel sx={{ mt: -1, mb: -0.5 }}
            control={<Checkbox size="small" defaultChecked={Boolean(remembered)} {...register('remember')} />}
            label={<Typography variant="body2">Remember me</Typography>} />
          <Button type="submit" variant="contained" size="large" disabled={isSubmitting}
            startIcon={isSubmitting ? <CircularProgress size={16} color="inherit" /> : undefined}>
            {isSubmitting ? 'Signing in…' : 'Sign in'}
          </Button>
        </Stack>
      </form>
      <Typography variant="body2" color="text.secondary" sx={{ mt: 2.5, textAlign: 'center' }}>
        {resetEnabled
          ? <Link component={RouterLink} to="/forgot-password" underline="hover">Forgot password?</Link>
          : 'Forgot password? Ask your administrator to reset it.'}
      </Typography>
      <Box sx={{ mt: 2, pt: 2, borderTop: 1, borderColor: 'divider', textAlign: 'center' }}>
        <Typography variant="body2" color="text.secondary">
          New here? <Link component={RouterLink} to="/request-access" underline="hover" sx={{ fontWeight: 600 }}>Request access</Link>
        </Typography>
      </Box>
    </AuthShell>
  );
}
