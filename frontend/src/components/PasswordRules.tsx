import { Box, Stack, Typography } from '@mui/material';
import { visuallyHidden } from '@mui/utils';
import DoneIcon from '@mui/icons-material/CheckCircle';
import TodoIcon from '@mui/icons-material/RadioButtonUnchecked';

/** Same rules as password_policy_errors in backend app/core/security.py (minimum length from PASSWORD_MIN_LENGTH). */
export const PASSWORD_RULES: { label: string; test: (p: string) => boolean }[] = [
  { label: 'At least 8 characters', test: (p) => p.length >= 8 },
  { label: 'An uppercase letter', test: (p) => /[A-Z]/.test(p) },
  { label: 'A lowercase letter', test: (p) => /[a-z]/.test(p) },
  { label: 'A digit', test: (p) => /\d/.test(p) },
  { label: 'A special character', test: (p) => /[^A-Za-z0-9]/.test(p) },
];

export const meetsRules = (p: string) => PASSWORD_RULES.every((r) => r.test(p));

/** Live checklist under a new-password field. */
export default function PasswordRules({ value }: { value: string }) {
  return (
    <Stack component="ul" gap={0.25} sx={{ listStyle: 'none', p: 0, m: 0 }} aria-label="Password rules">
      {PASSWORD_RULES.map((r) => {
        const ok = r.test(value);
        const Icon = ok ? DoneIcon : TodoIcon;
        return (
          <Stack key={r.label} component="li" direction="row" alignItems="center" gap={0.75}>
            <Icon sx={{ fontSize: '0.95rem !important', color: ok ? 'success.main' : 'text.disabled' }} />
            <Typography variant="caption" color={ok ? 'text.primary' : 'text.secondary'}>
              {r.label}<Box component="span" sx={visuallyHidden}>{ok ? ' (met)' : ' (not met)'}</Box>
            </Typography>
          </Stack>
        );
      })}
    </Stack>
  );
}
