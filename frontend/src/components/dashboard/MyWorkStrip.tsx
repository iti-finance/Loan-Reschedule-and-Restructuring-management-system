import { Box, Button, ButtonBase, Paper, Stack, Tooltip, Typography } from '@mui/material';
import { useAuth } from '../../auth/AuthContext';
import { alpha, useTheme } from '@mui/material/styles';
import DoneIcon from '@mui/icons-material/TaskAltOutlined';
import ChevronIcon from '@mui/icons-material/ChevronRight';
import { useNavigate } from 'react-router-dom';
import type { Dashboard } from '../../api/types';
import { num } from '../../utils/format';

/** What each queue holds, on hover. The two after-approval queues overlap on purpose: LMS implementation does
 *  not wait for the borrower-signed copy, which may still arrive after implementation. */
const HINTS: Record<string, string> = {
  returned_to_me: 'Proposals a checker sent back to you for correction.',
  my_drafts: 'Your proposals not yet submitted for checking.',
  my_to_communicate: 'Your approved proposals still to be communicated to the borrower.',
  my_signed_copy: 'Your communicated or implemented proposals still without the borrower-signed copy. '
    + 'This runs alongside LMS implementation: implementation does not wait for the signed copy.',
  to_check: 'Submitted proposals waiting for a checker (not your own).',
  to_approve: 'Checked proposals ready for your decision (not your own).',
  to_implement: 'Communicated proposals to record in the LMS. They can be implemented before the signed copy arrives, '
    + 'so many also appear under "Signed copy to upload".',
};

/**
 * The signed-in user's own queues, shown first: makers see their drafts and returned proposals, checkers and
 * approvers their queues. Not affected by the dashboard filters.
 */
export default function MyWorkStrip({ items, portfolioOpen = 0, onShowAttention }: {
  items?: Dashboard['my_work'];
  /** Open items in "Needs attention" across the portfolio (not only this user's). */
  portfolioOpen?: number;
  onShowAttention?: () => void;
}) {
  const theme = useTheme();
  const nav = useNavigate();
  const { can } = useAuth();
  if (!items?.length) return null;
  const open = items.filter((i) => i.count > 0);
  const accent = theme.palette.primary.main;
  const reviewer = can('workflow:check') || can('workflow:approve');

  return (
    <Paper className="no-print" sx={{ p: 1.5, mb: 2, borderRadius: 1.5, bgcolor: alpha(accent, 0.04) }}>
      <Stack direction="row" alignItems="center" gap={1.5} flexWrap="wrap">
        <Stack sx={{ mr: 0.5 }}>
          <Typography variant="subtitle1" sx={{ fontWeight: 600, lineHeight: 1.3 }}>Assigned to you</Typography>
          {/* so a change of period or branch below is not expected to move these counts */}
          <Typography variant="caption" color="text.secondary" sx={{ lineHeight: 1.2 }}>Your queues · all dates</Typography>
        </Stack>
        {open.length === 0 ? (
          <>
            <Stack direction="row" alignItems="center" gap={0.75} sx={{ color: 'success.main' }}>
              <DoneIcon />
              <Typography variant="body2" color="text.secondary">
                Your queues are clear
                {reviewer && <> · proposals you created yourself never appear in your review queues</>}
              </Typography>
            </Stack>
            {portfolioOpen > 0 && onShowAttention && (
              <Button size="small" onClick={onShowAttention} sx={{ ml: 'auto' }}>
                {num(portfolioOpen)} open across the portfolio — see Needs attention
              </Button>
            )}
          </>
        ) : (
          open.map((i) => (
            <Tooltip key={i.key} title={<>
              {HINTS[i.key] ?? i.label}
              {!!i.overdue && <><br />{num(i.overdue)} waiting in this queue for more than 7 days.</>}
            </>}>
            <ButtonBase disabled={!i.count}
              onClick={() => nav(`/simulations?${new URLSearchParams(i.link).toString()}`)}
              aria-label={`${i.label}: ${i.count}${i.overdue ? `, ${i.overdue} waiting more than 7 days` : ''}`}
              sx={{
                display: 'flex', alignItems: 'center', gap: 1, pl: 1, pr: 0.5, py: 0.5, borderRadius: 1.5, border: 1,
                borderColor: i.count ? alpha(accent, 0.3) : 'divider', bgcolor: 'background.paper',
                opacity: i.count ? 1 : 0.55, '&:hover': { borderColor: accent },
              }}>
              <Box sx={{
                minWidth: 26, px: 0.75, borderRadius: 1, textAlign: 'center', fontWeight: 700, fontSize: '0.8rem',
                color: i.count ? 'primary.contrastText' : 'text.secondary', bgcolor: i.count ? 'primary.main' : 'action.hover',
              }}>{num(i.count)}</Box>
              <Typography variant="body2" sx={{ fontWeight: i.count ? 500 : 400 }}>{i.label}</Typography>
              {/* ochre = warning in this palette; only when something has waited past the limit */}
              {!!i.overdue && (
                <Box component="span" sx={{
                  fontSize: '0.75rem', fontWeight: 600, color: 'warning.main', px: 0.75, borderRadius: 1,
                  bgcolor: alpha(theme.palette.warning.main, 0.12), whiteSpace: 'nowrap',
                }}>{num(i.overdue)} overdue</Box>
              )}
              <ChevronIcon sx={{ color: 'text.disabled', visibility: i.count ? 'visible' : 'hidden' }} />
            </ButtonBase>
            </Tooltip>
          ))
        )}
      </Stack>
    </Paper>
  );
}
