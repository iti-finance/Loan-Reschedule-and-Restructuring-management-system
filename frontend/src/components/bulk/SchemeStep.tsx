import { Alert, Box, Button, Chip, IconButton, Paper, Stack, Tooltip, Typography } from '@mui/material';
import UpIcon from '@mui/icons-material/ArrowUpward';
import DownIcon from '@mui/icons-material/ArrowDownward';
import CloseIcon from '@mui/icons-material/Close';
import RadioOnIcon from '@mui/icons-material/RadioButtonChecked';
import RadioOffIcon from '@mui/icons-material/RadioButtonUnchecked';
import BoxOffIcon from '@mui/icons-material/CheckBoxOutlineBlank';
import SingleIcon from '@mui/icons-material/LooksOneOutlined';
import CompareIcon from '@mui/icons-material/CompareArrows';
import AutoIcon from '@mui/icons-material/AutoAwesomeOutlined';
import { ReactNode } from 'react';
import type { ActiveVersion, SchemeMode } from '../../api/types';
import { inr } from '../../utils/format';

export const SCHEME_MODES: { mode: SchemeMode; title: string; text: string; icon: ReactNode }[] = [
  { mode: 'SINGLE', title: 'One scheme', text: 'Apply one scheme to every loan.', icon: <SingleIcon /> },
  { mode: 'COMPARE', title: 'Compare schemes', text: 'Run every chosen scheme on every loan and see them side by side.', icon: <CompareIcon /> },
  { mode: 'AUTO', title: 'Best fit', text: 'Each loan gets the first scheme in your order that it qualifies for.', icon: <AutoIcon /> },
];

export const schemeLabel = (v: ActiveVersion) => `${v.scheme_name} v${v.version_no}`;

/** "Maharashtra" / "Maharashtra, Goa" / "Maharashtra, Goa +3": short text, the full list goes in a tooltip. */
function listed(names: string[], one: string, many: string) {
  const text = names.length <= 2 ? names.join(', ') : `${names.slice(0, 2).join(', ')} +${names.length - 2}`;
  return { label: `${names.length === 1 ? one : many}: ${text}`, tip: names.length > 2 ? names.join(', ') : undefined };
}

function dpdRule(min?: number | null, max?: number | null) {
  if (min != null && max != null) return min === max ? `DPD ${min} only` : `DPD ${min}–${max}`;
  return min != null ? `DPD ≥ ${min}` : `DPD ≤ ${max}`;
}

function rules(v: ActiveVersion): { label: string; tip?: string }[] {
  const c = v.config;
  return [
    (c.dpd_min != null || c.dpd_max != null) && { label: dpdRule(c.dpd_min, c.dpd_max) },
    c.max_additional_tenure != null && { label: `Max +${c.max_additional_tenure} months` },
    c.eligible_states?.length && listed(c.eligible_states, 'State', 'States'),
    c.eligible_products?.length && listed(c.eligible_products, 'Product', 'Products'),
    c.eligible_branches?.length && listed(c.eligible_branches, 'Branch', 'Branches'),
    c.min_pos != null && { label: `POS ≥ ${inr(c.min_pos)}` },
    c.min_emis_pending != null && { label: `Min ${c.min_emis_pending} EMIs pending` },
    c.allow_moratorium && { label: 'Moratorium allowed' },
    c.allow_reduced_emi && { label: 'Reduced EMI allowed' },
  ].filter(Boolean) as { label: string; tip?: string }[];
}

/** "173 of 687 selected loans meet the loan rules", coloured by how many fit. */
function FitBadge({ n, of }: { n: number | null | undefined; of: number | null }) {
  if (n === undefined) return <Typography variant="caption" color="text.secondary">Checking the selected loans…</Typography>;
  if (n === null || of === null) return <Typography variant="caption" color="text.secondary">Could not check the selected loans</Typography>;
  const color = n === 0 ? 'error' : n < of ? 'warning' : 'success';
  return (
    <Tooltip title="Selected loans that meet this scheme's loan rules (DPD, state, product, branch, POS, EMIs pending). The run also checks the terms, so the final eligible count can be lower.">
      <Chip size="small" color={color} variant={n === 0 ? 'outlined' : 'filled'}
        label={n === of ? `All ${of.toLocaleString('en-IN')} selected loans fit` : `${n.toLocaleString('en-IN')} of ${of.toLocaleString('en-IN')} selected loans fit`} />
    </Tooltip>
  );
}

