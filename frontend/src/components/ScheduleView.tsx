import {
  Box, Button, Chip, Divider, Tooltip as MuiTooltip, Paper, Stack, Tab, Table, TableBody, TableCell, TableContainer, TableHead,
  TableRow, Tabs, Typography, alpha, useTheme,
} from '@mui/material';
import { Fragment, ReactNode, useEffect, useMemo, useRef, useState } from 'react';
import {
  CartesianGrid, Legend, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import InfoIcon from '@mui/icons-material/InfoOutlined';
import type { Scenario, ScheduleRow } from '../api/types';
import { useChartColors } from '../chartColors';
import { fmtDate, inr, toNumber } from '../utils/format';

/** A moratorium / reduced-EMI period covering the first `rows` instalments of a schedule. `pre`: the first
 * `pre` of those are a moratorium ahead of a reduced EMI period (labelled 'Moratorium'; the rest `label`). */
export interface ReliefPeriod { rows: number; label: string; pre?: number }

export interface NamedSchedule { name: string; rows: ScheduleRow[]; color: string; period?: ReliefPeriod }

/** The moratorium or reduced-EMI period of a proposed scenario, for badges and chart bands. */
export function reliefPeriod(s?: Scenario | null): NamedSchedule['period'] {
  if (!s) return undefined;
  if (s.moratorium_months) return { rows: s.moratorium_months, label: 'Moratorium' };
  if (s.reduced_emi_months && s.emi_after_period != null) {
    const pre = s.pre_moratorium_months || 0;
    return { rows: pre + s.reduced_emi_months, label: 'Reduced EMI', pre: pre || undefined };
  }
  return undefined;
}

/** Label of the instalment at 0-based `idx` within a relief period, or null outside it. */
function periodLabelAt(period: ReliefPeriod | undefined, idx: number): string | null {
  if (!period || idx >= period.rows) return null;
  return period.pre && idx < period.pre ? 'Moratorium' : period.label;
}

/** Chart band caption, e.g. "Reduced EMI (6)" or "Moratorium 2 + Reduced EMI 4". */
const bandLabel = (p: ReliefPeriod) => (p.pre ? `Moratorium ${p.pre} + ${p.label} ${p.rows - p.pre}` : `${p.label} (${p.rows})`);

function totals(rows: ScheduleRow[]) {
  return rows.reduce(
    (a, r) => ({ p: a.p + toNumber(r.principal_component), i: a.i + toNumber(r.interest_component), e: a.e + toNumber(r.emi) }),
    { p: 0, i: 0, e: 0 },
  );
}

export interface RowStatus { label: string; tone: 'success' | 'error' | 'info' | 'default'; hint?: string }

/** Sticky last row: the totals stay visible while scrolling a long schedule. */
const STICKY_TOTAL = {
  '& td': { position: 'sticky', bottom: 0, zIndex: 2, bgcolor: 'background.paper', borderTop: 2, borderColor: 'divider', fontWeight: 700 },
} as const;

/**
 * `statusOf`: optional status pill per row (adds a Status column; error / info rows are tinted).
 * `period`: the first `rows` instalments get a badge (e.g. Moratorium) and a tint, without an extra column.
 * `scrollTo`: instalment no. to bring to the top of the scroll area; `nonce` re-triggers the same target.
 * The cumulative interest column is shown only when some row has it (the LMS schedule does not).
 */
export function ScheduleTable({ rows, statusOf, scrollTo, period }: {
  rows: ScheduleRow[]; statusOf?: (r: ScheduleRow) => RowStatus | undefined; scrollTo?: { no: number; nonce: number };
  period?: ReliefPeriod;
}) {
  const t = totals(rows);
  const hasCumulative = rows.some((r) => r.cumulative_interest != null && r.cumulative_interest !== '');
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = box.current;
    if (!el || !scrollTo) return;
    const row = el.querySelector<HTMLElement>(`[data-no="${scrollTo.no}"]`);
    const head = el.querySelector<HTMLElement>('thead');
    el.scrollTop = row ? row.offsetTop - (head?.offsetHeight || 0) : 0;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scrollTo?.no, scrollTo?.nonce, rows.length]);

  const heads = ['#', 'Due date', ...(statusOf ? ['Status'] : []), 'Opening principal', 'EMI', 'Principal', 'Interest',
    'Closing principal', ...(hasCumulative ? ['Cumulative interest'] : [])];
  const leftCols = statusOf ? 3 : 2;
  return (
    <TableContainer ref={box} sx={{ maxHeight: 460, position: 'relative' }}>
      <Table size="small" stickyHeader sx={{ '& td, & th': { fontVariantNumeric: 'tabular-nums' } }}>
        <TableHead>
          <TableRow>
            {heads.map((h, i) => <TableCell key={h} align={i < leftCols ? 'left' : 'right'}>{h}</TableCell>)}
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map((r, idx) => {
            const s = statusOf?.(r);
            const periodLabel = periodLabelAt(period, idx);
            const inPeriod = periodLabel != null;
            const tint = s?.tone === 'error' || s?.tone === 'info' ? s.tone : inPeriod ? 'info' : null;
            return (
              <TableRow key={r.instalment_no} hover data-no={r.instalment_no}
                sx={tint ? { bgcolor: (th) => alpha(th.palette[tint].main, 0.07) } : undefined}>
                <TableCell sx={{ whiteSpace: 'nowrap' }}>
                  {r.instalment_no}
                  {inPeriod && <Chip size="small" color="info" variant="outlined" label={periodLabel} sx={{ ml: 1, height: 20 }} />}
                </TableCell>
                <TableCell sx={{ whiteSpace: 'nowrap' }}>{fmtDate(r.due_date)}</TableCell>
                {statusOf && (
                  <TableCell>
                    {s && (
                      <MuiTooltip title={s.hint || ''}>
                        <Chip size="small" label={s.label} color={s.tone}
                          variant={s.tone === 'default' ? 'outlined' : 'filled'} />
                      </MuiTooltip>
                    )}
                  </TableCell>
                )}
                <TableCell align="right">{inr(r.opening_principal, 2)}</TableCell>
                <TableCell align="right">{inr(r.emi, 2)}</TableCell>
                <TableCell align="right">
                  {toNumber(r.principal_component) < 0 && inPeriod ? (
                    <MuiTooltip title="Negative: the interest not paid in this instalment is added to the principal.">
                      <span>{inr(r.principal_component, 2)}</span>
                    </MuiTooltip>
                  ) : inr(r.principal_component, 2)}
                </TableCell>
                <TableCell align="right">{inr(r.interest_component, 2)}</TableCell>
                <TableCell align="right">{inr(r.closing_principal, 2)}</TableCell>
                {hasCumulative && <TableCell align="right">{inr(r.cumulative_interest, 2)}</TableCell>}
              </TableRow>
            );
          })}
          <TableRow sx={STICKY_TOTAL}>
            <TableCell colSpan={leftCols + 1}>Total ({rows.length} instalment{rows.length === 1 ? '' : 's'})</TableCell>
            <TableCell align="right">{inr(t.e, 2)}</TableCell>
            <TableCell align="right">{inr(t.p, 2)}</TableCell>
            <TableCell align="right">{inr(t.i, 2)}</TableCell>
            <TableCell colSpan={hasCumulative ? 2 : 1} />
          </TableRow>
        </TableBody>
      </Table>
    </TableContainer>
  );
}

