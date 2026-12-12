import { Alert, Box, Button, CircularProgress, Link, Stack, TextField, Typography } from '@mui/material';
import SentIcon from '@mui/icons-material/ForwardToInboxOutlined';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { Link as RouterLink } from 'react-router-dom';
import { api, errorMessage } from '../api/client';
import AuthShell from '../components/AuthShell';

interface Form { full_name: string; email: string; employee_code: string; designation: string; branch: string; note: string }

/** "New here? Request access": an administrator reviews the request and decides the role; nothing is created now. */
export default function RequestAccessPage() {
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<Form>();
  const back = <Link component={RouterLink} to="/login" underline="hover">Back to sign in</Link>;

  const onSubmit = async (f: Form) => {
    setError(null);
    try {
      const { data } = await api.post<{ message: string }>('/auth/request-access', {
        full_name: f.full_name.trim(), email: f.email.trim().toLowerCase(), employee_code: f.employee_code,
        designation: f.designation, branch: f.branch, note: f.note,
      });
      setSent(data.message);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  if (sent) {
    return (
      <AuthShell title="Request sent">
        <Stack alignItems="center" gap={1.5} sx={{ textAlign: 'center', py: 1 }}>
          <SentIcon color="primary" sx={{ fontSize: '2.6rem !important' }} />
          <Typography variant="body2" role="status">{sent}</Typography>
          <Typography variant="body2" sx={{ mt: 1 }}>{back}</Typography>
        </Stack>
      </AuthShell>
    );
  }

  return (
    <AuthShell title="Request access" subtitle="An administrator reviews every request and decides your role and branch.">
      {error && <Alert severity="error" sx={{ mb: 2 }} role="alert">{error}</Alert>}
      <form onSubmit={handleSubmit(onSubmit)} noValidate>
        <Stack gap={1.75}>
          <TextField label="Full name" autoFocus autoComplete="name" required
            {...register('full_name', { required: 'Full name is required', minLength: { value: 2, message: 'Enter your full name' } })}
            error={!!errors.full_name} helperText={errors.full_name?.message} />
          <TextField label="Work email" type="email" autoComplete="email" required
            {...register('email', {
              required: 'Work email is required',
              pattern: { value: /^[^@\s]+@[^@\s]+\.[^@\s]+$/, message: 'Enter a valid email address' },
            })}
            error={!!errors.email} helperText={errors.email?.message || 'You will sign in with this email'} />
          <Box sx={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 1.5 }}>
            <TextField label="Employee code" {...register('employee_code', { maxLength: 30 })} />
            <TextField label="Designation" {...register('designation', { maxLength: 100 })} />
          </Box>
          <TextField label="Branch / location" placeholder="e.g. Akola" {...register('branch', { maxLength: 100 })} />
          <TextField label="Note for the administrator (optional)" placeholder="e.g. Reporting manager, team" multiline minRows={2}
            {...register('note', { maxLength: { value: 300, message: 'At most 300 characters' } })}
            error={!!errors.note} helperText={errors.note?.message} />
          <Button type="submit" variant="contained" size="large" disabled={isSubmitting}
            startIcon={isSubmitting ? <CircularProgress size={16} color="inherit" /> : undefined}>
            {isSubmitting ? 'Sending…' : 'Send request'}
          </Button>
        </Stack>
      </form>
      <Typography variant="body2" sx={{ mt: 2.5, textAlign: 'center' }}>Already have an account? {back}</Typography>
    </AuthShell>
  );
}
