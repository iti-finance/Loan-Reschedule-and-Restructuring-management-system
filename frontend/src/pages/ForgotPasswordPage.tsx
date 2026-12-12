import { Alert, Button, CircularProgress, Link, Stack, TextField, Typography } from '@mui/material';
import MailIcon from '@mui/icons-material/MarkEmailReadOutlined';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { Link as RouterLink } from 'react-router-dom';
import { api, errorMessage } from '../api/client';
import AuthShell from '../components/AuthShell';

/** Step 1 of self-service reset: ask for the work email. The answer is the same whether or not it has an account. */
export default function ForgotPasswordPage() {
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<{ email: string }>();

  const onSubmit = async ({ email }: { email: string }) => {
    setError(null);
    try {
      const { data } = await api.post<{ message: string }>('/auth/forgot-password', { email: email.trim().toLowerCase() });
      setSent(data.message);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const back = <Link component={RouterLink} to="/login" underline="hover">Back to sign in</Link>;

  if (sent) {
    return (
      <AuthShell title="Check your email">
        <Stack alignItems="center" gap={1.5} sx={{ textAlign: 'center', py: 1 }}>
          <MailIcon color="primary" sx={{ fontSize: '2.6rem !important' }} />
          <Typography variant="body2" role="status">{sent}</Typography>
          <Typography variant="caption" color="text.secondary">
            Nothing after a few minutes? Check spam, or ask your administrator to reset your password.
          </Typography>
          <Typography variant="body2" sx={{ mt: 1 }}>{back}</Typography>
        </Stack>
      </AuthShell>
    );
  }

  return (
    <AuthShell title="Reset your password" subtitle="Enter your work email and we'll send you a link to choose a new password.">
      {error && <Alert severity="error" sx={{ mb: 2 }} role="alert">{error}</Alert>}
      <form onSubmit={handleSubmit(onSubmit)} noValidate>
        <Stack gap={2}>
          <TextField label="Email" type="email" autoFocus autoComplete="username"
            {...register('email', {
              required: 'Email is required',
              pattern: { value: /^[^@\s]+@[^@\s]+\.[^@\s]+$/, message: 'Enter a valid email address' },
            })}
            error={!!errors.email} helperText={errors.email?.message} />
          <Button type="submit" variant="contained" size="large" disabled={isSubmitting}
            startIcon={isSubmitting ? <CircularProgress size={16} color="inherit" /> : undefined}>
            {isSubmitting ? 'Sending…' : 'Send reset link'}
          </Button>
        </Stack>
      </form>
      <Typography variant="body2" sx={{ mt: 2.5, textAlign: 'center' }}>{back}</Typography>
    </AuthShell>
  );
}
