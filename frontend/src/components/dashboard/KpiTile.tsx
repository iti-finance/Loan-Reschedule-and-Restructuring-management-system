import { Box, Paper, Skeleton, Stack, Tooltip as MuiTooltip, Typography } from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';
import UpIcon from '@mui/icons-material/ArrowUpward';
import DownIcon from '@mui/icons-material/ArrowDownward';
import FlatIcon from '@mui/icons-material/Remove';
import { ReactNode } from 'react';
import { Area, AreaChart, ResponsiveContainer, Tooltip, TooltipProps } from 'recharts';
import { useChartColors } from '../../chartColors';
import { fmtDate, isoDay, Num, pctChange, toNumber } from '../../utils/format';

export interface Change {
  text: string;
  direction: 'up' | 'down' | 'flat' | 'none';
  tone: 'good' | 'bad' | 'neutral';
}

/**
 * Change from the previous period. ``upIsGood`` null means the direction carries no judgement (e.g. case volume).
 * mode 'pct' = relative change, 'points' = percentage-point difference, 'abs' = plain difference with ``unit``.
 */
export function changeOf(
  cur: Num,
  prev: Num,
  { upIsGood = null, mode = 'pct', unit = '' }: { upIsGood?: boolean | null; mode?: 'pct' | 'points' | 'abs'; unit?: string } = {},
): Change | null {
  if (prev === null || prev === undefined || prev === '' || cur === null || cur === undefined || cur === '') return null;
  let diff: number;
  let text: string;
  if (mode === 'pct') {
    const p = pctChange(cur, prev);
    // nothing to compare with: a plain note, not an upward "growth" badge
    if (p === null) return { text: 'No prior data', direction: 'none', tone: 'neutral' };
    diff = p;
    text = `${Math.abs(p) >= 10 ? Math.abs(p).toFixed(0) : Math.abs(p).toFixed(1)}%`;
  } else {
    diff = toNumber(cur) - toNumber(prev);
    text = `${Math.abs(diff).toFixed(1)}${mode === 'points' ? ' pts' : unit}`;
  }
  const direction = Math.abs(diff) < 0.05 ? 'flat' : diff > 0 ? 'up' : 'down';
  const tone = direction === 'flat' || upIsGood === null ? 'neutral' : (direction === 'up') === upIsGood ? 'good' : 'bad';
  return { text: direction === 'flat' ? 'No change' : text, direction, tone };
}

export interface SparkPoint { month: string; value: number }

export function monthLabel(month: string): string {
  const [y, m] = month.split('-').map(Number);
  return fmtDate(isoDay(new Date(y, m - 1, 1))).slice(3);  // "Sep 2027" (en-IN would give "Sept")
}

interface Props {
  label: string;
  value: string;
  /** Exact value, shown on hover when ``value`` is abbreviated. */
  fullValue?: string;
  icon?: ReactNode;
  change?: Change | null;
  compareLabel?: string;
  caption?: ReactNode;
  spark?: SparkPoint[];
  sparkFormat?: (v: number) => string;
  loading?: boolean;
  size?: 'hero' | 'compact';
}

function ChangeBadge({ change, compareLabel }: { change: Change; compareLabel?: string }) {
  const theme = useTheme();
  const color = { good: theme.palette.success.main, bad: theme.palette.error.main, neutral: theme.palette.text.secondary }[change.tone];
  const none = change.direction === 'none';
  const Icon = { up: UpIcon, down: DownIcon, flat: FlatIcon, none: FlatIcon }[change.direction];
  const pill = (
    <Stack direction="row" alignItems="center" sx={{
      color, bgcolor: alpha(color, 0.1), borderRadius: 1, px: 0.75, py: 0.125, fontWeight: 600, fontSize: '0.75rem',
    }}>
      <Icon sx={{ fontSize: '0.9rem !important', mr: 0.25 }} />
      {change.text}
    </Stack>
  );
  return (
    <Stack direction="row" alignItems="center" gap={0.75} sx={{ minHeight: 22 }}>
      {/* nothing to compare with: one short pill, the full reason on hover */}
      {none ? (
        <MuiTooltip title={`No proposals in the ${compareLabel ? compareLabel.replace(/^vs /, '') : 'previous period'} to compare with`}>
          {pill}
        </MuiTooltip>
      ) : pill}
      {!none && compareLabel && <Typography variant="caption" color="text.secondary">{compareLabel}</Typography>}
    </Stack>
  );
}

