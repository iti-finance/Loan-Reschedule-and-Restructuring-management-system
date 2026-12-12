import { Box, LinearProgress } from '@mui/material';
import CasesIcon from '@mui/icons-material/AssignmentOutlined';
import PendingIcon from '@mui/icons-material/HourglassEmptyOutlined';
import ReliefIcon from '@mui/icons-material/SavingsOutlined';
import OverdueIcon from '@mui/icons-material/AccountBalanceWalletOutlined';
import axios from 'axios';
import { useEffect, useRef, useState } from 'react';
import { api, errorMessage } from '../api/client';
import type { Dashboard, DashboardMonth } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { useColorMode } from '../ColorMode';
import MyWorkStrip from '../components/dashboard/MyWorkStrip';
import { ErrorAlert, PageHeader } from '../components/common';
import ActionCentre from '../components/dashboard/ActionCentre';
import BranchLeaderboard from '../components/dashboard/BranchLeaderboard';
import DpdPanel from '../components/dashboard/DpdPanel';
import FilterBar, { DashboardTools } from '../components/dashboard/FilterBar';
import GeoPanel from '../components/dashboard/GeoPanel';
import ImpactScatter from '../components/dashboard/ImpactScatter';
import KpiTile, { changeOf, SparkPoint } from '../components/dashboard/KpiTile';
import PipelinePanel from '../components/dashboard/PipelinePanel';
import TrendPanel from '../components/dashboard/TrendPanel';
import { DashboardFilters, useDashboardFilters } from '../components/dashboard/useDashboardFilters';
import { fmtDate, inr, inrCompact, num, toNumber } from '../utils/format';

const spark = (rows: DashboardMonth[], key: keyof DashboardMonth): SparkPoint[] =>
  rows.map((r) => ({ month: r.month, value: toNumber(r[key] as string | number) }));

function periodText(d: Dashboard | null): string {
  if (!d?.period.date_from) return 'All time';
  return `${fmtDate(d.period.date_from)} – ${d.period.date_to ? fmtDate(d.period.date_to) : 'today'}`;
}

function compareText(d: Dashboard | null, f: DashboardFilters): string | undefined {
  const { previous_from: from, previous_to: to } = d?.period ?? {};
  if (!from || !to) return undefined;
  if (f.period === '12m') return 'vs previous 12 months';
  const days = Math.round((new Date(to).getTime() - new Date(from).getTime()) / 86_400_000) + 1;
  return `vs previous ${days} days`;
}

