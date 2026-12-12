import {
  Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Divider, LinearProgress, Paper,
  Stack, Table, TableBody, TableCell, TableHead, TableRow, Tooltip, Typography,
} from '@mui/material';
import RunIcon from '@mui/icons-material/PlayArrow';
import { ReactNode, useState } from 'react';
import type { DpdBucket, MatchSummary } from '../../api/types';
import { inr, inrCompact, placeName } from '../../utils/format';
import { DPD_BUCKETS } from './LoanCriteriaPanel';

/** One teal ramp, light → dark with rising DPD (ordinal; validated: monotone, 5° hue spread, light end 2.1:1 on #FBF8F6). */
const DPD_COLORS: Record<DpdBucket, string> = {
  '0': '#72BAAF', '1-30': '#479D90', '31-60': '#2A8073', '61-90': '#1C5F57', '90+': '#123D39',
};

function DpdMix({ m }: { m: MatchSummary }) {
  const total = DPD_BUCKETS.reduce((s, b) => s + (m.dpd_mix[b] ?? 0), 0);
  if (!total) return null;
  return (
    <Box>
      <Typography variant="caption" color="text.secondary">DPD mix</Typography>
      <Box sx={{ display: 'flex', gap: '2px', height: 10, my: 0.5 }} role="img"
        aria-label={DPD_BUCKETS.map((b) => `${b} DPD: ${m.dpd_mix[b]}`).join(', ')}>
        {DPD_BUCKETS.filter((b) => m.dpd_mix[b]).map((b, i, arr) => (
          <Tooltip key={b} title={`${b} DPD: ${m.dpd_mix[b].toLocaleString('en-IN')} loans (${Math.round((m.dpd_mix[b] / total) * 100)}%)`}>
            <Box sx={{
              flex: m.dpd_mix[b], minWidth: 4, bgcolor: DPD_COLORS[b],
              borderTopLeftRadius: i === 0 ? 4 : 0, borderBottomLeftRadius: i === 0 ? 4 : 0,
              borderTopRightRadius: i === arr.length - 1 ? 4 : 0, borderBottomRightRadius: i === arr.length - 1 ? 4 : 0,
            }} />
          </Tooltip>
        ))}
      </Box>
      <Stack direction="row" flexWrap="wrap" columnGap={1.25} rowGap={0.25}>
        {DPD_BUCKETS.map((b) => (
          <Stack key={b} direction="row" alignItems="center" gap={0.5}>
            <Box sx={{ width: 8, height: 8, borderRadius: '2px', bgcolor: DPD_COLORS[b] }} />
            <Typography variant="caption" color={m.dpd_mix[b] ? 'text.primary' : 'text.disabled'}>
              {b}: {m.dpd_mix[b].toLocaleString('en-IN')}
            </Typography>
          </Stack>
        ))}
      </Stack>
    </Box>
  );
}

