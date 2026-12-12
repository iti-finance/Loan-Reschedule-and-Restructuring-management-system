import { Box, Typography } from '@mui/material';
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { DashboardMonth } from '../../api/types';
import { useChartColors } from '../../chartColors';
import ChartCard from './ChartCard';
import { monthLabel } from './KpiTile';
import { isoDay } from '../../utils/format';

/**
 * ④ Monthly volume by scheme type, with the approval rate on its own chart underneath (same months,
 * shared hover) rather than a second y-axis on the same plot.
 */
/** Every calendar month of the period, with zero rows for months that had no proposals, so a lone bar sits in its
 *  real place on the timeline instead of floating alone. Up to 36 months; "All time" (no start) is left as is. */
export function fillMonths(months: DashboardMonth[], from?: string | null, to?: string | null): DashboardMonth[] {
  if (!from || !months.length) return months;
  const end = (to || isoDay(new Date())).slice(0, 7);
  const byMonth = new Map(months.map((m) => [m.month, m]));
  const blank = Object.fromEntries(Object.keys(months[0]).map((k) => [k, k === 'approval_rate' ? null : 0]));
  const out: DashboardMonth[] = [];
  let [y, m] = from.slice(0, 7).split('-').map(Number);
  for (let i = 0; i < 36; i++) {
    const key = `${y}-${String(m).padStart(2, '0')}`;
    if (key > end) break;
    out.push(byMonth.get(key) ?? ({ ...blank, month: key } as DashboardMonth));
    if (++m > 12) { m = 1; y++; }
  }
  return out;
}

export default function TrendPanel({ months: given = [], from, to, loading }: {
  months?: DashboardMonth[]; from?: string | null; to?: string | null; loading?: boolean;
}) {
  const c = useChartColors();
  const months = fillMonths(given, from, to);
  const active = given.filter((m) => m.cases > 0).length;
  const rate = months.map((m) => ({ month: m.month, rate: m.approval_rate }));
  const hasRate = rate.some((r) => r.rate !== null);
  const xAxis = (hide: boolean) => (
    <XAxis dataKey="month" tickFormatter={monthLabel} tick={c.tick} tickLine={false} axisLine={{ stroke: c.grid }} hide={hide} />
  );

  return (
    <ChartCard title="Monthly trend"
      subtitle={months.length > 1 && active === 1
        ? 'Proposals created each month · all of this period\'s proposals fall in one month'
        : 'Proposals created each month, and the share approved of those decided'}
      loading={loading} empty={!months.length} chart={false} height={300}>
      <Box>
        <ResponsiveContainer width="100%" height={hasRate ? 200 : 290}>
          <BarChart data={months} syncId="dash-trend" margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid stroke={c.grid} vertical={false} />
            {xAxis(hasRate)}
            <YAxis allowDecimals={false} tick={c.tick} tickLine={false} axisLine={false} width={36} />
            <Tooltip labelFormatter={(m) => monthLabel(String(m))} cursor={{ fill: c.cursorFill }} {...c.tooltip} />
            <Legend verticalAlign="top" align="right" height={26} iconType="circle" iconSize={8} />
            <Bar dataKey="rescheduling" name="Rescheduling" stackId="s" fill={c.resch} stroke={c.surface} strokeWidth={1} maxBarSize={40} />
            <Bar dataKey="restructuring" name="Restructuring" stackId="s" fill={c.restr} stroke={c.surface} strokeWidth={1} maxBarSize={40}
              radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
        {hasRate && (
          <>
            <Typography variant="caption" color="text.secondary" sx={{ pl: 1 }}>Approval rate</Typography>
            <ResponsiveContainer width="100%" height={100}>
              <LineChart data={rate} syncId="dash-trend" margin={{ top: 6, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid stroke={c.grid} vertical={false} />
                {xAxis(false)}
                <YAxis domain={[0, 100]} ticks={[0, 50, 100]} tickFormatter={(v) => `${v}%`} tick={c.tick} tickLine={false}
                  axisLine={false} width={36} />
                <Tooltip labelFormatter={(m) => monthLabel(String(m))} {...c.tooltip}
                  formatter={(v) => (v === null || v === undefined ? 'No decisions' : `${v}%`)} />
                <Line dataKey="rate" name="Approval rate" stroke={c.benefit} strokeWidth={2}
                  dot={{ r: 3 }} activeDot={{ r: 5, stroke: c.surface, strokeWidth: 2 }} connectNulls={false} />
              </LineChart>
            </ResponsiveContainer>
          </>
        )}
      </Box>
    </ChartCard>
  );
}