function SparkTooltip({ active, payload, format }: TooltipProps<number, string> & { format: (v: number) => string }) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload as SparkPoint;
  return (
    <Paper sx={{ px: 1, py: 0.5, boxShadow: 2 }}>
      <Typography variant="caption" color="text.secondary">{monthLabel(p.month)}</Typography>
      <Typography variant="body2" sx={{ fontWeight: 600 }}>{format(p.value)}</Typography>
    </Paper>
  );
}

function Sparkline({ data, format }: { data: SparkPoint[]; format: (v: number) => string }) {
  const theme = useTheme();
  const { muted } = useChartColors();
  const last = data.length - 1;
  return (
    <>
    <Box sx={{ height: 44, mt: 1 }} aria-label={`Monthly, ${monthLabel(data[0].month)} to ${monthLabel(data[last].month)}`} role="img">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 6, right: 6, bottom: 2, left: 6 }}>
          <Tooltip content={<SparkTooltip format={format} />} cursor={{ stroke: muted, strokeDasharray: '2 2' }}
            wrapperStyle={{ zIndex: 2 }} allowEscapeViewBox={{ x: true, y: true }} />
          <Area type="monotone" dataKey="value" stroke={muted} strokeWidth={2} fill={alpha(muted, 0.18)}
            isAnimationActive={false}
            activeDot={{ r: 4, fill: theme.palette.primary.main, stroke: theme.palette.background.paper, strokeWidth: 2 }}
            dot={(props: { cx?: number; cy?: number; index?: number }) =>
              props.index === last && props.cx !== undefined && props.cy !== undefined ? (
                <circle key="last" cx={props.cx} cy={props.cy} r={3.5} fill={theme.palette.primary.main}
                  stroke={theme.palette.background.paper} strokeWidth={2} />
              ) : (
                <g key={`d${props.index}`} />
              )} />
        </AreaChart>
      </ResponsiveContainer>
    </Box>
    {/* the span the line covers; hover the line for each month's value */}
    <Stack direction="row" justifyContent="space-between" aria-hidden sx={{ px: 0.75, fontSize: 10.5, color: 'text.secondary', lineHeight: 1.2 }}>
      <span>{monthLabel(data[0].month)}</span>
      <span>{monthLabel(data[last].month)}</span>
    </Stack>
    </>
  );
}

/** A headline number with its change against the previous period and a 12-month trend. */
export default function KpiTile({
  label, value, fullValue, icon, change, compareLabel, caption, spark, sparkFormat = String, loading, size = 'hero',
}: Props) {
  const theme = useTheme();
  const hero = size === 'hero';
  return (
    <Paper className="print-keep" sx={{ p: hero ? 2 : 1.5, height: '100%', borderRadius: 1.5, display: 'flex', flexDirection: 'column' }}>
      <Stack direction="row" alignItems="center" gap={1}>
        {icon && (
          <Box sx={{
            width: 30, height: 30, borderRadius: 1, display: 'grid', placeItems: 'center',
            color: 'primary.main', bgcolor: alpha(theme.palette.primary.main, 0.08),
          }}>{icon}</Box>
        )}
        <Typography variant="body2" color="text.secondary" sx={{ fontWeight: 500 }}>{label}</Typography>
      </Stack>
      {loading ? (
        <>
          <Skeleton width="55%" height={hero ? 48 : 32} />
          <Skeleton width="40%" />
          {hero && <Skeleton variant="rounded" height={44} sx={{ mt: 1 }} />}
        </>
      ) : (
        <>
          <MuiTooltip title={fullValue && fullValue !== value ? fullValue : ''} placement="top-start">
            <Typography sx={{ fontSize: hero ? '2rem' : '1.35rem', fontWeight: 600, lineHeight: 1.2, mt: 1, mb: 0.5, width: 'fit-content' }}>
              {value}
            </Typography>
          </MuiTooltip>
          {change && <ChangeBadge change={change} compareLabel={compareLabel} />}
          {caption && <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 0.5 }}>{caption}</Typography>}
          {spark && spark.length > 1 && <Box sx={{ mt: 'auto' }}><Sparkline data={spark} format={sparkFormat} /></Box>}
        </>
      )}
    </Paper>
  );
}
