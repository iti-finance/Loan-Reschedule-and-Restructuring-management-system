import { Box, ButtonBase, Chip, Stack, Typography } from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';
import ChevronIcon from '@mui/icons-material/ChevronRight';
import { Fragment } from 'react';
import { useNavigate } from 'react-router-dom';
import type { Dashboard } from '../../api/types';
import { num, statusLabel } from '../../utils/format';
import ChartCard from './ChartCard';
import { proposalsLink } from './drilldown';

const STAGE_HINT: Record<string, string> = {
  DRAFT: 'With the maker',
  SUBMITTED: 'Checker queue',
  UNDER_REVIEW: 'Checker / approver',
  APPROVED: 'To communicate',
  COMMUNICATED: 'LMS / signed copy',
  IMPLEMENTED: 'Done',
};

/** Whole-number percentages that add up to exactly 100, with every non-empty stage at least 1%:
 *  148 / 1 / 1 shows 98% / 1% / 1% (plain rounding gives 99 + 1 + 1 = 101). */
export function wholeShares(counts: number[]): number[] {
  const total = counts.reduce((s, c) => s + c, 0);
  if (!total) return counts.map(() => 0);
  const raw = counts.map((c) => (c * 100) / total);
  const out = raw.map((r, i) => (counts[i] ? Math.max(1, Math.floor(r)) : 0));
  let left = 100 - out.reduce((s, x) => s + x, 0);
  // hand out what's left by largest remainder; take any excess from the largest shares
  const byRemainder = raw.map((r, i) => [r - out[i], i] as const).sort((a, b) => b[0] - a[0]);
  for (let k = 0; left > 0; k = (k + 1) % byRemainder.length, left--) out[byRemainder[k][1]] += 1;
  while (left < 0) { const i = out.indexOf(Math.max(...out)); out[i] -= 1; left++; }
  return out;
}

interface Props {
  pipeline?: Dashboard['pipeline'];
  params: Record<string, string>;
  loading?: boolean;
}

/** ② Where the period's proposals stand now, stage by stage; each stage opens the matching list. */
export default function PipelinePanel({ pipeline, params, loading }: Props) {
  const theme = useTheme();
  const nav = useNavigate();
  const stages = pipeline?.stages ?? [];
  const total = stages.reduce((s, x) => s + x.count, 0) + (pipeline?.rejected ?? 0);
  const max = Math.max(1, ...stages.map((s) => s.count));
  const accent = theme.palette.primary.main;
  const shares = wholeShares([...stages.map((s) => s.count), pipeline?.rejected ?? 0]);
  // The busiest stage still waiting on someone (not Implemented) is where work piles up.
  const open = stages.filter((s) => s.status !== 'IMPLEMENTED' && s.count > 0);
  const bottleneck = open.length > 1 ? open.reduce((a, b) => (b.count > a.count ? b : a)).status : null;

  return (
    <ChartCard title="Approval pipeline"
      subtitle="Each proposal counted once, at its current stage (shares add up to 100% with rejected) · click a stage to open the list"
      loading={loading} empty={!total} chart={false} height={150}
      action={pipeline && pipeline.rejected > 0 ? (
        <Chip size="small" variant="outlined" label={`${num(pipeline.rejected)} rejected`} clickable
          onClick={() => nav(proposalsLink(params, { status: 'REJECTED' }))} />
      ) : undefined}>
      <Box sx={{
        display: 'grid', alignItems: 'stretch',
        gridTemplateColumns: { xs: '1fr 1fr', sm: 'repeat(3, 1fr)', md: 'repeat(6, minmax(0, 1fr) auto)' },
        columnGap: { xs: 1, md: 0.5 }, rowGap: 1,
      }}>
        {stages.map((s, i) => {
          const share = shares[i];
          const zero = s.count === 0;
          const hot = s.status === bottleneck;
          const warn = theme.palette.warning.main;
          return (
            <Fragment key={s.status}>
              <ButtonBase onClick={() => nav(proposalsLink(params, { status: s.status }))}
                aria-label={`${statusLabel(s.status)}: ${s.count} proposals${hot ? ', largest open stage' : ''}`}
                sx={{
                  display: 'block', textAlign: 'left', p: 1.25, borderRadius: 1.5, border: hot ? 2 : 1,
                  borderColor: hot ? warn : 'divider', bgcolor: hot ? alpha(warn, 0.06) : zero ? 'transparent' : alpha(accent, 0.03),
                  transition: 'all .15s', '&:hover': { borderColor: hot ? warn : accent, bgcolor: alpha(hot ? warn : accent, 0.09) },
                }}>
                <Stack direction="row" alignItems="center" justifyContent="space-between" gap={0.5}>
                  <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 600, display: 'block' }} noWrap>
                    {statusLabel(s.status)}
                  </Typography>
                  {hot && <Typography variant="caption" sx={{ color: 'warning.dark', fontWeight: 600, fontSize: 10.5 }} noWrap>Largest open</Typography>}
                </Stack>
                <Typography sx={{ fontSize: '1.5rem', fontWeight: 600, lineHeight: 1.3, color: zero ? 'text.disabled' : 'text.primary' }}>
                  {num(s.count)}
                </Typography>
                <Box sx={{ height: 4, borderRadius: 2, bgcolor: alpha(accent, 0.1), my: 0.75, overflow: 'hidden' }}>
                  <Box sx={{ height: '100%', width: `${(s.count / max) * 100}%`, bgcolor: hot ? warn : accent, borderRadius: 2 }} />
                </Box>
                <Stack direction="row" justifyContent="space-between" gap={0.5}>
                  <Typography variant="caption" color="text.secondary" noWrap>{STAGE_HINT[s.status]}</Typography>
                  <Typography variant="caption" color="text.secondary">{share}%</Typography>
                </Stack>
              </ButtonBase>
              {i < stages.length - 1 && (
                <Box sx={{ display: { xs: 'none', md: 'grid' }, placeItems: 'center', color: 'text.disabled' }}>
                  <ChevronIcon />
                </Box>
              )}
            </Fragment>
          );
        })}
      </Box>
    </ChartCard>
  );
}
