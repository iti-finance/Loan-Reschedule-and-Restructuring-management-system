import { Paper, Typography } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { useNavigate } from 'react-router-dom';
import {
  CartesianGrid, Legend, ReferenceLine, Scatter, ScatterChart, Tooltip, TooltipProps, XAxis, YAxis, ZAxis,
} from 'recharts';
import type { Dashboard, ImpactPoint } from '../../api/types';
import { SCHEME_LABEL, useChartColors } from '../../chartColors';
import { inr, inrCompact, num, statusLabel, toNumber } from '../../utils/format';
import ChartCard from './ChartCard';

type Dot = ImpactPoint & { interest: number };

function DotTooltip({ active, payload }: TooltipProps<number, string>) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload as Dot;
  return (
    <Paper sx={{ px: 1.25, py: 0.75, boxShadow: 3 }}>
      <Typography variant="body2" sx={{ fontWeight: 600 }}>{p.ref}</Typography>
      <Typography variant="caption" color="text.secondary" component="div">
        {p.loan_account_number} · {SCHEME_LABEL[p.scheme_type]} · {statusLabel(p.status)}
      </Typography>
      <Typography variant="caption" component="div">EMI cut: <b>{p.emi_reduction_pct}%</b></Typography>
      <Typography variant="caption" component="div">Extra interest over the loan: <b>{inr(p.interest)}</b></Typography>
      <Typography variant="caption" color="text.secondary">Click to open</Typography>
    </Paper>
  );
}

/** ⑤ The borrower's trade-off per proposal: how much the EMI falls against how much more interest is paid. */
export default function ImpactScatter({ impact, totalCases, loading }: {
  impact?: Dashboard['impact']; totalCases?: number; loading?: boolean;
}) {
  const theme = useTheme();
  const c = useChartColors();
  const nav = useNavigate();
  const points: Dot[] = (impact?.points ?? []).map((p) => ({ ...p, interest: toNumber(p.additional_interest) }));
  const capped = impact && totalCases !== undefined && totalCases > points.length;
  const open = (d: unknown) => {
    const p = (d as { payload?: Dot })?.payload;
    if (p) nav(`/simulations/${p.id}`);
  };

  return (
    <ChartCard title="Borrower impact"
      subtitle={`Each dot is a proposal: further right = bigger EMI cut, higher = more extra interest${
        capped ? ` · latest ${num(points.length)} of ${num(totalCases)}` : ''}`}
      loading={loading} empty={!points.length} height={300}>
      <ScatterChart margin={{ top: 8, right: 12, bottom: 8, left: 0 }}>
        <CartesianGrid stroke={c.grid} />
        <XAxis type="number" dataKey="emi_reduction_pct" name="EMI cut" unit="%" tick={c.tick} tickLine={false}
          axisLine={{ stroke: c.grid }} label={{ value: 'EMI cut (%)', position: 'insideBottom', offset: -4, fontSize: 11, fill: c.tick.fill }} />
        <YAxis type="number" dataKey="interest" name="Extra interest" tickFormatter={(v) => inrCompact(v)} tick={c.tick}
          tickLine={false} axisLine={false} width={56} />
        <ZAxis range={[64, 64]} />
        <ReferenceLine y={0} stroke={theme.palette.text.disabled} />
        <Tooltip content={<DotTooltip />} cursor={{ strokeDasharray: '3 3' }} />
        <Legend verticalAlign="top" align="right" height={26} iconType="circle" iconSize={8} />
        {(['RESCHEDULING', 'RESTRUCTURING'] as const).map((s) => (
          <Scatter key={s} name={SCHEME_LABEL[s]} data={points.filter((p) => p.scheme_type === s)} fill={c.scheme[s]}
            fillOpacity={0.85} stroke={theme.palette.background.paper} strokeWidth={1.5} cursor="pointer" onClick={open} />
        ))}
      </ScatterChart>
    </ChartCard>
  );
}