/** Totals of a schedule (display sums of backend figures). */
export function scheduleTotals(rows: ScheduleRow[]) {
  const t = totals(rows);
  return { emi: t.e, principal: t.p, interest: t.i };
}

type SbsFilter = 'ALL' | 'PERIOD' | 'EXTENDED' | 'ENDED';

/**
 * Schedules aligned by due date: one row per date, EMI and closing principal of each schedule; with two schedules,
 * the differences (green = lower for the borrower, cost colour = higher) and the cumulative extra interest.
 * "—" = that schedule has no instalment on the date; ₹0.00 (muted) = both have one and nothing differs.
 */
function SideBySideTable({ schedules }: { schedules: NamedSchedule[] }) {
  const { benefit, cost } = useChartColors();
  const [filter, setFilter] = useState<SbsFilter>('ALL');
  const two = schedules.length === 2;
  const rows = useMemo(() => {
    const dates = new Set<string>();
    const maps = schedules.map((s) => {
      const m = new Map<string, { row: ScheduleRow; idx: number }>();
      s.rows.forEach((r, idx) => { m.set(r.due_date, { row: r, idx }); dates.add(r.due_date); });
      return m;
    });
    // Cumulative interest per schedule, carried forward after a schedule ends (0 before it starts).
    const cum = schedules.map(() => 0);
    const hasCum = schedules.every((s) => s.rows.every((r) => r.cumulative_interest != null && r.cumulative_interest !== ''));
    return [...dates].sort().map((date, i) => {
      const cells = maps.map((m) => m.get(date));
      cells.forEach((c, k) => { if (c) cum[k] = toNumber(c.row.cumulative_interest); });
      const periodLabel = schedules.map((s, k) => (cells[k] ? periodLabelAt(s.period, cells[k]!.idx) : null)).find(Boolean) ?? null;
      return { seq: i + 1, date, cells, periodLabel, extraInterest: hasCum && two ? cum[1] - cum[0] : null };
    });
  }, [schedules, two]);

  const counts = {
    ALL: rows.length,
    PERIOD: rows.filter((r) => r.periodLabel).length,
    EXTENDED: rows.filter((r) => !r.cells[0] && r.cells.slice(1).some(Boolean)).length,
    ENDED: rows.filter((r) => r.cells[0] && r.cells.slice(1).every((c) => !c)).length,
  };
  // Named after every kind of relief row it holds, e.g. "Moratorium & reduced EMI" (not just the first row's kind)
  const periodKinds = [...new Set(rows.map((r) => r.periodLabel).filter(Boolean) as string[])];
  const periodName = periodKinds.length
    ? periodKinds.map((k, i) => (i === 0 ? k : k.charAt(0).toLowerCase() + k.slice(1))).join(' & ') : 'Relief period';
  const shown = rows.filter((r) => filter === 'ALL' || (filter === 'PERIOD' && r.periodLabel)
    || (filter === 'EXTENDED' && !r.cells[0] && r.cells.slice(1).some(Boolean))
    || (filter === 'ENDED' && r.cells[0] && r.cells.slice(1).every((c) => !c)));
  const span = (list: typeof rows) => (list.length ? ` · ${fmtDate(list[0].date)} – ${fmtDate(list[list.length - 1].date)}` : '');
  const pills: [SbsFilter, string][] = [
    ['ALL', `All dates (${counts.ALL})`],
    ...(counts.PERIOD ? [['PERIOD', `${periodName} (${counts.PERIOD})${span(rows.filter((r) => r.periodLabel))}`] as [SbsFilter, string]] : []),
    ...(counts.EXTENDED ? [['EXTENDED', `Extended tenure only (${counts.EXTENDED})${span(rows.filter((r) => !r.cells[0] && r.cells.slice(1).some(Boolean)))}`] as [SbsFilter, string]] : []),
    ...(counts.ENDED ? [['ENDED', `Existing only (${counts.ENDED})`] as [SbsFilter, string]] : []),
  ];

  /** Signed difference coloured by what it means for the borrower: lower = benefit (green), higher = cost colour. */
  const delta = (d: number | null) => {
    if (d == null) return <Box component="span" sx={{ color: 'text.disabled' }}>—</Box>;
    if (Math.abs(d) < 0.005) return <Box component="span" sx={{ color: 'text.secondary' }}>{inr(0, 2)}</Box>;
    return <Box component="span" sx={{ color: d < 0 ? benefit : cost, fontWeight: 500 }}>{`${d > 0 ? '+' : '−'}${inr(Math.abs(d), 2)}`}</Box>;
  };
  const diffOf = (cells: ({ row: ScheduleRow } | undefined)[], k: 'emi' | 'closing_principal') =>
    (cells[0] && cells[1] ? toNumber(cells[1].row[k]) - toNumber(cells[0].row[k]) : null);
  const missing = <Box component="span" sx={{ color: 'text.disabled' }}>—</Box>;
  const t = schedules.map((s) => totals(s.rows));
  const showExtra = two && rows.some((r) => r.extraInterest != null);
  // Subtotal of just the rows a filter shows, so the full-schedule total below is not read as theirs.
  const filtered = filter !== 'ALL' && shown.length > 0;
  const sub = schedules.map((_, k) => shown.reduce((a, r) => a + (r.cells[k] ? toNumber(r.cells[k]!.row.emi) : 0), 0));
  const subInterest = two ? shown.reduce((a, r) => a + (r.cells[1] ? toNumber(r.cells[1].row.interest_component) : 0)
    - (r.cells[0] ? toNumber(r.cells[0].row.interest_component) : 0), 0) : 0;
  const keyDot = (color: string, text: string) => (
    <Stack direction="row" alignItems="center" gap={0.5}>
      <Box sx={{ width: 8, height: 8, borderRadius: '50%', bgcolor: color }} />
      <Typography variant="caption" color="text.secondary">{text}</Typography>
    </Stack>
  );

  return (
    <>
      <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap" sx={{ mb: 1 }}>
        {pills.length > 1 && pills.map(([k, l]) => (
          <Chip key={k} label={l} onClick={() => setFilter(k)} color={filter === k ? 'primary' : 'default'}
            variant={filter === k ? 'filled' : 'outlined'} />
        ))}
        {two && (
          // colour key, in the colours the cells actually use
          <Stack direction="row" gap={1.5} sx={{ ml: 'auto' }}>
            {keyDot(benefit, 'Lower for borrower')}
            {keyDot(cost, 'Higher for borrower')}
          </Stack>
        )}
      </Stack>
      <TableContainer sx={{ maxHeight: 460 }}>
        {/* Two header rows (group + short sub-labels) keep every column in view without sideways scrolling.
            The second header row sticks just below the first, whose height is fixed for that. */}
        <Table size="small" stickyHeader sx={{
          '& td, & th': { fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap', px: 1 },
          '& thead tr:first-of-type th': { height: 30, py: 0, boxSizing: 'border-box' },
          '& thead tr:nth-of-type(2) th': { top: 30 },
          '& .group-start': { borderLeft: 1, borderLeftColor: 'divider' },
        }}>
          <TableHead>
            <TableRow>
              <TableCell rowSpan={2} sx={{ verticalAlign: 'bottom' }}>#</TableCell>
              <TableCell rowSpan={2} sx={{ verticalAlign: 'bottom' }}>Due date</TableCell>
              <TableCell colSpan={schedules.length + (two ? 1 : 0)} align="center" className="group-start">EMI</TableCell>
              <TableCell colSpan={schedules.length + (two ? 1 : 0)} align="center" className="group-start">Closing principal</TableCell>
              {showExtra && (
                <TableCell rowSpan={2} align="right" className="group-start" sx={{ verticalAlign: 'bottom', whiteSpace: 'normal !important' }}>
                  <MuiTooltip title={'Running total of the extra interest the borrower pays under the proposal, up to this date. '
                    + 'It is interest only: the total EMI change also includes principal, e.g. overdue capitalised into the loan '
                    + '(no longer paid separately), so the two totals differ by that amount.'}>
                    <Box component="span" sx={{ cursor: 'help' }}>
                      Extra interest to date
                      <InfoIcon sx={{ fontSize: 14, ml: 0.5, verticalAlign: 'text-bottom', color: 'text.secondary' }} />
                    </Box>
                  </MuiTooltip>
                </TableCell>
              )}
            </TableRow>
            <TableRow>
              {[0, 1].map((g) => (
                <Fragment key={g}>
                  {schedules.map((s, i) => (
                    <TableCell key={s.name} align="right" className={i === 0 ? 'group-start' : undefined}>{s.name}</TableCell>
                  ))}
                  {two && <TableCell align="right">Difference</TableCell>}
                </Fragment>
              ))}
            </TableRow>
          </TableHead>
          <TableBody>
            {shown.map((r) => (
              <TableRow key={r.date} hover sx={r.periodLabel ? { bgcolor: (th) => alpha(th.palette.info.main, 0.07) } : undefined}>
                <TableCell sx={{ color: 'text.secondary' }}>{r.seq}</TableCell>
                <TableCell>
                  {fmtDate(r.date)}
                  {r.periodLabel && (
                    <Typography variant="caption" color="info.main" component="div" sx={{ lineHeight: 1.2, fontWeight: 600 }}>{r.periodLabel}</Typography>
                  )}
                </TableCell>
                {r.cells.map((c, i) => (
                  <TableCell key={`e-${i}`} align="right" className={i === 0 ? 'group-start' : undefined}>{c ? inr(c.row.emi, 2) : missing}</TableCell>
                ))}
                {two && <TableCell align="right">{delta(diffOf(r.cells, 'emi'))}</TableCell>}
                {r.cells.map((c, i) => (
                  <TableCell key={`c-${i}`} align="right" className={i === 0 ? 'group-start' : undefined}>{c ? inr(c.row.closing_principal, 2) : missing}</TableCell>
                ))}
                {two && <TableCell align="right">{delta(diffOf(r.cells, 'closing_principal'))}</TableCell>}
                {showExtra && <TableCell align="right" className="group-start">{delta(r.extraInterest)}</TableCell>}
              </TableRow>
            ))}
            {filtered && (
              <TableRow sx={{ '& td': { fontWeight: 600, bgcolor: 'action.hover', borderTop: 1, borderColor: 'divider' } }}>
                <TableCell colSpan={2}>Subtotal ({shown.length} shown)</TableCell>
                {sub.map((x, i) => <TableCell key={i} align="right" className={i === 0 ? 'group-start' : undefined}>{inr(x, 2)}</TableCell>)}
                {two && <TableCell align="right">{delta(sub[1] - sub[0])}</TableCell>}
                <TableCell colSpan={schedules.length + (two ? 1 : 0)} className="group-start" />
                {showExtra && (
                  <TableCell align="right" className="group-start">
                    <MuiTooltip title="Extra interest in the rows shown only.">
                      <span>{delta(subInterest)}</span>
                    </MuiTooltip>
                  </TableCell>
                )}
              </TableRow>
            )}
            <TableRow sx={STICKY_TOTAL}>
              <TableCell colSpan={2}>{filtered ? `Full schedule total (${rows.length} dates)` : 'Total (all dates)'}</TableCell>
              {t.map((x, i) => <TableCell key={i} align="right" className={i === 0 ? 'group-start' : undefined}>{inr(x.e, 2)}</TableCell>)}
              {two && <TableCell align="right">{delta(t[1].e - t[0].e)}</TableCell>}
              <TableCell colSpan={schedules.length + (two ? 1 : 0)} className="group-start" />
              {showExtra && <TableCell align="right" className="group-start">{delta(t[1].i - t[0].i)}</TableCell>}
            </TableRow>
          </TableBody>
        </Table>
      </TableContainer>
      {two && Math.abs(t[1].e - t[0].e) >= 0.005 && (
        <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 1 }}>
          EMI totals differ by {`${t[1].e - t[0].e >= 0 ? '+' : '−'}${inr(Math.abs(t[1].e - t[0].e), 2)}`}: interest
          {' '}{`${t[1].i - t[0].i >= 0 ? '+' : '−'}${inr(Math.abs(t[1].i - t[0].i), 2)}`}
          {Math.abs(t[1].p - t[0].p) >= 0.005 && <> and principal {`${t[1].p - t[0].p >= 0 ? '+' : '−'}${inr(Math.abs(t[1].p - t[0].p), 2)}`}
            {t[1].p > t[0].p && ' (overdue moved into the loan, so no longer paid separately)'}</>}.
        </Typography>
      )}
    </>
  );
}

