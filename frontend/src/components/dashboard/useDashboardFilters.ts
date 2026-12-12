import { useCallback, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import { isoDay } from '../../utils/format';

/** Dashboard filters live in the URL, so a filtered view survives a reload and can be shared as a link. */

export type PeriodKey = '30d' | '90d' | '12m' | 'fy' | 'all' | 'custom';

export const PERIODS: { key: PeriodKey; label: string; title: string }[] = [
  { key: '30d', label: '30D', title: 'Last 30 days' },
  { key: '90d', label: '90D', title: 'Last 90 days' },
  { key: '12m', label: '12M', title: 'Last 12 months' },
  { key: 'fy', label: 'FY', title: 'This financial year (from 1 April)' },
  { key: 'all', label: 'All', title: 'All time' },
  { key: 'custom', label: 'Custom', title: 'Pick dates' },
];

export const DEFAULT_PERIOD: PeriodKey = '90d';
export const DIMENSIONS = ['branch_id', 'state', 'product_id', 'scheme_type'] as const;
export type Dimension = (typeof DIMENSIONS)[number];

export interface DashboardFilters {
  period: PeriodKey;
  date_from?: string; // custom period only
  date_to?: string;
  branch_id?: string;
  state?: string;
  product_id?: string;
  scheme_type?: string;
}

/** The date range a period stands for, as of ``today``. */
export function periodRange(f: DashboardFilters, today = new Date()): { date_from?: string; date_to?: string } {
  const daysBack = (n: number) => isoDay(new Date(today.getFullYear(), today.getMonth(), today.getDate() - n));
  switch (f.period) {
    case '30d':
      return { date_from: daysBack(29), date_to: isoDay(today) };
    case '90d':
      return { date_from: daysBack(89), date_to: isoDay(today) };
    case '12m':
      return { date_from: daysBack(364), date_to: isoDay(today) };
    case 'fy': {
      const startYear = today.getMonth() >= 3 ? today.getFullYear() : today.getFullYear() - 1;
      return { date_from: isoDay(new Date(startYear, 3, 1)), date_to: isoDay(today) };
    }
    case 'custom':
      return { date_from: f.date_from || undefined, date_to: f.date_to || undefined };
    default:
      return {};
  }
}

/** Query parameters for GET /dashboard. */
export function toApiParams(f: DashboardFilters, today = new Date()): Record<string, string> {
  const out: Record<string, string> = {};
  const range = periodRange(f, today);
  if (range.date_from) out.date_from = range.date_from;
  if (range.date_to) out.date_to = range.date_to;
  DIMENSIONS.forEach((k) => {
    if (f[k]) out[k] = f[k] as string;
  });
  return out;
}

export function isDefault(f: DashboardFilters): boolean {
  return f.period === DEFAULT_PERIOD && DIMENSIONS.every((k) => !f[k]);
}

export function useDashboardFilters() {
  const [sp, setSp] = useSearchParams();

  const filters = useMemo<DashboardFilters>(() => {
    const raw = sp.get('period') as PeriodKey | null;
    const period = PERIODS.some((p) => p.key === raw) ? (raw as PeriodKey) : DEFAULT_PERIOD;
    const f: DashboardFilters = { period };
    (['date_from', 'date_to', ...DIMENSIONS] as const).forEach((k) => {
      const v = sp.get(k);
      if (v) f[k] = v;
    });
    return f;
  }, [sp]);

  const update = useCallback(
    (patch: Partial<DashboardFilters>) => {
      const next = { ...filters, ...patch };
      if (next.period !== 'custom') {
        delete next.date_from;
        delete next.date_to;
      }
      const params = new URLSearchParams();
      if (next.period !== DEFAULT_PERIOD) params.set('period', next.period);
      Object.entries(next).forEach(([k, v]) => {
        if (k !== 'period' && v) params.set(k, v);
      });
      setSp(params, { replace: true });
    },
    [filters, setSp],
  );

  const reset = useCallback(() => setSp(new URLSearchParams(), { replace: true }), [setSp]);

  // Recomputed per render so "last 30 days" moves with the calendar; the string key keeps fetches stable.
  const params = toApiParams(filters);
  const paramsKey = new URLSearchParams(params).toString();

  return { filters, update, reset, params, paramsKey };
}
