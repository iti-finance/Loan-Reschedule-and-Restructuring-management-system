import { Box, Paper, Skeleton, Stack, Typography } from '@mui/material';
import InsightsIcon from '@mui/icons-material/InsightsOutlined';
import { ReactElement, ReactNode } from 'react';
import { ResponsiveContainer } from 'recharts';

interface Props {
  title: string;
  subtitle?: string;
  /** Top-right slot, e.g. a toggle or a "View all" link. */
  action?: ReactNode;
  loading?: boolean;
  empty?: boolean;
  emptyText?: string;
  height?: number;
  /** A Recharts chart (wrapped in a ResponsiveContainer), or any element when ``chart`` is false. */
  children: ReactElement;
  chart?: boolean;
}

/** Card frame for every dashboard panel: title, loading skeleton and empty state. */
export default function ChartCard({
  title, subtitle, action, loading, empty, emptyText = 'No proposals match these filters', height = 260, children, chart = true,
}: Props) {
  let body: ReactNode;
  if (loading) body = <Skeleton variant="rounded" height={height} />;
  else if (empty)
    body = (
      <Stack alignItems="center" justifyContent="center" gap={1} sx={{ height, color: 'text.secondary' }}>
        <InsightsIcon sx={{ fontSize: '2rem !important', opacity: 0.5 }} />
        <Typography variant="body2">{emptyText}</Typography>
      </Stack>
    );
  else if (chart) body = <ResponsiveContainer width="100%" height={height}>{children}</ResponsiveContainer>;
  else body = <Box sx={{ minHeight: height }}>{children}</Box>;

  return (
    <Paper className="print-keep" sx={{ p: 2, borderRadius: 1.5, height: '100%' }}>
      <Stack direction="row" alignItems="flex-start" justifyContent="space-between" gap={1} sx={{ mb: 1.5 }}>
        <Box>
          <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>{title}</Typography>
          {subtitle && <Typography variant="caption" color="text.secondary">{subtitle}</Typography>}
        </Box>
        {action}
      </Stack>
      {body}
    </Paper>
  );
}
