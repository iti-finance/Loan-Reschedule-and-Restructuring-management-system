import { Box, Button, Divider, Paper, Stack, TextField, Tooltip, Typography } from '@mui/material';
import CopyIcon from '@mui/icons-material/ContentCopy';
import EditIcon from '@mui/icons-material/Edit';
import { Fragment, ReactNode, useState } from 'react';
import type { ScheduleRow } from '../api/types';
import { fmtDate, inr, titleCase, toNumber } from '../utils/format';

/** Amounts (₹36,700 / ₹13,17,286.50) and dates (15 Feb 2027) are shown in bold. */
const FIGURE = /(₹\s?[\d,]+(?:\.\d+)?|\b\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{4}\b)/g;

function emphasise(s: string): ReactNode {
  return s.split(FIGURE).map((part, i) => (i % 2 === 1 ? <b key={i}>{part}</b> : <Fragment key={i}>{part}</Fragment>));
}

type Block = { kind: 'heading' | 'para' | 'note'; text: string };

/** Same conventions as the backend PDF: "# " heading, "Note:" footnote. Older texts end with an unmarked disclaimer. */
function blocks(text: string): Block[] {
  return text.split('\n').map((l) => l.trim()).filter(Boolean).map((s): Block => {
    if (s.startsWith('# ')) return { kind: 'heading', text: s.slice(2).trim() };
    if (/^note:/i.test(s) || s.startsWith('This proposal is indicative')) return { kind: 'note', text: s };
    return { kind: 'para', text: s };
  });
}

interface Glance { label: string; value: string; note?: string }

const monthYear = (d: string) => new Date(d).toLocaleDateString('en-IN', { month: 'short', year: '2-digit' }).replace(' ', " '");

/**
 * "At a glance": the payment phases of the proposed schedule (runs of the same EMI, e.g. ₹0 × 2, ₹8,000 × 6,
 * ₹14,220 × 28 with a smaller final one), then the extra interest. Built from the schedule rows, never typed in.
 */
function glanceOf(rows: ScheduleRow[], currentEmi: number, extraInterest: number | null): Glance[] {
  const phases: { emi: number; from: string; to: string; n: number; final?: number }[] = [];
  rows.forEach((r, i) => {
    const emi = toNumber(r.emi);
    const p = phases[phases.length - 1];
    if (p && p.emi === emi) { p.n += 1; p.to = r.due_date; return; }
    // a different last instalment closes the loan: shown as the final amount of the phase before it
    if (p && i === rows.length - 1) { p.n += 1; p.to = r.due_date; p.final = emi; return; }
    phases.push({ emi, from: r.due_date, to: r.due_date, n: 1 });
  });
  const out: Glance[] = phases.slice(0, 4).map((p, i) => {
    const span = p.n === 1 ? monthYear(p.from) : `${monthYear(p.from)} – ${monthYear(p.to)}`;
    const diff = p.emi - currentEmi;
    return {
      label: `${i === 0 ? 'Next' : i === phases.length - 1 ? 'Then' : 'Following'} ${p.n} month${p.n === 1 ? '' : 's'} (${span})`,
      value: `${inr(p.emi)} / month`,
      note: [p.emi === 0 ? 'No EMI' : Math.abs(diff) >= 1 ? `${diff < 0 ? '−' : '+'}${inr(Math.abs(diff))} vs current` : 'Same as current',
        p.final != null ? `final ${inr(p.final)}` : ''].filter(Boolean).join(' · '),
    };
  });
  if (extraInterest != null && rows.length) {
    out.push({
      label: 'Extra interest cost',
      value: `${extraInterest > 0 ? '+' : extraInterest < 0 ? '−' : ''}${inr(Math.abs(extraInterest))}`,
      note: `Last EMI ${fmtDate(rows[rows.length - 1].due_date)}`,
    });
  }
  return out;
}

/** Plain text for pasting into a message: salutation, reference, key figures, then the explanation without markers. */
function plain(salutation: string, reference: string, glance: Glance[], text: string): string {
  const key = glance.length ? `AT A GLANCE\n${glance.map((g) => `• ${g.label}: ${g.value}${g.note ? ` (${g.note})` : ''}`).join('\n')}\n\n` : '';
  const body = blocks(text).map((b) => (b.kind === 'heading' ? b.text.toUpperCase() : b.text)).join('\n\n');
  return `${salutation}\n${reference}\n\n${key}${body}`;
}