export default function DashboardPage() {
  const { filters, update, reset, params, paramsKey } = useDashboardFilters();
  const branchLocked = Boolean(useAuth().user?.role.branch_restricted);
  const { printLight } = useColorMode();
  const [data, setData] = useState<Dashboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api.get<Dashboard>('/dashboard', { params, signal: ctrl.signal })
      .then((r) => setData(r.data))
      .catch((e) => { if (!axios.isCancel(e)) setError(errorMessage(e)); })
      .finally(() => { if (!ctrl.signal.aborted) setLoading(false); });
    return () => ctrl.abort();
    // paramsKey stands for params; it changes only when the filters (or the calendar day) do
  }, [paramsKey, reload]);

  const first = !data;
  const cur = data?.kpis.current;
  const prev = data?.kpis.previous;
  const vs = compareText(data, filters);
  const sp = data?.sparkline ?? [];
  const stale = data?.actions.find((a) => a.key === 'stale_approvals')?.count ?? 0;
  const attentionOpen = data?.actions.reduce((s, a) => s + a.count, 0) ?? 0;
  const attentionRef = useRef<HTMLDivElement>(null);

  return (
    <Box>
      <PageHeader title="Dashboard" subtitle={`Relief proposals · ${periodText(data)}`}
        actions={<DashboardTools onRefresh={() => setReload((n) => n + 1)} onExport={data ? printLight : undefined}
          updatedAt={data?.generated_at} busy={loading} />} />
      <MyWorkStrip items={data?.my_work} portfolioOpen={attentionOpen}
        onShowAttention={() => attentionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })} />
      <FilterBar filters={filters} onChange={update} onReset={reset} />
      <ErrorAlert error={error} />
      <Box className="no-print" sx={{ height: 4, mb: 1 }}>{loading && !first && <LinearProgress />}</Box>

      <Box sx={{ opacity: loading && !first ? 0.6 : 1, transition: 'opacity .2s' }}>
        {/* ① Headline KPIs */}
        <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', lg: 'repeat(4, 1fr)' } }}>
          <KpiTile label="Proposals" icon={<CasesIcon />} loading={first} value={num(cur?.cases)}
            change={changeOf(cur?.cases, prev?.cases)} compareLabel={vs}
            caption={cur && `${num(cur.rescheduling)} rescheduling · ${num(cur.restructuring)} restructuring`}
            spark={spark(sp, 'cases')} sparkFormat={(v) => `${num(v)} proposals`} />
          {/* a queue, not a flow: its age matters, not a comparison with the previous period */}
          <KpiTile label="Awaiting approval" icon={<PendingIcon />} loading={first} value={num(cur?.pending)}
            caption={stale ? <Box component="span" sx={{ color: 'warning.main', fontWeight: 600 }}>{stale} waiting more than 7 days</Box>
              : 'None waiting more than 7 days'}
            /* no sparkline: a live queue count, not a monthly trend */ />
          <KpiTile label="Total monthly EMI relief" icon={<ReliefIcon />} loading={first}
            value={inrCompact(cur?.emi_relief)} fullValue={inr(cur?.emi_relief)}
            change={changeOf(cur?.emi_relief, prev?.emi_relief, { upIsGood: true })} compareLabel={vs}
            caption={cur && `Combined monthly EMI cut across ${num(cur.cases)} proposals`}
            spark={spark(sp, 'emi_relief')} sparkFormat={(v) => inr(v)} />
          <KpiTile label="Overdue covered" icon={<OverdueIcon />} loading={first}
            value={inrCompact(cur?.overdue)} fullValue={inr(cur?.overdue)}
            change={changeOf(cur?.overdue, prev?.overdue)} compareLabel={vs}
            caption="Overdue on loans with a proposal"
            spark={spark(sp, 'overdue')} sparkFormat={(v) => inr(v)} />
        </Box>

        {/* ② Action centre (open work first, it is what someone must act on) · ③ Trend */}
        <Box ref={attentionRef} sx={{ display: 'grid', gridTemplateColumns: { lg: '5fr 7fr' }, gap: 2, mt: 2 }}>
          <ActionCentre actions={data?.actions} params={params} loading={first} />
          <TrendPanel months={data?.monthly_trend} from={data?.period.date_from} to={data?.period.date_to} loading={first} />
        </Box>

        {/* ④ Pipeline */}
        <Box sx={{ mt: 2 }}>
          <PipelinePanel pipeline={data?.pipeline} params={params} loading={first} />
        </Box>

        {/* Decision measures */}
        <Box sx={{ display: 'grid', gap: 2, mt: 2, gridTemplateColumns: { xs: '1fr 1fr', lg: 'repeat(4, 1fr)' } }}>
          <KpiTile size="compact" label="Approval rate" loading={first}
            value={cur?.approval_rate == null ? '–' : `${cur.approval_rate}%`}
            change={changeOf(cur?.approval_rate, prev?.approval_rate, { upIsGood: true, mode: 'points' })}
            caption="Approved out of decided" />
          <KpiTile size="compact" label="Average turnaround" loading={first}
            value={cur?.avg_tat_days == null ? '–' : `${cur.avg_tat_days} days`}
            change={changeOf(cur?.avg_tat_days, prev?.avg_tat_days, { upIsGood: false, mode: 'abs', unit: ' d' })}
            caption="Submission to decision" />
          <KpiTile size="compact" label="Implemented" loading={first} value={num(cur?.implemented)}
            change={changeOf(cur?.implemented, prev?.implemented, { upIsGood: true })} caption="Recorded in the LMS" />
          <KpiTile size="compact" label="Rejected" loading={first} value={num(cur?.rejected)}
            change={changeOf(cur?.rejected, prev?.rejected)} caption="Declined by the approver" />
        </Box>

        {/* ⑤ Borrower impact · ⑥ Risk mix */}
        <Box sx={{ display: 'grid', gridTemplateColumns: { lg: '7fr 5fr' }, gap: 2, mt: 2 }}>
          <ImpactScatter impact={data?.impact} totalCases={cur?.cases} loading={first} />
          <DpdPanel rows={data?.dpd_distribution} params={params} loading={first} />
        </Box>

        {/* ⑦ Branch leaderboard · ⑧ State / product */}
        <Box sx={{ display: 'grid', gridTemplateColumns: { lg: '7fr 5fr' }, gap: 2, mt: 2 }}>
          <BranchLeaderboard rows={data?.branches} selectedId={filters.branch_id} loading={first}
            // a click on a picked branch drops it from the filter; on another branch, filters to that branch alone
            onSelect={branchLocked ? undefined : (id, picked) => {
              const rest = (filters.branch_id ?? '').split(',').filter((x) => x && x !== String(id));
              update({ branch_id: picked ? (rest.join(',') || undefined) : id === undefined ? undefined : String(id) });
            }} />
          <GeoPanel states={data?.states} products={data?.products} loading={first}
            onState={(name) => update({ state: name, branch_id: undefined })}
            onProduct={(id) => update({ product_id: String(id) })} />
        </Box>
      </Box>
    </Box>
  );
}