function LoansDialog({ m, open, onClose }: { m: MatchSummary; open: boolean; onClose: () => void }) {
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="lg">
      <DialogTitle>Matching loans</DialogTitle>
      <DialogContent>
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>Loan_No</TableCell><TableCell>Customer</TableCell><TableCell>Branch</TableCell><TableCell>Product</TableCell>
              <TableCell align="right">DPD</TableCell><TableCell align="right">POS</TableCell><TableCell align="right">EMI</TableCell>
              <TableCell align="right">EMIs pending</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {m.sample.map((x) => (
              <TableRow key={x.id}>
                <TableCell>{x.loan_account_number}</TableCell><TableCell>{x.customer_name}</TableCell>
                <TableCell>{placeName(x.branch)}</TableCell><TableCell>{x.product}</TableCell>
                <TableCell align="right">{x.current_dpd}</TableCell><TableCell align="right">{inr(x.principal_outstanding)}</TableCell>
                <TableCell align="right">{inr(x.emi_amount)}</TableCell><TableCell align="right">{x.emis_pending}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {m.count > m.sample.length && (
          <Typography variant="caption" color="text.secondary">
            Showing the {m.sample.length} highest-DPD loans of {m.count.toLocaleString('en-IN')}.
          </Typography>
        )}
      </DialogContent>
      <DialogActions><Button onClick={onClose}>Close</Button></DialogActions>
    </Dialog>
  );
}

function Section({ label, children, onEdit }: { label: string; children: ReactNode; onEdit?: () => void }) {
  return (
    <Box>
      <Stack direction="row" alignItems="center">
        <Typography variant="caption" color="text.secondary" sx={{ flex: 1 }}>{label}</Typography>
        {onEdit && <Button size="small" sx={{ minWidth: 0, py: 0 }} onClick={onEdit}>Change</Button>}
      </Stack>
      {children}
    </Box>
  );
}

export interface Nav {
  step: number; last: number; canNext: boolean; running: boolean; canRun: boolean;
  onBack: () => void; onNext: () => void; onRun: () => void; onGo: (step: number) => void;
}

/** What the run will cover so far, with the step buttons. Sticky beside the steps on wide screens. */
export default function SummaryPanel({ m, loading, scheme, terms, nav, wholeBook }: {
  m: MatchSummary | null; loading: boolean; scheme: string[] | null; terms: string | null; nav: Nav;
  /** no filter narrows the selection */ wholeBook?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const count = m ? m.count.toLocaleString('en-IN') : '–';
  return (
    <Paper sx={{ p: 2, position: 'relative', overflow: 'hidden' }}>
      {loading && <LinearProgress sx={{ position: 'absolute', top: 0, left: 0, right: 0 }} />}
      <Typography variant="overline" color="text.secondary">Your bulk simulation</Typography>
      <Stack gap={1.5} divider={<Divider flexItem />}>
        <Section label="Loans" onEdit={nav.step > 0 ? () => nav.onGo(0) : undefined}>
          <Stack direction="row" alignItems="baseline" gap={1.5} flexWrap="wrap">
            <Typography variant="h4" fontWeight={600} color={m?.exceeds_limit ? 'error.main' : 'text.primary'}>{count}</Typography>
            {m && (
              <Tooltip title={`Total POS ${inr(m.total_pos)}`}>
                <Typography variant="body1" color="text.secondary">POS {inrCompact(m.total_pos)}</Typography>
              </Tooltip>
            )}
            {wholeBook && m && m.count > 0 && (
              <Tooltip title="No filters are set: every loan you can access is selected. Add filters or paste loan numbers to narrow the run.">
                <Chip size="small" color="warning" variant="outlined" label="Whole book" />
              </Tooltip>
            )}
          </Stack>
          {m && m.count > 0 && <Box sx={{ mt: 1 }}><DpdMix m={m} /></Box>}
          {m && m.count > 0 && <Button size="small" sx={{ mt: 0.5, px: 0 }} onClick={() => setOpen(true)}>View loans</Button>}
          {m?.exceeds_limit && (
            <Alert severity="warning" sx={{ mt: 1 }}>At most {m.limit.toLocaleString('en-IN')} loans per run. Narrow the criteria.</Alert>
          )}
          {m && m.count === 0 && <Alert severity="info" sx={{ mt: 1 }}>No loans match. Widen the criteria.</Alert>}
        </Section>
        <Section label="Scheme" onEdit={nav.step > 1 ? () => nav.onGo(1) : undefined}>
          {scheme?.length
            ? scheme.map((s, i) => <Typography key={i} variant="body2" fontWeight={i === 0 ? 600 : 400}>{s}</Typography>)
            : <Typography variant="body2" color="text.disabled">Not chosen yet</Typography>}
        </Section>
        <Section label="Terms" onEdit={nav.step > 2 ? () => nav.onGo(2) : undefined}>
          {terms
            ? <Typography variant="body2" fontWeight={600}>{terms}</Typography>
            : <Typography variant="body2" color="text.disabled">Not set yet</Typography>}
        </Section>
      </Stack>
      <NavButtons nav={nav} count={count} sx={{ mt: 2 }} />
      {m && <LoansDialog m={m} open={open} onClose={() => setOpen(false)} />}
    </Paper>
  );
}

export function NavButtons({ nav, count, sx }: { nav: Nav; count: string; sx?: object }) {
  return (
    <Stack direction="row" gap={1} sx={sx}>
      <Button disabled={nav.step === 0} onClick={nav.onBack}>Back</Button>
      <Box sx={{ flex: 1 }} />
      {nav.step < nav.last
        ? <Button variant="contained" disabled={!nav.canNext} onClick={nav.onNext}>Next</Button>
        : <Button variant="contained" disabled={nav.running || !nav.canRun} onClick={nav.onRun}
            startIcon={nav.running ? <CircularProgress size={16} color="inherit" /> : <RunIcon />}>
            Run on {count} loans
          </Button>}
    </Stack>
  );
}

/** Narrow screens: a slim bar pinned to the bottom with the count and the step buttons. */
export function SummaryBar({ m, loading, nav, wholeBook }: { m: MatchSummary | null; loading: boolean; nav: Nav; wholeBook?: boolean }) {
  const count = m ? m.count.toLocaleString('en-IN') : '–';
  return (
    <Paper elevation={8} sx={{ position: 'sticky', bottom: 0, mt: 2, p: 1.5, zIndex: 2 }}>
      {loading && <LinearProgress sx={{ position: 'absolute', top: 0, left: 0, right: 0 }} />}
      <Stack direction="row" alignItems="center" gap={1.5}>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography variant="subtitle2" color={m?.exceeds_limit ? 'error.main' : undefined}>{count} loans</Typography>
          {m && (
            <Typography variant="caption" color="text.secondary">
              POS {inrCompact(m.total_pos)}
              {wholeBook && m.count > 0 && <Box component="span" sx={{ color: 'warning.main' }}> · whole book, no filters</Box>}
            </Typography>
          )}
        </Box>
        <NavButtons nav={nav} count={count} />
      </Stack>
    </Paper>
  );
}
