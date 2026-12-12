import { fmtDate, fmtDateTime, inr, timeAgo, inrCompact, isoDay, pctChange, signedInr, statusLabel, toNumber } from './format';

describe('format utilities', () => {
  it('formats rupees with Indian grouping', () => {
    expect(inr('235000')).toBe('₹2,35,000');
    expect(inr(12500)).toBe('₹12,500');
    expect(inr('10000000')).toBe('₹1,00,00,000');
    expect(inr(null)).toBe('-');
  });

  it('formats compact rupees in Indian units', () => {
    expect(inrCompact(950)).toBe('₹950');
    expect(inrCompact('12500')).toBe('₹12.5K');
    expect(inrCompact(420000)).toBe('₹4.2L');
    expect(inrCompact(18000000)).toBe('₹1.8Cr');
    expect(inrCompact(-250000)).toBe('-₹2.5L');
    expect(inrCompact(100000)).toBe('₹1L');
    expect(inrCompact(undefined)).toBe('-');
  });

  it('computes percentage change only when there is a base', () => {
    expect(pctChange(120, 100)).toBeCloseTo(20);
    expect(pctChange('50', '100')).toBeCloseTo(-50);
    expect(pctChange(5, 0)).toBeNull();
    expect(pctChange(0, 0)).toBe(0);
    expect(pctChange(5, null)).toBeNull();
  });

  it('gives the local calendar day', () => {
    expect(isoDay(new Date(2026, 3, 1, 23, 30))).toBe('2026-04-01');
  });

  it('formats signed amounts', () => {
    expect(signedInr('3500')).toBe('+₹3,500');
    expect(signedInr('-3500')).toContain('3,500');
  });

  it('parses string decimals from the API safely', () => {
    expect(toNumber('8884.88')).toBeCloseTo(8884.88);
    expect(toNumber('abc')).toBe(0);
  });

  it('formats dates and status labels', () => {
    expect(fmtDate('2027-01-05')).toBe('05 Jan 2027');
    expect(fmtDate('2027-09-15')).toBe('15 Sep 2027');
    expect(fmtDateTime(new Date(2026, 11, 5, 17, 56, 25), true)).toBe('05 Dec 2026, 5:56:25 pm');
    expect(fmtDateTime(new Date(2026, 8, 5, 0, 7))).toBe('05 Sep 2026, 12:07 am');
    expect(timeAgo(new Date(2026, 11, 5), new Date(2026, 11, 9))).toBe('4 days ago');
    expect(statusLabel('UNDER_REVIEW')).toBe('Under Review');
  });
});
