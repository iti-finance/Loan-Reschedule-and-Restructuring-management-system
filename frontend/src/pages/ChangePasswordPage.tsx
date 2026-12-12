import { Alert, Box, Button, Paper, Stack, Typography } from '@mui/material';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { useNavigate } from 'react-router-dom';
import { api, errorMessage } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import PasswordField from '../components/PasswordField';

interface Form { current_password: string; new_password: string; confirm: string }

export default function ChangePasswordPage() {
  const { mustChangePassword, setMustChangePassword } = useAuth();
  const nav = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, watch, formState: { errors, isSubmitting } } = useForm<Form>();

  const onSubmit = async (f: Form) => {
    setError(null);
    try {
      await api.post('/auth/change-password', { current_password: f.current_password, new_password: f.new_password });
      setMustChangePassword(false);
      nav('/', { replace: true });
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  return (
    <Box sx={{ minHeight: '80vh', display: 'grid', placeItems: 'center' }}>
      <Paper sx={{ p: 4, width: 420 }}>
        <Typography variant="h6" gutterBottom>Change password</Typography>
        {mustChangePassword && <Alert severity="warning" sx={{ mb: 2 }}>You must change your password before continuing.</Alert>}
        {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}
        <form onSubmit={handleSubmit(onSubmit)} noValidate>
          <Stack gap={2}>
            <PasswordField label="Current password" {...register('current_password', { required: 'Required' })}
              error={!!errors.current_password} helperText={errors.current_password?.message} />
            <PasswordField label="New password"
              {...register('new_password', { required: 'Required', minLength: { value: 8, message: 'At least 8 characters' } })}
              error={!!errors.new_password}
              helperText={errors.new_password?.message || 'Min 8 chars with upper, lower, digit and special character'} />
            <PasswordField label="Confirm new password"
              {...register('confirm', { validate: (v) => v === watch('new_password') || 'Passwords do not match' })}
              error={!!errors.confirm} helperText={errors.confirm?.message} />
            <Button type="submit" variant="contained" disabled={isSubmitting}>Update password</Button>
          </Stack>
        </form>
      </Paper>
    </Box>
  );
}
