import { Box, Button, ButtonBase, IconButton, InputAdornment, Popover, Stack, TextField, Tooltip, Typography, alpha } from '@mui/material';
import CalendarIcon from '@mui/icons-material/CalendarMonthOutlined';
import PrevIcon from '@mui/icons-material/ChevronLeft';
import NextIcon from '@mui/icons-material/ChevronRight';
import { KeyboardEvent, useEffect, useRef, useState } from 'react';
import { fmtDate, isoDay } from '../utils/format';

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const WEEKDAYS = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa'];

/** 'YYYY-MM-DD' -> local Date (no UTC shift). */
const parse = (s: string) => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
const shift = (s: string, days: number) => { const d = parse(s); d.setDate(d.getDate() + days); return isoDay(d); };

interface Props {
  label: string;
  value: string;                 // 'YYYY-MM-DD'
  onChange: (v: string) => void;
  min?: string;
  max?: string;
  minReason?: string;            // tooltip on days before min, e.g. "Before approval (05 Dec 2026)"
  maxReason?: string;            // tooltip on days after max
  helperText?: string;
  error?: boolean;
}

/** Date field in the app's own style: shows "09 Dec 2026", opens a calendar with the allowed range enforced,
 *  plus Today / Yesterday shortcuts. Replaces the browser's native picker, which can't be styled or reformatted. */