export default function ExplanationView({
  text, customerName, loanNumber, vehicle, editable, edited, generated, onChange, onSave, schedule, currentEmi, extraInterest,
}: {
  text: string; customerName: string; loanNumber: string; vehicle?: string | null;
  editable: boolean; edited: boolean; generated: string;
  onChange: (t: string) => void; onSave: () => Promise<void> | void;
  /** The proposed schedule and comparison figures, for the "At a glance" strip (omitted = no strip). */
  schedule?: ScheduleRow[]; currentEmi?: number; extraInterest?: number | null;
}) {
  const [editing, setEditing] = useState(false);
  const [copied, setCopied] = useState(false);
  const [original, setOriginal] = useState(text);  // restored on Cancel
  // names come from the LMS in capitals: a letter reads better as "Pavan Santosh Adhav"
  const salutation = `Dear ${titleCase(customerName)},`;
  const reference = `Loan ${loanNumber}${vehicle ? ` · Vehicle ${vehicle}` : ''}`;
  const glance = schedule?.length && currentEmi != null ? glanceOf(schedule, currentEmi, extraInterest ?? null) : [];
  const copy = () => navigator.clipboard?.writeText(plain(salutation, reference, glance, text)).then(() => {
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  });
  const notes = blocks(text).filter((b) => b.kind === 'note');

  return (
    <Paper sx={{ p: 2, mb: 2 }}>
      <Stack direction="row" alignItems="center" gap={1} sx={{ mb: 1.5, flexWrap: 'wrap' }}>
        <Typography variant="subtitle1" sx={{ flexGrow: 1 }}>
          Borrower explanation {edited && <Typography component="span" variant="caption" color="warning.main">(edited by maker)</Typography>}
        </Typography>
        {!editing && (
          <Tooltip title="Copy with the salutation, ready to paste into a message">
            <Button size="small" startIcon={<CopyIcon />} onClick={copy}>{copied ? 'Copied' : 'Copy text'}</Button>
          </Tooltip>
        )}
        {editable && !editing && (
          <Button size="small" variant="outlined" startIcon={<EditIcon />} onClick={() => { setOriginal(text); setEditing(true); }}>Edit</Button>
        )}
      </Stack>

      {editing ? (
        <>
          <TextField multiline minRows={12} fullWidth value={text} onChange={(e) => onChange(e.target.value)}
            helperText='Start a line with "# " for a section heading, or "Note:" for a footnote. Amounts and dates are bolded automatically.' />
          <Stack direction="row" gap={1} sx={{ mt: 1 }}>
            <Button variant="contained" onClick={async () => { await onSave(); setEditing(false); }}>Save explanation</Button>
            <Button onClick={() => { onChange(original); setEditing(false); }}>Cancel</Button>
            {text !== generated && (
              <Tooltip title="Replace the text with the system-generated wording, which matches the calculated figures. Save to keep it.">
                <Button color="inherit" sx={{ ml: 'auto' }} onClick={() => onChange(generated)}>Reset to system text</Button>
              </Tooltip>
            )}
          </Stack>
        </>
      ) : (
        <Box sx={{ border: 1, borderColor: 'divider', borderRadius: 1, p: { xs: 2, md: 3 } }}>
          <Typography variant="body1" sx={{ fontWeight: 600 }}>{salutation}</Typography>
          <Typography variant="caption" color="text.secondary" component="div" sx={{ mb: 2 }}>{reference}</Typography>
          {glance.length > 0 && (
            <Box sx={{
              display: 'grid', gap: 1, mb: 2.5,
              gridTemplateColumns: { xs: '1fr 1fr', md: `repeat(${glance.length}, minmax(0, 1fr))` },
            }}>
              {glance.map((g) => (
                <Box key={g.label} sx={{ p: 1.25, borderRadius: 1, bgcolor: 'action.hover' }}>
                  <Typography variant="caption" color="text.secondary" component="div" sx={{ lineHeight: 1.3 }}>{g.label}</Typography>
                  <Typography variant="subtitle2" sx={{ fontVariantNumeric: 'tabular-nums' }}>{g.value}</Typography>
                  {g.note && <Typography variant="caption" color="text.secondary" component="div" sx={{ lineHeight: 1.3 }}>{g.note}</Typography>}
                </Box>
              ))}
            </Box>
          )}
          {blocks(text).filter((b) => b.kind !== 'note').map((b, i) => (b.kind === 'heading'
            ? <Typography key={i} variant="overline" color="primary" component="h3" sx={{ display: 'block', mt: i ? 2 : 0, lineHeight: 2, fontWeight: 700 }}>{b.text}</Typography>
            : <Typography key={i} variant="body2" sx={{ mb: 1.25, lineHeight: 1.7 }}>{emphasise(b.text)}</Typography>))}
          {notes.length > 0 && (
            <>
              <Divider sx={{ my: 1.5 }} />
              {notes.map((b, i) => <Typography key={i} variant="caption" color="text.secondary" component="p" sx={{ m: 0 }}>{b.text}</Typography>)}
            </>
          )}
        </Box>
      )}

      {edited && (
        <details style={{ marginTop: 8 }}>
          <summary><Typography variant="caption">Show system-generated text</Typography></summary>
          <Typography variant="body2" sx={{ whiteSpace: 'pre-line', mt: 1, color: 'text.secondary' }}>{generated}</Typography>
        </details>
      )}
    </Paper>
  );
}
