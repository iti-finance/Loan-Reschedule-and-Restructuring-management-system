import { Box, Paper, Stack, Typography } from '@mui/material';
import CheckIcon from '@mui/icons-material/CheckCircleOutline';
import LockIcon from '@mui/icons-material/LockOutlined';
import ShieldIcon from '@mui/icons-material/VerifiedUserOutlined';
import { ReactNode } from 'react';

/** Coral lightened for the teal panel: readable at any size (AA 4.5:1), unlike the theme's dark-mode accent (3.8:1). */
const CLARITY = '#F7A68E';
const POINTS = ['Simulate reschedule and restructure options', 'Maker–checker approvals', 'Every action audited'];

/**
 * Split screen for the signed-out pages (sign in, forgot / reset password): a Deep Teal brand panel on the left,
 * the form on ivory on the right. Below the md breakpoint the panel shrinks to a short header strip.
 */
export default function AuthShell({ title, subtitle, children }: { title: string; subtitle?: ReactNode; children: ReactNode }) {
  return (
    // From md up the shell is exactly one screen tall: the brand panel stays put and the form side scrolls on its own.
    // Below md the panel is a header strip and the whole page scrolls normally.
    <Box sx={{
      minHeight: '100vh', height: { md: '100vh' }, overflow: { md: 'hidden' },
      display: 'grid', gridTemplateColumns: { xs: '1fr', md: '45fr 55fr' }, gridTemplateRows: { md: '100%' },
      bgcolor: 'background.default',
    }}>
      <Box component="aside" sx={(t) => ({
        bgcolor: t.palette.mode === 'dark' ? '#0F1E1D' : '#234E4B', color: '#F3ECE9',
        px: { xs: 3, md: 7 }, py: { xs: 2.5, md: 6 }, display: 'flex', flexDirection: 'column',
        justifyContent: { md: 'space-between' }, gap: 2,
      })}>
        <Box>
          <Typography sx={{ fontWeight: 700, letterSpacing: 1, fontSize: { xs: 18, md: 20 }, lineHeight: 1.2 }}>LRMS</Typography>
          <Typography sx={{ fontSize: { xs: 12.5, md: 14 }, opacity: 0.85, mt: 0.25 }}>Loan Restructuring Management System</Typography>
        </Box>
        <Box sx={{ display: { xs: 'none', md: 'block' } }}>
          <Typography component="h2" sx={{ fontSize: 38, fontWeight: 600, lineHeight: 1.15, mb: 4 }}>
            Loan relief,<br />decided with{' '}
            {/* the page's one coral word: #EC6745 is only 2.9:1 on teal, so a light coral step (#F7A68E, 4.8:1) */}
            <Box component="span" sx={{ color: CLARITY }}>clarity.</Box>
          </Typography>
          <Stack gap={1.5} component="ul" sx={{ listStyle: 'none', p: 0, m: 0 }}>
            {POINTS.map((p) => (
              <Stack key={p} component="li" direction="row" alignItems="center" gap={1.25} sx={{ fontSize: 15, opacity: 0.92 }}>
                <CheckIcon sx={{ fontSize: 20, opacity: 0.8 }} /> {p}
              </Stack>
            ))}
          </Stack>
        </Box>
        <Stack direction="row" alignItems="center" gap={1} sx={{ display: { xs: 'none', md: 'flex' }, fontSize: 13, opacity: 0.8 }}>
          <ShieldIcon sx={{ fontSize: 18 }} />
          Simulations never change live LMS loan accounts.
        </Stack>
      </Box>

      {/* Scrolls when the form is taller than the window. Centred with auto margins (not place-items), so a tall
          form is never cut off at the top: it starts at the top and scrolls down to the end. */}
      <Box component="main" sx={{
        display: 'flex', flexDirection: 'column', alignItems: 'center', px: 2, py: { xs: 4, md: 6 },
        overflowY: { md: 'auto' }, minHeight: 0,
      }}>
        <Box sx={{ width: '100%', maxWidth: 360, my: 'auto' }}>
          {/* On the ivory side, not the teal panel: the logo's dark grey bars disappear on teal. */}
          <Box component="img" src={`${import.meta.env.BASE_URL}ITI%20Finance%20Logo.png`} alt="ITI Finance"
            sx={{ height: 32, maxWidth: '100%', width: 'auto', display: 'block', mb: 2.5, ml: { xs: 2.5, sm: 3 } }} />
          {/* the logo's left margin matches this padding, so logo and heading share one edge */}
          <Paper sx={{ p: { xs: 2.5, sm: 3 }, borderRadius: 2 }}>
            <Typography component="h1" variant="h5" sx={{ mb: 0.5 }}>{title}</Typography>
            {subtitle && <Typography variant="body2" color="text.secondary" sx={{ mb: 2.5 }}>{subtitle}</Typography>}
            {children}
          </Paper>
          <Stack direction="row" alignItems="center" gap={0.75} justifyContent="center" sx={{ mt: 2, color: 'text.secondary' }}>
            <LockIcon sx={{ fontSize: 15 }} />
            <Typography variant="caption">Authorised employees only. All activity is logged.</Typography>
          </Stack>
        </Box>
      </Box>
    </Box>
  );
}
