/**
 * Display formatting only. All financial calculations happen on the backend;
 * the frontend never computes EMI, interest or schedules.
 */
export type Num = string | number | null | undefined;

export function toNumber(v: Num): number {
  if (v === null || v === undefined || v === '') return 0;
  const n = typeof v === 'number' ? v : Number(v);
  return Number.isFinite(n) ? n : 0;
}

/** Indian grouping: 235000 -> ₹2,35,000 */
export function inr(v: Num, decimals = 0): string {
  if (v === null || v === undefined || v === '') return '-';
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(toNumber(v));
}

/** Compact rupees in Indian units for tiles and chart axes: ₹950, ₹12.5K, ₹4.2L, ₹1.8Cr. */
export function inrCompact(v: Num): string {
  if (v === null || v === undefined || v === '') return '-';
  const n = toNumber(v);
  const a = Math.abs(n);
  const sign = n < 0 ? '-' : '';
  const short = (x: number) => (x >= 100 ? x.toFixed(0) : x.toFixed(1)).replace(/\.0$/, '');
  if (a >= 1e7) return `${sign}₹${short(a / 1e7)}Cr`;
  if (a >= 1e5) return `${sign}₹${short(a / 1e5)}L`;
  if (a >= 1e3) return `${sign}₹${short(a / 1e3)}K`;
  return `${sign}₹${Math.round(a)}`;
}

/** Percentage change from ``prev`` to ``cur``; null when there is no base to compare with. */
export function pctChange(cur: Num, prev: Num): number | null {
  if (prev === null || prev === undefined || prev === '') return null;
  const c = toNumber(cur);
  const p = toNumber(prev);
  if (p === 0) return c === 0 ? 0 : null;
  return ((c - p) / Math.abs(p)) * 100;
}

