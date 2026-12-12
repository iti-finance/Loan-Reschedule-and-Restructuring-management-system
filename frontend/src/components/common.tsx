import { Alert, Box, Chip, IconButton, Paper, Stack, Tooltip, Typography } from '@mui/material';
import BackIcon from '@mui/icons-material/ArrowBack';
import CopyIcon from '@mui/icons-material/ContentCopy';
import InfoIcon from '@mui/icons-material/InfoOutlined';
import { ReactNode, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { statusLabel } from '../utils/format';

/** `back`: show a back arrow. It returns to the previous page in this tab's history,
 *  or to the given fallback path when the page was opened directly (new tab, bookmark). */
export function PageHeader({ title, subtitle, actions, back }: { title: string; subtitle?: ReactNode; actions?: ReactNode; back?: string }) {
  const nav = useNavigate();
  const goBack = () => {
    const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0;
    if (idx > 0) nav(-1);
    else if (back) nav(back);
  };
  return (
    <Stack direction="row" alignItems="center" justifyContent="space-between" sx={{ mb: 2, gap: 2, flexWrap: 'wrap' }}>
      <Stack direction="row" alignItems="center" gap={1}>
        {back && (
          <Tooltip title="Back">
            <IconButton onClick={goBack} aria-label="Back" edge="start"><BackIcon /></IconButton>
          </Tooltip>
        )}
        <Box>
          <Typography variant="h5">{title}</Typography>
          {subtitle && (typeof subtitle === 'string'
            ? <Typography color="text.secondary" variant="body2">{subtitle}</Typography>
            : <Box sx={{ mt: 0.5 }}>{subtitle}</Box>)}
        </Box>
      </Stack>
      <Stack direction="row" gap={1} flexWrap="wrap">{actions}</Stack>
    </Stack>
  );
}

export function ErrorAlert({ error }: { error?: string | null }) {
  if (!error) return null;
  // Filled (solid) so a blocking error stands out from the page; the pale standard alert was easy to miss.
  return <Alert severity="error" variant="filled" sx={{ mb: 2, whiteSpace: 'pre-line', fontWeight: 500 }}>{error}</Alert>;
}

const STATUS_COLORS: Record<string, 'default' | 'info' | 'warning' | 'success' | 'error' | 'primary' | 'secondary'> = {
  DRAFT: 'default', SUBMITTED: 'info', UNDER_REVIEW: 'warning', APPROVED: 'success', REJECTED: 'error',
  COMMUNICATED: 'primary', IMPLEMENTED: 'secondary', VALIDATED: 'info', PROCESSING: 'warning', COMPLETED: 'success',
  FAILED: 'error', ACTIVE: 'success', RETIRED: 'default', QUEUED: 'info', RUNNING: 'warning',
};

export function StatusChip({ status }: { status: string }) {
  return <Chip size="small" label={statusLabel(status)} color={STATUS_COLORS[status] || 'default'} />;
}

export function StatCard({ label, value, hint, color }: { label: string; value: ReactNode; hint?: string; color?: string }) {
  return (
    <Paper sx={{ p: 2, height: '100%' }}>
      <Typography variant="body2" color="text.secondary">{label}</Typography>
      <Typography variant="h5" sx={{ mt: 0.5, color }}>{value}</Typography>
      {hint && <Typography variant="caption" color="text.secondary">{hint}</Typography>}
    </Paper>
  );
}

/** Responsive CSS grid without depending on MUI Grid API versions.
 *  `cols`: a fixed column count on wide screens (2 on tablets, 1 on phones), so rows line up across cards. */
export function GridBox({ min = 220, gap = 2, cols, children }: { min?: number; gap?: number; cols?: number; children: ReactNode }) {
  const template = cols
    ? { xs: '1fr', sm: `repeat(${Math.min(cols, 2)}, minmax(0, 1fr))`, md: `repeat(${cols}, minmax(0, 1fr))` }
    : `repeat(auto-fill, minmax(${min}px, 1fr))`;
  return <Box sx={{ display: 'grid', gap, gridTemplateColumns: template }}>{children}</Box>;
}

/** Label with an optional ⓘ tooltip explaining a term (DPD, POS, SMA-0...). */
export function HelpLabel({ label, help }: { label: ReactNode; help?: ReactNode }) {
  return (
    <Typography variant="caption" color="text.secondary" component="div" sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
      {label}
      {help && (
        <Tooltip title={help}>
          <InfoIcon sx={{ fontSize: 13, cursor: 'help' }} aria-label={typeof help === 'string' ? help : undefined} />
        </Tooltip>
      )}
    </Typography>
  );
}

export function Field({ label, value, help }: { label: string; value: ReactNode; help?: ReactNode }) {
  return (
    <Box sx={{ minWidth: 0 }}>
      <HelpLabel label={label} help={help} />
      <Typography variant="body2" component="div" sx={{ fontWeight: 500 }}>{value ?? '-'}</Typography>
    </Box>
  );
}

/** Small copy-to-clipboard icon to sit beside an identifier. */
export function CopyButton({ text, label }: { text?: string | null; label: string }) {
  const [copied, setCopied] = useState(false);
  if (!text) return null;
  const copy = () => navigator.clipboard?.writeText(text).then(() => {
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  });
  return (
    <Tooltip title={copied ? 'Copied' : `Copy ${label}`}>
      <IconButton size="small" onClick={copy} aria-label={`Copy ${label}`} sx={{ p: 0.25, ml: 0.5, verticalAlign: 'middle' }}>
        <CopyIcon sx={{ fontSize: 14 }} />
      </IconButton>
    </Tooltip>
  );
}
