import { proposalsLink } from './drilldown';
import type { DashboardMonth } from '../../api/types';
import { changeOf } from './KpiTile';
import { wholeShares } from './PipelinePanel';
import { fillMonths } from './TrendPanel';
import { isDefault, periodRange, toApiParams } from './useDashboardFilters';

const TODAY = new Date(2026, 11, 4); // 4 Dec 2026

describe('dashboard periods', () => {
  it('turns presets into inclusive date ranges', () => {
    expect(periodRange({ period: '30d' }, TODAY)).toEqual({ date_from: '2026-11-05', date_to: '2026-12-04' });
    expect(periodRange({ period: '90d' }, TODAY)).toEqual({ date_from: '2026-09-06', date_to: '2026-12-04' });
    expect(periodRange({ period: 'all' }, TODAY)).toEqual({});
  });

  it('starts the financial year on 1 April', () => {
    expect(periodRange({ period: 'fy' }, TODAY).date_from).toBe('2026-04-01');
    expect(periodRange({ period: 'fy' }, new Date(2027, 1, 10)).date_from).toBe('2026-04-01');
    expect(periodRange({ period: 'fy' }, new Date(2027, 3, 1)).date_from).toBe('2027-04-01');
  });

  it('builds API params from period and dimensions only', () => {
    expect(toApiParams({ period: 'custom', date_from: '2026-01-01', branch_id: '3', state: '' }, TODAY))
      .toEqual({ date_from: '2026-01-01', branch_id: '3' });
    expect(isDefault({ period: '90d' })).toBe(true);
    expect(isDefault({ period: '90d', scheme_type: 'RESCHEDULING' })).toBe(false);
  });
});

describe('drill-down links', () => {
  const params = { date_from: '2026-09-06', date_to: '2026-12-04', branch_id: '3', scheme_type: 'RESCHEDULING' };

  it('carries the dashboard filters to the proposals list', () => {
    const url = new URL(proposalsLink({ ...params, period: '90d' }, { status: 'DRAFT' }), 'http://x');
    expect(url.pathname).toBe('/simulations');
    expect(Object.fromEntries(url.searchParams)).toEqual({ ...params, status: 'DRAFT' }); // unknown keys dropped
  });

  it('leaves dates out for the action centre', () => {
    const url = new URL(proposalsLink(params, { attention: 'stale_approvals' }, { withDates: false }), 'http://x');
    expect(Object.fromEntries(url.searchParams)).toEqual({ branch_id: '3', scheme_type: 'RESCHEDULING', attention: 'stale_approvals' });
    expect(proposalsLink({}, {})).toBe('/simulations');
  });
});

describe('KPI change', () => {
  it('colours by direction and whether up is good', () => {
    expect(changeOf(120, 100, { upIsGood: true })).toEqual({ text: '20%', direction: 'up', tone: 'good' });
    expect(changeOf(8, 10, { upIsGood: false })).toEqual({ text: '20%', direction: 'down', tone: 'good' });
    expect(changeOf('900', '1000')).toEqual({ text: '10%', direction: 'down', tone: 'neutral' });
    expect(changeOf(5, 5)?.text).toBe('No change');
  });

  it('handles missing bases, points and absolute units', () => {
    expect(changeOf(5, null)).toBeNull();
    expect(changeOf(null, 4)).toBeNull();
    // nothing to compare with: neutral, no arrow
    expect(changeOf(3, 0)).toEqual({ text: 'No prior data', direction: 'none', tone: 'neutral' });
    expect(changeOf(72.5, 70, { mode: 'points', upIsGood: true })?.text).toBe('2.5 pts');
    expect(changeOf(4.5, 6, { mode: 'abs', unit: ' d', upIsGood: false })).toEqual({ text: '1.5 d', direction: 'down', tone: 'good' });
  });
});

describe('pipeline shares', () => {
  it('add up to 100 and keep every non-empty stage at 1% or more', () => {
    expect(wholeShares([0, 148, 0, 0, 1, 1, 0])).toEqual([0, 98, 0, 0, 1, 1, 0]);
    expect(wholeShares([1, 1, 1])).toEqual([34, 33, 33]);
    expect(wholeShares([0, 0])).toEqual([0, 0]);
  });
});

describe('monthly trend', () => {
  it('fills the empty months of the period', () => {
    const dec = { month: '2026-12', cases: 150, approval_rate: null } as unknown as DashboardMonth;
    const out = fillMonths([dec], '2026-09-11', '2026-12-09');
    expect(out.map((m) => m.month)).toEqual(['2026-09', '2026-10', '2026-11', '2026-12']);
    expect(out[0].cases).toBe(0);
    expect(out[3]).toBe(dec);
    expect(fillMonths([dec], null, null)).toEqual([dec]);  // all time: left as is
  });
});