/** Local calendar day as YYYY-MM-DD (toISOString would shift it to UTC). */
export function isoDay(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function num(v: Num, decimals = 0): string {
  if (v === null || v === undefined || v === '') return '-';
  return new Intl.NumberFormat('en-IN', { maximumFractionDigits: decimals, minimumFractionDigits: decimals }).format(
    toNumber(v),
  );
}

/** An amount being typed, shown with Indian grouping: "3000000.5" → "30,00,000.5". The stored value keeps no
 * commas (strip them with `ungroup`). Anything that is not digits with an optional decimal part is shown as typed,
 * so the field's own validation can flag it. */
export function groupIndian(v: unknown): string {
  if (v === undefined || v === null || v === '') return '';
  const s = String(v);
  const m = /^(\d*)(\.\d*)?$/.exec(s);
  if (!m) return s;
  const [, whole, frac = ''] = m;
  const grouped = whole === '' ? '' : BigInt(whole).toLocaleString('en-IN');
  return `${grouped}${frac}`;
}

/** The value typed into an amount box, without the grouping commas (and surrounding spaces). */
export const ungroup = (s: string) => s.replace(/,/g, '').trim();

const PRODUCT_LABELS: Record<string, string> = {
  LIGHTCOMMERCIALVEHIC: 'LCV', LIGHTCOMMERCIALVEHICLE: 'LCV',
  SMALLCOMMERCIALVEHIC: 'SCV', SMALLCOMMERCIALVEHICLE: 'SCV',
  HEAVYCOMMERCIALVEHIC: 'HCV', HEAVYCOMMERCIALVEHICLE: 'HCV',
  MEDIUMCOMMERCIALVEHI: 'MCV', MEDIUMCOMMERCIALVEHICLE: 'MCV',
};

/** Short readable product name for tables (raw code goes in a tooltip): SMALLCOMMERCIALVEHIC -> SCV, TWO_WHEELER -> Two Wheeler. */
export function productLabel(code?: string | null): string {
  if (!code) return '';
  const known = PRODUCT_LABELS[code.replace(/[\s_-]/g, '').toUpperCase()];
  if (known) return known;
  if (code === code.toUpperCase() && /[\s_-]/.test(code)) {
    return code.toLowerCase().split(/[\s_-]+/).filter(Boolean).map((w) => w[0].toUpperCase() + w.slice(1)).join(' ');
  }
  return code;
}

export function signedInr(v: Num): string {
  const n = toNumber(v);
  return (n > 0 ? '+' : '') + inr(n);
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** 05 Jan 2027. Fixed 3-letter months: the en-IN locale writes September as "Sept". */
export function fmtDate(v?: string | null): string {
  if (!v) return '-';
  const d = new Date(v.length === 10 ? `${v}T00:00:00` : v);
  if (Number.isNaN(d.getTime())) return v;
  return `${String(d.getDate()).padStart(2, '0')} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}

/** 05 Dec 2026, 5:56 pm (with seconds: 5:56:25 pm). Same day-month order as fmtDate, never 5/12/2026. */
export function fmtDateTime(v?: string | Date | null, seconds = false): string {
  if (!v) return '-';
  const d = v instanceof Date ? v : new Date(v);
  if (Number.isNaN(d.getTime())) return String(v);
  const h = d.getHours() % 12 || 12;
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${fmtDate(isoDay(d))}, ${h}:${pad(d.getMinutes())}${seconds ? `:${pad(d.getSeconds())}` : ''} ${d.getHours() < 12 ? 'am' : 'pm'}`;
}

/** "just now", "5 min ago", "3 h ago", "4 days ago". */
export function timeAgo(v?: string | Date | null, now: Date = new Date()): string {
  if (!v) return '';
  const ms = now.getTime() - (v instanceof Date ? v : new Date(v)).getTime();
  const min = Math.round(ms / 60000);
  if (min < 1) return 'just now';
  if (min < 60) return `${min} min ago`;
  const h = Math.round(min / 60);
  if (h < 48) return `${h} h ago`;
  return `${Math.round(h / 24)} days ago`;
}

/** DD-MM-YYYY, the date format of the bulk loan upload template. */
export function ddmmyyyy(v?: string | null): string {
  if (!v) return '-';
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(v);
  return m ? `${m[3]}-${m[2]}-${m[1]}` : v;
}

export function statusLabel(s?: string | null): string {
  return (s || '').replace(/_/g, ' ').toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
}

const SMALL_WORDS = new Set(['of', 'and', 'the', 'to', 'in', 'on', 'at', 'by', 'for', 'a', 'an']);

/** ALL-CAPS LMS text to Title Case: "VE COMMERCIAL VEHICLES LTD" -> "VE Commercial Vehicles Ltd".
 *  Words of up to 3 letters with no vowel (VE excepted below), and 2-letter words, are kept as codes. Mixed-case text is left alone. */
export function titleCase(v?: string | null): string {
  if (!v) return '';
  if (v !== v.toUpperCase()) return v;
  return v.toLowerCase().replace(/[a-z][a-z.']*/g, (w, i: number) => {
    if (i > 0 && SMALL_WORDS.has(w)) return w;
    if (w.length <= 2 || (w.length === 3 && !/[aeiou]/.test(w) && w !== 'ltd' && w !== 'pvt')) return w.toUpperCase();
    return w[0].toUpperCase() + w.slice(1);
  });
}

/** Branch and state names as people write them: "AHMEDNAGAR" -> "Ahmednagar", "NAVI MUMBAI" -> "Navi Mumbai".
 *  Simpler than titleCase (no code-like words). Mixed-case names are left alone. Display only: filters keep the stored value. */
export function placeName(v?: string | null): string {
  if (!v) return '';
  if (v !== v.toUpperCase()) return v;
  return v.toLowerCase().replace(/(^|[\s\-(/])(\p{L})/gu, (_, sep: string, c: string) => sep + c.toUpperCase());
}

/** Indian mobile for display:9673310055 -> +91 96733 10055; anything else is returned as given. */
export function fmtPhone(v?: string | null): string {
  if (!v) return '-';
  const d = v.replace(/\D/g, '').replace(/^(91|0)(?=\d{10}$)/, '');
  return d.length === 10 ? `+91 ${d.slice(0, 5)} ${d.slice(5)}` : v;
}

/** Plain-language names for LMS loan status codes; unknown codes are title-cased. */
const LOAN_STATUS: Record<string, { label: string; tone: 'success' | 'default' | 'error' | 'warning' }> = {
  APPRO: { label: 'Approved (active)', tone: 'success' },
  APPROVED: { label: 'Approved (active)', tone: 'success' },
  ACTIVE: { label: 'Active', tone: 'success' },
  OPEN: { label: 'Active', tone: 'success' },
  CLOSE: { label: 'Closed', tone: 'default' },
  CLOSED: { label: 'Closed', tone: 'default' },
  WOFF: { label: 'Written off', tone: 'error' },
  WRITTEN_OFF: { label: 'Written off', tone: 'error' },
  CANCL: { label: 'Cancelled', tone: 'default' },
  CANCELLED: { label: 'Cancelled', tone: 'default' },
};

export function loanStatusInfo(code?: string | null) {
  const c = (code || '').trim().toUpperCase();
  return LOAN_STATUS[c] || { label: c ? statusLabel(c) : 'Unknown', tone: 'default' as const };
}

/** OLD | NEW from the LMS -> Used | New */
export function vehicleConditionLabel(v?: string | null): string {
  const c = (v || '').trim().toUpperCase();
  return c === 'OLD' ? 'Used' : c === 'NEW' ? 'New' : c ? statusLabel(c) : '-';
}

type Tone = 'success' | 'warning' | 'error' | 'default';

/** RBI asset classification from the LMS NPA flag / sub class (free text), for colour and an explanation. */
export function assetClassInfo(flag?: string | null, subClass?: string | null): { label: string; tone: Tone; help: string; isNpa: boolean } {
  const f = (flag || '').trim().toUpperCase();
  const s = (subClass || '').trim().toUpperCase().replace(/[\s_]+/g, '-');
  const flagNpa = ['Y', 'YES', 'NPA'].includes(f);
  if (/^SMA-?0$/.test(s)) return { label: 'SMA-0', tone: 'warning', isNpa: flagNpa, help: 'Special Mention Account 0: principal or interest overdue for 1–30 days.' };
  if (/^SMA-?1$/.test(s)) return { label: 'SMA-1', tone: 'warning', isNpa: flagNpa, help: 'Special Mention Account 1: overdue for 31–60 days.' };
  if (/^SMA-?2$/.test(s)) return { label: 'SMA-2', tone: 'error', isNpa: flagNpa, help: 'Special Mention Account 2: overdue for 61–90 days. Becomes NPA beyond 90 days.' };
  if (s.startsWith('SUB')) return { label: 'Sub-standard', tone: 'error', isNpa: true, help: 'NPA for up to 12 months.' };
  if (s.startsWith('DOUBT') || s.startsWith('D-')) return { label: statusLabel(subClass), tone: 'error', isNpa: true, help: 'Doubtful asset: NPA for more than 12 months.' };
  if (s.startsWith('LOSS')) return { label: 'Loss', tone: 'error', isNpa: true, help: 'Loss asset: identified as uncollectible.' };
  if (flagNpa) return { label: subClass ? statusLabel(subClass) : 'NPA', tone: 'error', isNpa: true, help: 'Non-performing asset: overdue for more than 90 days.' };
  if (!s || s === 'STANDARD' || s === 'REGULAR') return { label: 'Standard', tone: 'success', isNpa: false, help: 'Standard asset: no overdue.' };
  return { label: statusLabel(subClass), tone: 'default', isNpa: false, help: 'LMS asset classification.' };
}

/** Whole days from `from` to `to` (YYYY-MM-DD); positive when `to` is later. Display only. */
export function daysBetween(from?: string | null, to?: string | null): number | null {
  if (!from || !to) return null;
  const a = new Date(`${from.slice(0, 10)}T00:00:00`).getTime();
  const b = new Date(`${to.slice(0, 10)}T00:00:00`).getTime();
  return Number.isNaN(a) || Number.isNaN(b) ? null : Math.round((b - a) / 86400000);
}

/** Direction from backend comparison drives the colour (green benefit / orange cost). */
export type Direction = 'BENEFIT' | 'COST' | 'NEUTRAL';