/** Round tick step: 1, 2, 2.5 or 5 × 10^k, so axes read ₹0 / ₹10k / ₹20k… instead of 19k / 29k. */
function niceTicks(max: number, target = 4): number[] {
  if (!(max > 0)) return [0];
  const raw = max / target;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const ticks: number[] = [];
  for (let v = 0; v < max + step; v += step) ticks.push(v);
  return ticks;
}

/** ₹0, ₹10k, ₹2.5L, ₹1.2Cr */
const axisFmt = (v: number) => (v === 0 ? '₹0' : v >= 1e7 ? `₹${+(v / 1e7).toFixed(2)}Cr`
  : v >= 1e5 ? `₹${+(v / 1e5).toFixed(2)}L` : `₹${+(v / 1e3).toFixed(1)}k`);

type Point = Record<string, number | string | undefined>;

/** Crosshair tooltip: per schedule, its own instalment no., due date and exact value; with two schedules, the
 * change for the borrower (EMI: monthly cash-flow relief or extra; balance: more or less still owed). */
function PointTooltip({ active, payload, label, schedules, metric }: {
  active?: boolean; payload?: { dataKey: string; value: number; color: string }[]; label?: number;
  schedules: NamedSchedule[]; metric: 'balance' | 'EMI';
}) {
  const c = useChartColors();
  if (!active || !payload?.length || label == null) return null;
  const valueOf = (r?: ScheduleRow) => (r ? toNumber(metric === 'EMI' ? r.emi : r.closing_principal) : 0);
  const [a, b] = schedules.map((s) => s.rows[label - 1]);
  // EMI: missing instalment = nothing to pay that month; balance: a schedule that has ended owes 0
  const diff = schedules.length === 2 && (a || b) ? valueOf(b) - valueOf(a) : null;
  return (
    <Box sx={{ ...c.tooltip.contentStyle, p: 1, minWidth: 240 }}>
      <Typography variant="caption" fontWeight={600} component="div" sx={{ mb: 0.5 }}>Remaining instalment {label}</Typography>
      {schedules.map((s) => {
        const r = s.rows[label - 1];
        if (!r) return null;
        const periodLabel = periodLabelAt(s.period, label - 1);
        return (
          <Stack key={s.name} direction="row" alignItems="center" gap={1} sx={{ fontSize: 12, fontVariantNumeric: 'tabular-nums' }}>
            <Box sx={{ width: 10, height: 2, bgcolor: s.color, flexShrink: 0 }} />
            <Box sx={{ flexGrow: 1 }}>{s.name} #{r.instalment_no} · {fmtDate(r.due_date)}{periodLabel ? ` · ${periodLabel}` : ''}</Box>
            <b>{inr(valueOf(r), 2)}</b>
          </Stack>
        );
      })}
      {diff != null && Math.abs(diff) >= 0.005 && (
        <Stack direction="row" gap={1} sx={{ fontSize: 12, mt: 0.5, pt: 0.5, borderTop: 1, borderColor: 'divider', fontVariantNumeric: 'tabular-nums' }}>
          <Box sx={{ flexGrow: 1 }}>
            {metric === 'EMI' ? (diff < 0 ? 'Monthly relief' : 'Extra this month') : (diff < 0 ? 'Owes less' : 'Still owes more')}
            {!a && b ? ' (existing loan already closed)' : ''}
          </Box>
          <Box component="b" sx={{ color: diff < 0 ? c.benefit : c.cost }}>{`${diff > 0 ? '+' : '−'}${inr(Math.abs(diff), 2)}`}</Box>
        </Stack>
      )}
    </Box>
  );
}

