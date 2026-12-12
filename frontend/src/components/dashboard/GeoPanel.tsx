import { ToggleButton, ToggleButtonGroup } from '@mui/material';
import { useState } from 'react';
import { Bar, BarChart, CartesianGrid, Legend, Tooltip, XAxis, YAxis } from 'recharts';
import type { DashboardGroup } from '../../api/types';
import { useChartColors } from '../../chartColors';
import { num } from '../../utils/format';
import ChartCard from './ChartCard';

const TOP = 10;

interface Props {
  states?: DashboardGroup[];
  products?: DashboardGroup[];
  onState: (name: string) => void;
  onProduct: (id: number) => void;
  loading?: boolean;
}

/** ⑧ Where proposals come from, by state or by product; a bar filters the dashboard to it. */
export default function GeoPanel({ states = [], products = [], onState, onProduct, loading }: Props) {
  const c = useChartColors();
  const [by, setBy] = useState<'state' | 'product'>('state');
  const rows = by === 'state' ? states : products;
  const shown = rows.slice(0, TOP); // already sorted by proposals, most first
  const height = Math.max(220, shown.length * 34 + 60);
  const pick = (d: unknown) => {
    const r = (d as { payload?: DashboardGroup })?.payload;
    if (!r) return;
    if (by === 'state') onState(r.name);
    else if (r.id !== undefined) onProduct(r.id);
  };

  return (
    <ChartCard title={by === 'state' ? 'Proposals by state' : 'Proposals by product'}
      subtitle={`Click a bar to filter the dashboard${rows.length > TOP ? ` · top ${TOP} of ${rows.length}` : ''}`}
      loading={loading} empty={!rows.length} height={height}
      action={(
        <ToggleButtonGroup size="small" exclusive value={by} onChange={(_, v) => v && setBy(v)} aria-label="Group by">
          <ToggleButton value="state" sx={{ px: 1.25, py: 0.25 }}>State</ToggleButton>
          <ToggleButton value="product" sx={{ px: 1.25, py: 0.25 }}>Product</ToggleButton>
        </ToggleButtonGroup>
      )}>
      <BarChart data={shown} layout="vertical" margin={{ top: 0, right: 12, bottom: 0, left: 0 }} barCategoryGap="28%">
        <CartesianGrid stroke={c.grid} horizontal={false} />
        <XAxis type="number" allowDecimals={false} tick={c.tick} tickLine={false} axisLine={false} />
        <YAxis type="category" dataKey="name" width={120} tick={c.tick} tickLine={false} axisLine={{ stroke: c.grid }} />
        <Tooltip cursor={{ fill: c.cursorFill }} formatter={(v) => num(Number(v))} {...c.tooltip} />
        <Legend verticalAlign="top" align="right" height={26} iconType="circle" iconSize={8} />
        <Bar dataKey="rescheduling" name="Rescheduling" stackId="s" fill={c.resch} stroke={c.surface}
          strokeWidth={1} cursor="pointer" onClick={pick} />
        <Bar dataKey="restructuring" name="Restructuring" stackId="s" fill={c.restr} stroke={c.surface}
          strokeWidth={1} radius={[0, 4, 4, 0]} cursor="pointer" onClick={pick} />
      </BarChart>
    </ChartCard>
  );
}
