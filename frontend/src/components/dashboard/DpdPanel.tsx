import { useNavigate } from 'react-router-dom';
import { Bar, BarChart, CartesianGrid, Legend, Tooltip, XAxis, YAxis } from 'recharts';
import type { DashboardGroup } from '../../api/types';
import { useChartColors } from '../../chartColors';
import { num } from '../../utils/format';
import ChartCard from './ChartCard';
import { proposalsLink } from './drilldown';

const LABEL: Record<string, string> = { '0': 'Current', '1-30': '1–30', '31-60': '31–60', '61-90': '61–90', '90+': '90+' };

/** ⑥ Credit-risk mix: proposals by the loan's current days past due; a bar opens the matching list. */
export default function DpdPanel({ rows = [], params, loading }: {
  rows?: DashboardGroup[]; params: Record<string, string>; loading?: boolean;
}) {
  const c = useChartColors();
  const nav = useNavigate();
  const total = rows.reduce((s, r) => s + r.cases, 0);
  const late = rows.filter((r) => ['31-60', '61-90', '90+'].includes(r.name)).reduce((s, r) => s + r.cases, 0);
  const data = rows.map((r) => ({ ...r, label: LABEL[r.name] ?? r.name }));
  const open = (d: unknown) => {
    const name = (d as { payload?: DashboardGroup })?.payload?.name;
    if (name) nav(proposalsLink(params, { dpd_bucket: name }));
  };

  return (
    <ChartCard title="Risk mix by DPD"
      subtitle={total ? `Loan's current days past due · ${Math.round((late * 100) / total)}% are more than 30 days late`
        : "Loan's current days past due"}
      loading={loading} empty={!total} height={300}>
      <BarChart data={data} margin={{ top: 8, right: 8, bottom: 8, left: 0 }}>
        <CartesianGrid stroke={c.grid} vertical={false} />
        <XAxis dataKey="label" tick={c.tick} tickLine={false} axisLine={{ stroke: c.grid }}
          label={{ value: 'Days past due', position: 'insideBottom', offset: -4, fontSize: 11, fill: c.tick.fill }} />
        <YAxis allowDecimals={false} tick={c.tick} tickLine={false} axisLine={false} width={36} />
        <Tooltip cursor={{ fill: c.cursorFill }} formatter={(v) => num(Number(v))} {...c.tooltip}
          labelFormatter={(l) => `${l} DPD · click to open`} />
        <Legend verticalAlign="top" align="right" height={26} iconType="circle" iconSize={8} />
        <Bar dataKey="rescheduling" name="Rescheduling" stackId="s" fill={c.resch} stroke={c.surface}
          strokeWidth={1} maxBarSize={48} cursor="pointer" onClick={open} />
        <Bar dataKey="restructuring" name="Restructuring" stackId="s" fill={c.restr} stroke={c.surface}
          strokeWidth={1} maxBarSize={48} radius={[4, 4, 0, 0]} cursor="pointer" onClick={open} />
      </BarChart>
    </ChartCard>
  );
}