/** Tabs of schedules + month-wise outstanding balance and EMI trend charts (data from backend only). */
export default function ScheduleView({ schedules, actions }: { schedules: NamedSchedule[]; actions?: ReactNode }) {
  // null = the default tab: Side by side when comparing (it continues the charts above), else the only schedule
  const [tab, setTab] = useState<number | null>(null);
  const [showCharts, setShowCharts] = useState(true);
  const c = useChartColors();
  const theme = useTheme();
  const chartData = useMemo(() => {
    const n = Math.max(0, ...schedules.map((s) => s.rows.length));
    return Array.from({ length: n }, (_, i) => {
      const point: Point = { n: i + 1 };
      schedules.forEach((s) => {
        const r = s.rows[i];
        if (r) {
          point[`${s.name} balance`] = toNumber(r.closing_principal);
          point[`${s.name} EMI`] = toNumber(r.emi);
        }
      });
      return point;
    });
  }, [schedules]);
  const maxOf = (suffix: string) => Math.max(0, ...chartData.flatMap((p) => schedules.map((s) => Number(p[`${s.name} ${suffix}`] ?? 0))));
  const balanceTicks = niceTicks(Math.max(maxOf('balance'), ...schedules.map((s) => toNumber(s.rows[0]?.opening_principal))));
  const emiTicks = niceTicks(maxOf('EMI'));
  const firstDate = schedules.map((s) => s.rows[0]?.due_date).filter(Boolean).sort()[0];
  const periods = schedules.filter((s) => s.period && s.period.rows > 0);
  const last = chartData.length;
  // Relief band, with a dashed edge where the full EMI resumes. Its caption sits above the chart (see bandNote),
  // so it never collides with the lines.
  const bands = (forStep: boolean) => periods.flatMap((s) => {
    const end = Math.min(s.period!.rows + (forStep ? 1 : 0), last);
    return [
      <ReferenceArea key={`${s.name}-band`} x1={1} x2={end} fill={c.muted} fillOpacity={0.18} ifOverflow="extendDomain" />,
      <ReferenceLine key={`${s.name}-edge`} x={end} stroke={c.muted} strokeDasharray="4 3" ifOverflow="extendDomain" />,
    ];
  });
  const bandNote = periods.length > 0 && (
    <Stack direction="row" alignItems="center" gap={0.75} sx={{ color: 'text.secondary' }}>
      <Box sx={{ width: 12, height: 10, bgcolor: alpha(c.muted, 0.35), borderRight: `1px dashed ${c.muted}` }} />
      <Typography variant="caption">Shaded: {periods.map((s) => bandLabel(s.period!)).join(' · ')}</Typography>
    </Stack>
  );
  // Where the existing loan ends, when the proposal runs longer (or shorter): the tenure change at a glance.
  const existingEnd = schedules.length > 1 ? schedules[0].rows.length : 0;
  const endMarker = (position: 'insideTopRight' | 'insideBottomRight') => existingEnd > 0 && existingEnd < last && (
    <ReferenceLine x={existingEnd} stroke={schedules[0].color} strokeDasharray="2 3" strokeOpacity={0.7}
      label={{ value: `Existing ends (${existingEnd})`, position, fontSize: 11, fill: c.tick.fill }} />
  );
  // x ticks: start, end of relief, end of the existing loan, last instalment (plus round steps if room)
  const xTicks = useMemo(() => {
    const marks = new Set<number>([1, last]);
    periods.forEach((s) => marks.add(Math.min(s.period!.rows + 1, last)));
    if (existingEnd > 0 && existingEnd < last) marks.add(existingEnd);
    const step = last > 48 ? 12 : last > 24 ? 6 : 3;
    for (let v = step; v < last; v += step) if ([...marks].every((m) => Math.abs(m - v) > step / 2)) marks.add(v);
    return [...marks].filter((v) => v >= 1).sort((x, y) => x - y);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [last, existingEnd, periods.map((s) => s.period!.rows).join()]);
  // The first schedule (the existing loan) is drawn last and dashed, so it stays visible where the lines overlap.
  const order = [...schedules.slice(1), schedules[0]].filter(Boolean);
  const xAxis = (
    <XAxis dataKey="n" type="number" domain={[1, 'dataMax']} ticks={xTicks} allowDecimals={false} tick={c.tick} tickLine={false}
      axisLine={{ stroke: c.grid }}
      label={{ value: `Remaining instalment${firstDate ? ` (1 = ${fmtDate(firstDate)})` : ''}`, position: 'insideBottom', offset: -2, fontSize: 11, fill: c.tick.fill }} />
  );
  /** Dots only where they say something: the starting balance (labelled, e.g. why the restructured line starts
   * higher) and a last EMI that differs from the one before (a smaller final instalment, not a cliff). */
  const dotFor = (s: NamedSchedule, suffix: string) => (p: { cx?: number; cy?: number; index?: number; value?: number }) => {
    const key = `dot-${s.name}-${p.index}`;
    if (p.cx == null || p.cy == null || p.value == null) return <g key={key} />;
    const end = s.rows.length - 1;
    if (suffix === 'balance' && p.index === 0) {
      const above = s !== schedules[0];   // proposal label above its point, existing below, so they do not overlap
      return (
        <g key={key}>
          <circle cx={p.cx} cy={p.cy} r={3} fill={s.color} />
          <text x={p.cx + 6} y={p.cy + (above ? -6 : 13)} fontSize={11} fontWeight={600} fill={s.color}>{axisFmt(p.value)}</text>
        </g>
      );
    }
    if (suffix === 'EMI' && p.index === end && end > 0 && Math.abs(toNumber(s.rows[end].emi) - toNumber(s.rows[end - 1].emi)) >= 1) {
      return <circle key={key} cx={p.cx} cy={p.cy} r={3.5} fill={theme.palette.background.paper} stroke={s.color} strokeWidth={2} />;
    }
    return <g key={key} />;
  };
  const line = (s: NamedSchedule, suffix: string, type: 'monotone' | 'stepAfter') => (
    <Line key={s.name} type={type} dataKey={`${s.name} ${suffix}`} name={`${s.name} ${suffix}`} stroke={s.color}
      dot={dotFor(s, suffix)} activeDot={{ r: 4 }}
      strokeWidth={2} strokeDasharray={s === schedules[0] && schedules.length > 1 ? '6 4' : undefined} isAnimationActive={false} />
  );
  const tableTabs = [...schedules.map((s) => `${s.name} (${s.rows.length})`), ...(schedules.length > 1 ? ['Side by side'] : [])];
  const current = Math.min(tab ?? (schedules.length > 1 ? schedules.length : 0), tableTabs.length - 1);

  return (
    <Paper sx={{ p: 2 }}>
      <Stack direction="row" alignItems="center" gap={2} sx={{ mb: showCharts ? 0 : 1 }}>
        <Box sx={{ flex: 1 }}>{showCharts && bandNote}</Box>
        <Button size="small" onClick={() => setShowCharts((v) => !v)}>{showCharts ? 'Hide charts' : 'Show charts'}</Button>
      </Stack>
      {showCharts && (
        <Box sx={{ display: 'grid', gridTemplateColumns: { md: '1fr 1fr' }, gap: 2, mb: 2 }}>
          <Box>
            <Typography variant="subtitle2" gutterBottom>Outstanding principal by instalment</Typography>
            <ResponsiveContainer width="100%" height={260}>
              <LineChart data={chartData} margin={{ top: 8, right: 12, bottom: 12, left: 4 }}>
                <CartesianGrid stroke={c.grid} vertical={false} />
                {bands(false)}
                {endMarker('insideTopRight')}
                {xAxis}
                <YAxis ticks={balanceTicks} domain={[0, balanceTicks[balanceTicks.length - 1]]} tickFormatter={axisFmt}
                  tick={c.tick} tickLine={false} axisLine={false} width={56} />
                <Tooltip content={<PointTooltip schedules={schedules} metric="balance" />} cursor={{ stroke: c.muted }} />
                <Legend verticalAlign="top" height={28} iconType="plainline" />
                {order.map((s) => line(s, 'balance', 'monotone'))}
              </LineChart>
            </ResponsiveContainer>
          </Box>
          <Box>
            <Typography variant="subtitle2" gutterBottom>EMI by instalment</Typography>
            <ResponsiveContainer width="100%" height={260}>
              <LineChart data={chartData} margin={{ top: 8, right: 12, bottom: 12, left: 4 }}>
                <CartesianGrid stroke={c.grid} vertical={false} />
                {bands(true)}
                {endMarker('insideBottomRight')}
                {xAxis}
                <YAxis ticks={emiTicks} domain={[0, emiTicks[emiTicks.length - 1]]} tickFormatter={axisFmt}
                  tick={c.tick} tickLine={false} axisLine={false} width={56} />
                <Tooltip content={<PointTooltip schedules={schedules} metric="EMI" />} cursor={{ stroke: c.muted }} />
                <Legend verticalAlign="top" height={28} iconType="plainline" />
                {order.map((s) => line(s, 'EMI', 'stepAfter'))}
              </LineChart>
            </ResponsiveContainer>
          </Box>
        </Box>
      )}
      {/* the tabs below switch the table only, not the charts above */}
      {showCharts && <Divider sx={{ mb: 1 }} />}
      <Stack direction="row" alignItems="center" gap={1} sx={{ mb: 1, flexWrap: 'wrap' }}>
        <Tabs value={current} onChange={(_, v) => setTab(v)} sx={{ flex: 1, minWidth: 0 }} variant="scrollable">
          {tableTabs.map((l) => <Tab key={l} label={l} />)}
        </Tabs>
        {actions}
      </Stack>
      {schedules.length > 1 && (
        <Typography variant="caption" color="text.secondary" component="div" sx={{ mb: 1 }}>
          {current < schedules.length
            ? "This tab uses the schedule's own instalment numbers; use Side by side to line schedules up by due date."
            : 'Rows are matched by due date. "—" = that schedule has no instalment on the date; ₹0.00 = no difference.'}
        </Typography>
      )}
      {current < schedules.length
        ? <ScheduleTable rows={schedules[current].rows} period={schedules[current].period} />
        : <SideBySideTable schedules={schedules} />}
    </Paper>
  );
}
