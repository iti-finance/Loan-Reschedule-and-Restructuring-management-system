import { Box, ButtonBase, Stack, Tooltip, Typography } from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';
import ErrorIcon from '@mui/icons-material/ErrorOutline';
import WarningIcon from '@mui/icons-material/WarningAmberOutlined';
import InfoIcon from '@mui/icons-material/InfoOutlined';
import DoneIcon from '@mui/icons-material/CheckCircleOutline';
import ChevronIcon from '@mui/icons-material/ChevronRight';
import { useNavigate } from 'react-router-dom';
import type { DashboardAction } from '../../api/types';
import { num } from '../../utils/format';
import ChartCard from './ChartCard';
import { proposalsLink } from './drilldown';

const ORDER = { error: 0, warning: 1, info: 2 } as const;
/** What each rule checks (same rules as _attention_conditions in backend app/services/reports.py). */
const RULE_HELP: Record<string, string> = {
  stale_approvals: 'Submitted or under review, and submitted more than 7 days ago.',
  awaiting_signed_copy: 'Communicated to borrower or already implemented in the LMS, with no borrower-signed copy uploaded yet.',
  ready_to_implement: 'Communicated to borrower: the change can be recorded in the LMS (the signed copy may follow).',
  lms_mismatch: 'Implemented, and LMS data dated after the implementation shows a maturity date different from the approved one.',
  drafts_with_violations: 'Drafts with a blocking policy violation: they cannot be submitted until it is corrected.',
};
const SEVERITY_TEXT = { error: 'Error', warning: 'Warning', info: 'Info' } as const;

interface Props {
  actions?: DashboardAction[];
  params: Record<string, string>;
  loading?: boolean;
}

/** ③ Open work that needs someone to act. Ignores the period: what is due is due however old it is. */
export default function ActionCentre({ actions = [], params, loading }: Props) {
  const theme = useTheme();
  const nav = useNavigate();
  const sorted = [...actions].sort((a, b) => Number(b.count > 0) - Number(a.count > 0) || ORDER[a.severity] - ORDER[b.severity]);
  const open = actions.reduce((s, a) => s + a.count, 0);
  const icons = { error: ErrorIcon, warning: WarningIcon, info: InfoIcon };

  return (
    <ChartCard title="Needs attention" subtitle="Whole portfolio · all dates" loading={loading} chart={false} height={230}>
      {open === 0 ? (
        <Stack alignItems="center" justifyContent="center" gap={1} sx={{ height: 230, color: 'success.main' }}>
          <DoneIcon sx={{ fontSize: '2.2rem !important' }} />
          <Typography variant="body2" color="text.secondary">Nothing needs attention right now</Typography>
        </Stack>
      ) : (
        <Stack gap={0.75}>
          {sorted.map((a) => {
            const color = theme.palette[a.severity].main;
            const Icon = icons[a.severity];
            const active = a.count > 0;
            return (
              <Tooltip key={a.key} title={RULE_HELP[a.key] ? `Rule: ${RULE_HELP[a.key]}` : ''} placement="top-start" enterDelay={300}>
              <span>
              <ButtonBase disabled={!active}
                onClick={() => nav(proposalsLink(params, { attention: a.key }, { withDates: false }))}
                aria-label={`${SEVERITY_TEXT[a.severity]}: ${a.label}, ${a.count}`}
                sx={{
                  width: '100%', display: 'flex', alignItems: 'center', gap: 1.25, px: 1.25, py: active ? 1 : 0.6, borderRadius: 1.5, textAlign: 'left',
                  border: 1, borderColor: active ? alpha(color, 0.35) : 'transparent',
                  bgcolor: active ? alpha(color, 0.05) : 'transparent', opacity: active ? 1 : 0.45,
                  '&:hover': { bgcolor: alpha(color, 0.1) },
                }}>
                <Icon sx={{ color: active ? color : 'text.disabled' }} />
                <Typography variant="body2" sx={{ flex: 1, fontWeight: active ? 500 : 400 }}>{a.label}</Typography>
                <Box sx={{
                  minWidth: 28, px: 0.75, py: 0.25, borderRadius: 1, textAlign: 'center', fontWeight: 700, fontSize: '0.8rem',
                  color: active ? 'common.white' : 'text.secondary', bgcolor: active ? color : 'action.hover',
                }}>{num(a.count)}</Box>
                <ChevronIcon sx={{ color: 'text.disabled', visibility: active ? 'visible' : 'hidden' }} />
              </ButtonBase>
              </span>
              </Tooltip>
            );
          })}
        </Stack>
      )}
    </ChartCard>
  );
}
