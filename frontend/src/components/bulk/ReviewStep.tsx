import { Box, Button, Paper, Stack, TextField, Typography } from '@mui/material';
import LoansIcon from '@mui/icons-material/FilterAltOutlined';
import SchemeIcon from '@mui/icons-material/CategoryOutlined';
import TermsIcon from '@mui/icons-material/TuneOutlined';
import { ReactNode } from 'react';
import type { ActiveVersion, BatchParams, MatchSummary, SchemeMode } from '../../api/types';
import { inr, inrCompact } from '../../utils/format';
import { SCHEME_MODES, schemeLabel } from './SchemeStep';
import { TERM_MODES, termsSentence } from './TermsStep';

function Card({ icon, title, onEdit, children }: { icon: ReactNode; title: string; onEdit: () => void; children: ReactNode }) {
  return (
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      <Stack direction="row" alignItems="center" gap={1} sx={{ mb: 0.75, color: 'primary.main' }}>
        {icon}
        <Typography variant="subtitle2" color="text.primary" sx={{ flex: 1 }}>{title}</Typography>
        <Button size="small" onClick={onEdit}>Edit</Button>
      </Stack>
      {children}
    </Paper>
  );
}

const NEXT = [
  ['Run', 'Every loan is simulated in the background. You can leave this page.'],
  ['Review results', 'See which loans are eligible, why others are not, and the EMI impact.'],
  ['Save drafts', 'Pick the loans to keep and save them as draft proposals.'],
  ['Submit', 'Submit the drafts. Each goes through the normal checker and approver workflow.'],
];

/** Step 4: everything in one sentence, editable cards, and what happens after Run. */
export default function ReviewStep({ m, mode, versions, params, chips, name, onName, onGo }: {
  m: MatchSummary | null; mode: SchemeMode; versions: ActiveVersion[]; params: BatchParams | null; chips: string[];
  name: string; onName: (s: string) => void; onGo: (step: number) => void;
}) {
  const sm = SCHEME_MODES.find((x) => x.mode === mode)!;
  const names = versions.map(schemeLabel);
  const schemeText = mode === 'SINGLE' ? names[0]
    : mode === 'AUTO' ? `the best fit of ${names.join(', ')}` : `${names.join(', ')} side by side`;
  const term = TERM_MODES.find((t) => t.mode === params?.tenure_mode);

  return (
    <Stack gap={2}>
      <Paper sx={{ p: 2.5, bgcolor: 'primary.main', color: 'primary.contrastText' }}>
        <Typography variant="overline" sx={{ opacity: 0.85 }}>Ready to run</Typography>
        <Typography variant="h6" sx={{ fontWeight: 400, lineHeight: 1.5 }}>
          Simulate <b>{schemeText}</b> on <b>{m?.count.toLocaleString('en-IN')} loans</b>
          {m ? <> ({inrCompact(m.total_pos)} POS)</> : null}, with <b>{termsSentence(params)}</b>.
        </Typography>
      </Paper>

      <Box sx={{ display: 'grid', gap: 1.5, gridTemplateColumns: { xs: '1fr', md: 'repeat(3, 1fr)' } }}>
        <Card icon={<LoansIcon fontSize="small" />} title="Loans" onEdit={() => onGo(0)}>
          <Typography variant="h6">{m?.count.toLocaleString('en-IN')}</Typography>
          <Typography variant="body2" color="text.secondary">POS {m ? inr(m.total_pos) : '–'}</Typography>
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.5 }}>
            {chips.length ? chips.join(' · ') : 'No criteria: every loan'}
          </Typography>
        </Card>
        <Card icon={<SchemeIcon fontSize="small" />} title="Scheme" onEdit={() => onGo(1)}>
          <Typography variant="body2" fontWeight={600}>{sm.title}</Typography>
          {names.map((n, i) => (
            <Typography key={n} variant="body2">{mode === 'SINGLE' ? '' : `${i + 1}. `}{n}</Typography>
          ))}
          <Typography variant="caption" color="text.secondary">{sm.text}</Typography>
        </Card>
        <Card icon={<TermsIcon fontSize="small" />} title="Terms" onEdit={() => onGo(2)}>
          <Typography variant="body2" fontWeight={600}>{term?.title}</Typography>
          <Typography variant="body2">{termsSentence(params).replace(/^./, (c) => c.toUpperCase())}.</Typography>
        </Card>
      </Box>

      <Paper sx={{ p: 2 }}>
        <TextField label="Name this run (optional)" value={name} onChange={(e) => onName(e.target.value)} fullWidth
          placeholder="e.g. December collections drive – 61-90 DPD" inputProps={{ maxLength: 150 }}
          helperText="Helps you find it later under Previous runs" />
        <Typography variant="subtitle2" sx={{ mt: 2.5, mb: 1 }}>What happens next</Typography>
        <Box sx={{ display: 'grid', gap: 1.5, gridTemplateColumns: { xs: '1fr', md: 'repeat(4, 1fr)' } }}>
          {NEXT.map(([t, d], i) => (
            <Stack key={t} direction="row" gap={1} alignItems="flex-start">
              <Box sx={{
                width: 24, height: 24, borderRadius: '50%', flexShrink: 0, display: 'grid', placeItems: 'center',
                bgcolor: i === 0 ? 'primary.main' : 'action.hover', color: i === 0 ? 'primary.contrastText' : 'text.secondary',
                fontSize: 13, fontWeight: 600,
              }}>{i + 1}</Box>
              <Box>
                <Typography variant="body2" fontWeight={600}>{t}</Typography>
                <Typography variant="caption" color="text.secondary">{d}</Typography>
              </Box>
            </Stack>
          ))}
        </Box>
      </Paper>
    </Stack>
  );
}