/** Step 2: which scheme(s), and how they are applied. */
export default function SchemeStep({ versions, mode, chosen, onToggle, onMove, onMatch, note, onNoteClose, fits = {}, selected = null }: {
  versions: ActiveVersion[]; mode: SchemeMode; chosen: number[];
  onToggle: (id: number) => void; onMove: (i: number, d: number) => void; onMatch: (v: ActiveVersion) => void;
  note: string | null; onNoteClose: () => void;
  /** per scheme version: selected loans meeting its loan rules (undefined while counting, null on error) */
  fits?: Record<number, number | null>; selected?: number | null;
}) {
  const chosenVersions = chosen.map((id) => versions.find((v) => v.id === id)).filter(Boolean) as ActiveVersion[];
  const usable = versions.filter((v) => v.currently_valid);

  return (
    <Stack gap={2}>
      <Paper sx={{ p: 2 }}>
        <Stack direction="row" alignItems="baseline" gap={1} sx={{ mb: 1 }}>
          <Typography variant="subtitle1" sx={{ flex: 1 }}>
            {mode === 'SINGLE' ? 'Select the scheme to apply' : 'Select two or more schemes'}
          </Typography>
          <Typography variant="body2" color={chosen.length ? 'primary.main' : 'text.secondary'} fontWeight={chosen.length ? 600 : 400}>
            {mode === 'SINGLE'
              ? (chosen.length ? '1 selected' : 'None selected yet')
              : `${chosen.length} selected`}
          </Typography>
        </Stack>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5, mt: -0.5 }}>
          {mode === 'SINGLE'
            ? `${usable.length} active scheme${usable.length === 1 ? '' : 's'} available. One scheme per run: click a card to select it. To apply another scheme to other loans, start a separate run.`
            : 'Click the schemes to include; click again to remove.'}
        </Typography>
        {versions.length === 0 && <Alert severity="warning">No active scheme. Ask an administrator to activate one under Scheme configuration.</Alert>}
        {usable.length === 0 && versions.length > 0 && <Alert severity="warning" sx={{ mb: 1 }}>No scheme is within its validity dates today.</Alert>}
        <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' } }}>
          {(['RESCHEDULING', 'RESTRUCTURING'] as const).map((t) => (
            // a column: grid rows stretch, and the last card fills the column, so card bottoms line up across columns
            <Box key={t} sx={{ display: 'flex', flexDirection: 'column', '& > .scheme-card:last-child': { flexGrow: 1 } }}>
              <Typography variant="overline" color="text.secondary">
                {t === 'RESCHEDULING' ? 'Rescheduling · EMI and tenure only' : 'Restructuring · also capitalises overdue'}
              </Typography>
              {versions.filter((v) => v.scheme_type === t).length === 0 && (
                <Typography variant="body2" color="text.secondary">None active.</Typography>
              )}
              {versions.filter((v) => v.scheme_type === t).map((v) => {
                const on = chosen.includes(v.id);
                const order = chosen.indexOf(v.id) + 1;
                const r = rules(v);
                return (
                  <Paper key={v.id} variant="outlined" className="scheme-card" onClick={() => v.currently_valid && onToggle(v.id)}
                    role="checkbox" aria-checked={on} aria-disabled={!v.currently_valid} tabIndex={v.currently_valid ? 0 : -1}
                    onKeyDown={(e) => { if ((e.key === 'Enter' || e.key === ' ') && v.currently_valid) { e.preventDefault(); onToggle(v.id); } }}
                    sx={{
                      p: 1.5, mb: 1, borderWidth: 2, display: 'flex', flexDirection: 'column', borderColor: on ? 'primary.main' : 'divider',
                      bgcolor: on ? 'action.selected' : undefined,
                      cursor: v.currently_valid ? 'pointer' : 'not-allowed', opacity: v.currently_valid ? 1 : 0.5,
                      '&:hover': v.currently_valid ? { borderColor: on ? 'primary.main' : 'text.secondary' } : undefined,
                      '&:focus-visible': { outline: '2px solid', outlineColor: 'primary.main', outlineOffset: 2 },
                    }}>
                    <Stack direction="row" alignItems="flex-start" gap={1}>
                      <Box sx={{ width: 24, pt: 0.25, color: on ? 'primary.main' : 'text.secondary', display: 'flex' }}>
                        {mode === 'SINGLE'
                          ? (on ? <RadioOnIcon fontSize="small" /> : <RadioOffIcon fontSize="small" />)
                          : on
                            ? <Chip size="small" color="primary" label={order} sx={{ height: 20, minWidth: 20 }} />
                            : <BoxOffIcon fontSize="small" />}
                      </Box>
                      <Box sx={{ flex: 1 }}>
                        <Typography fontWeight={on ? 600 : 500}>
                          {schemeLabel(v)}{v.currently_valid ? '' : ' (outside validity dates)'}
                        </Typography>
                        <Stack direction="row" gap={0.5} flexWrap="wrap" sx={{ mt: 0.5 }}>
                          {r.length
                            ? r.map((x) => (
                              <Tooltip key={x.label} title={x.tip ?? ''}>
                                <Chip size="small" variant="outlined" label={x.label} />
                              </Tooltip>
                            ))
                            : <Typography variant="caption" color="text.secondary">No eligibility limits</Typography>}
                        </Stack>
                      </Box>
                    </Stack>
                    {/* footer, pinned to the card bottom; its button never selects the card */}
                    <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap"
                      sx={{ mt: 'auto', pt: 1.25, borderTop: 1, borderColor: 'divider' }}
                      onClick={(e) => e.stopPropagation()}>
                      <Box sx={{ flex: 1, minWidth: 0 }}><FitBadge n={fits[v.id]} of={selected} /></Box>
                      {(() => {
                        const n = fits[v.id];
                        const narrows = typeof n === 'number' && selected !== null && n > 0 && n < selected;
                        return (
                          <Tooltip title={narrows
                            ? `Change step 1's selection to only the ${n!.toLocaleString('en-IN')} loans that meet this scheme's DPD, state, product, branch, POS and EMIs-pending rules. Your other filters stay.`
                            : n === 0 ? 'None of the selected loans meet this scheme\'s loan rules.' : 'Every selected loan already meets this scheme\'s loan rules.'}>
                            <span>
                              <Button size="small" disabled={!narrows} onClick={() => onMatch(v)}>
                                {narrows ? `Keep only these ${n!.toLocaleString('en-IN')} loans` : 'Keep only matching loans'}
                              </Button>
                            </span>
                          </Tooltip>
                        );
                      })()}
                    </Stack>
                  </Paper>
                );
              })}
            </Box>
          ))}
        </Box>
        {note && <Alert severity="info" sx={{ mt: 1 }} onClose={onNoteClose}>{note}</Alert>}

        {mode !== 'SINGLE' && chosen.length > 0 && (
          <Box sx={{ mt: 2, p: 1.5, borderRadius: 1, bgcolor: 'action.hover' }}>
            <Typography variant="body2" fontWeight={600} sx={{ mb: 0.5 }}>
              {mode === 'AUTO' ? 'Priority order: a loan gets the first scheme here it qualifies for' : 'Schemes compared'}
            </Typography>
            {chosenVersions.map((v, i) => (
              <Stack key={v.id} direction="row" alignItems="center" gap={0.5}>
                <Chip size="small" label={i + 1} sx={{ height: 20, minWidth: 20 }} />
                <Typography variant="body2" sx={{ flex: 1 }}>{schemeLabel(v)}</Typography>
                {mode === 'AUTO' && (
                  <>
                    <IconButton size="small" disabled={i === 0} onClick={() => onMove(i, -1)} aria-label="Move up"><UpIcon fontSize="small" /></IconButton>
                    <IconButton size="small" disabled={i === chosen.length - 1} onClick={() => onMove(i, 1)} aria-label="Move down"><DownIcon fontSize="small" /></IconButton>
                  </>
                )}
                <IconButton size="small" onClick={() => onToggle(v.id)} aria-label="Remove"><CloseIcon fontSize="small" /></IconButton>
              </Stack>
            ))}
            {chosen.length < 2 && <Typography variant="caption" color="error">Choose at least two schemes.</Typography>}
          </Box>
        )}
      </Paper>
    </Stack>
  );
}
