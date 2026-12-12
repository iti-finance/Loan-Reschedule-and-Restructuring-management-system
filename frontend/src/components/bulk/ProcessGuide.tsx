import { Box, Button, Collapse, Paper, Stack, Typography } from '@mui/material';
import LoansIcon from '@mui/icons-material/FilterAltOutlined';
import SchemeIcon from '@mui/icons-material/CategoryOutlined';
import TermsIcon from '@mui/icons-material/TuneOutlined';
import RunIcon from '@mui/icons-material/PlayCircleOutline';
import SubmitIcon from '@mui/icons-material/TaskAltOutlined';
import ChevronIcon from '@mui/icons-material/ChevronRight';
import { useState } from 'react';

const KEY = 'bulkSimGuideHidden';

/** After the first run the guide starts collapsed, unless the user chose to show it. */
export function collapseGuideAfterFirstRun() {
  if (localStorage.getItem(KEY) === null) localStorage.setItem(KEY, '1');
}

// Steps 1–4 are the same as the stepper on the page (same names); step 5 happens on the results page.
const STEPS = [
  { icon: <LoansIcon />, title: 'Choose loans', text: 'Filter the loan book or paste loan numbers' },
  { icon: <SchemeIcon />, title: 'Pick scheme', text: 'Select the scheme to apply' },
  { icon: <TermsIcon />, title: 'Set terms', text: 'How every loan\'s EMI changes' },
  { icon: <RunIcon />, title: 'Review & run', text: 'Check the summary and start; it runs in the background' },
  { icon: <SubmitIcon />, title: 'Results: save & submit', text: 'See who is eligible, save chosen loans as draft proposals, then submit' },
];

/** The whole bulk simulation journey in one row; `current` (0–3) highlights where the user is. */
export default function ProcessGuide({ current }: { current: number }) {
  const [hidden, setHidden] = useState(() => localStorage.getItem(KEY) === '1');
  const toggle = () => {
    localStorage.setItem(KEY, hidden ? '0' : '1');
    setHidden(!hidden);
  };

  return (
    <Paper sx={{ px: 2, py: 1.25, mb: 2 }}>
      <Stack direction="row" alignItems="center">
        <Typography variant="subtitle2" sx={{ flex: 1 }}>
          How bulk simulation works
          {hidden && <Typography component="span" variant="caption" color="text.secondary" sx={{ ml: 1 }}>5 steps: 4 here, then the results page</Typography>}
        </Typography>
        <Button size="small" onClick={toggle}>{hidden ? 'Show' : 'Hide'}</Button>
      </Stack>
      <Collapse in={!hidden}>
        <Box sx={{ display: 'grid', gap: 1, pt: 1, pb: 0.5, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', md: 'repeat(5, 1fr)' } }}>
          {STEPS.map((s, i) => {
            const state = i < current ? 'done' : i === current ? 'now' : 'later';
            return (
              <Stack key={s.title} direction="row" gap={1} alignItems="flex-start" sx={{ position: 'relative' }}>
                <Box sx={{
                  width: 36, height: 36, borderRadius: '50%', flexShrink: 0, display: 'grid', placeItems: 'center',
                  bgcolor: state === 'now' ? 'primary.main' : state === 'done' ? 'primary.light' : 'action.hover',
                  color: state === 'later' ? 'text.secondary' : 'primary.contrastText',
                  '& svg': { fontSize: 20 },
                }}>{s.icon}</Box>
                <Box sx={{ minWidth: 0, flex: 1 }}>
                  <Typography variant="body2" fontWeight={state === 'now' ? 700 : 600}
                    color={state === 'later' ? 'text.secondary' : 'text.primary'}>
                    {i + 1}. {s.title}
                  </Typography>
                  <Typography variant="caption" color="text.secondary" sx={{ display: 'block', lineHeight: 1.35 }}>{s.text}</Typography>
                </Box>
                {i < STEPS.length - 1 && (
                  <ChevronIcon fontSize="small" sx={{ color: 'text.disabled', mt: 1, display: { xs: 'none', md: 'block' } }} />
                )}
              </Stack>
            );
          })}
        </Box>
        <Typography variant="caption" color="text.secondary">
          Steps 1–4 are on this page; step 5 opens on the results page after the run. Nothing is saved as a proposal until
          you choose to, and each proposal then follows the normal checker and approver workflow.
        </Typography>
      </Collapse>
    </Paper>
  );
}