export default function DatePickerField({ label, value, onChange, min, max, minReason, maxReason, helperText, error }: Props) {
  const today = isoDay(new Date());
  const anchor = useRef<HTMLDivElement>(null);
  const grid = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [focus, setFocus] = useState(value || today);       // keyboard-focused day
  const [view, setView] = useState(() => (value || today).slice(0, 7)); // 'YYYY-MM'

  const allowed = (s: string) => (!min || s >= min) && (!max || s <= max);
  const why = (s: string) => (min && s < min ? minReason || 'Too early' : max && s > max ? maxReason || 'Too late' : '');

  const show = () => { const start = value || (max && today > max ? max : today); setFocus(start); setView(start.slice(0, 7)); setOpen(true); };
  const pick = (s: string) => { if (allowed(s)) { onChange(s); setOpen(false); } };

  // Keep the focused day's button focused while navigating with the keyboard.
  useEffect(() => {
    if (!open) return;
    const t = setTimeout(() => grid.current?.querySelector<HTMLElement>(`[data-day="${focus}"]`)?.focus(), 0);
    return () => clearTimeout(t);
  }, [open, focus, view]);

  const [vy, vm] = view.split('-').map(Number);
  const first = new Date(vy, vm - 1, 1);
  const daysIn = new Date(vy, vm, 0).getDate();
  const cells: (string | null)[] = [
    ...Array(first.getDay()).fill(null),
    ...Array.from({ length: daysIn }, (_, i) => isoDay(new Date(vy, vm - 1, i + 1))),
  ];
  while (cells.length % 7) cells.push(null);

  const monthKey = (y: number, m: number) => `${y}-${String(m).padStart(2, '0')}`;
  const prevKey = vm === 1 ? monthKey(vy - 1, 12) : monthKey(vy, vm - 1);
  const nextKey = vm === 12 ? monthKey(vy + 1, 1) : monthKey(vy, vm + 1);
  const canPrev = !min || prevKey >= min.slice(0, 7);
  const canNext = !max || nextKey <= max.slice(0, 7);

  const move = (s: string) => { setFocus(s); setView(s.slice(0, 7)); };
  const onGridKey = (e: KeyboardEvent) => {
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[e.key];
    if (step) { e.preventDefault(); move(shift(focus, step)); }
    else if (e.key === 'PageUp') { e.preventDefault(); move(shift(focus, -daysIn)); }
    else if (e.key === 'PageDown') { e.preventDefault(); move(shift(focus, daysIn)); }
    else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(focus); }
  };

  const yesterday = shift(today, -1);
  const quick = [{ label: 'Today', day: today }, { label: 'Yesterday', day: yesterday }];

  return (
    <Box>
      <Typography component="label" variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.5, fontWeight: 500 }}>{label}</Typography>
      <TextField
        ref={anchor} size="small" fullWidth value={value ? fmtDate(value) : ''} placeholder="Select date" error={error} helperText={helperText}
        onClick={show}
        onKeyDown={(e) => { if (['Enter', ' ', 'ArrowDown'].includes(e.key)) { e.preventDefault(); show(); } }}
        inputProps={{ readOnly: true, 'aria-label': label, 'aria-haspopup': 'dialog', style: { cursor: 'pointer' } }}
        InputProps={{ endAdornment: <InputAdornment position="end"><CalendarIcon fontSize="small" color="action" /></InputAdornment>, sx: { cursor: 'pointer' } }}
      />
      <Popover open={open} anchorEl={anchor.current} onClose={() => setOpen(false)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'left' }} transformOrigin={{ vertical: 'top', horizontal: 'left' }}
        slotProps={{ paper: { sx: { mt: 0.5, p: 1.5, borderRadius: 2, boxShadow: '0 8px 24px rgba(15, 23, 42, 0.12)', width: 296 } } }}>
        <Box role="dialog" aria-label={`Choose ${label.toLowerCase()}`}>
          <Stack direction="row" alignItems="center" justifyContent="space-between" sx={{ mb: 1 }}>
            <IconButton size="small" disabled={!canPrev} onClick={() => setView(prevKey)} aria-label="Previous month"><PrevIcon /></IconButton>
            <Typography variant="subtitle2" aria-live="polite">{MONTHS[vm - 1]} {vy}</Typography>
            <IconButton size="small" disabled={!canNext} onClick={() => setView(nextKey)} aria-label="Next month"><NextIcon /></IconButton>
          </Stack>

          <Box ref={grid} role="grid" onKeyDown={onGridKey} sx={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', rowGap: 0.5, justifyItems: 'center' }}>
            {WEEKDAYS.map((w) => (
              <Typography key={w} variant="caption" color="text.secondary" sx={{ fontWeight: 600, py: 0.5 }} role="columnheader">{w}</Typography>
            ))}
            {cells.map((s, i) => {
              if (!s) return <Box key={`b${i}`} sx={{ width: 36, height: 36 }} />;
              const ok = allowed(s);
              const selected = s === value;
              const isToday = s === today;
              const btn = (
                <ButtonBase data-day={s} disabled={!ok} tabIndex={s === focus ? 0 : -1} onClick={() => pick(s)}
                  aria-label={fmtDate(s)} aria-selected={selected} aria-disabled={!ok} role="gridcell"
                  sx={(t) => ({
                    width: 36, height: 36, borderRadius: '50%', fontSize: 14, fontVariantNumeric: 'tabular-nums',
                    color: selected ? t.palette.primary.contrastText : t.palette.text.primary,
                    bgcolor: selected ? t.palette.primary.main : 'transparent',
                    fontWeight: selected || isToday ? 600 : 400,
                    border: isToday && !selected ? `1px solid ${t.palette.primary.main}` : '1px solid transparent',
                    '&:hover': { bgcolor: selected ? t.palette.primary.dark : alpha(t.palette.primary.main, 0.08) },
                    '&.Mui-focusVisible': { outline: `2px solid ${alpha(t.palette.primary.main, 0.5)}`, outlineOffset: 1 },
                    '&.Mui-disabled': { color: t.palette.text.disabled, opacity: 0.55 },
                  })}>
                  {Number(s.slice(8))}
                </ButtonBase>
              );
              // Disabled buttons swallow hover events, so the tooltip sits on a wrapper.
              return ok ? <Box key={s}>{btn}</Box> : (
                <Tooltip key={s} title={why(s)} disableInteractive>
                  <Box component="span" sx={{ cursor: 'not-allowed' }}>{btn}</Box>
                </Tooltip>
              );
            })}
          </Box>

          <Stack direction="row" gap={1} sx={{ mt: 1.5, pt: 1.5, borderTop: 1, borderColor: 'divider' }}>
            {quick.map((q) => (
              <Tooltip key={q.label} title={allowed(q.day) ? fmtDate(q.day) : why(q.day)} disableInteractive>
                <span>
                  <Button size="small" variant={value === q.day ? 'contained' : 'outlined'} disabled={!allowed(q.day)}
                    onClick={() => pick(q.day)} sx={{ borderRadius: 4, minWidth: 0, px: 1.5 }}>
                    {q.label}
                  </Button>
                </span>
              </Tooltip>
            ))}
          </Stack>
        </Box>
      </Popover>
    </Box>
  );
}
