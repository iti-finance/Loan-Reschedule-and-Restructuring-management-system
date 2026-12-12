import {
  Box, Button, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TableSortLabel, Tooltip, Typography,
} from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';
import { useState } from 'react';
import type { DashboardGroup } from '../../api/types';
import { inr, inrCompact, num, toNumber } from '../../utils/format';
import { useChartColors } from '../../chartColors';
import ChartCard from './ChartCard';

type SortKey = 'name' | 'cases' | 'pending' | 'approval_rate' | 'avg_tat_days' | 'emi_relief';

const COLUMNS: { key: SortKey; label: string; numeric: boolean; hint?: string }[] = [
  { key: 'name', label: 'Branch', numeric: false },
  { key: 'cases', label: 'Proposals', numeric: true, hint: 'Bar split: rescheduling / restructuring' },
  { key: 'pending', label: 'Pending', numeric: true },
  { key: 'approval_rate', label: 'Approval', numeric: true, hint: 'Approved out of decided' },
  { key: 'avg_tat_days', label: 'Avg TAT', numeric: true, hint: 'Days from submission to decision' },
  { key: 'emi_relief', label: 'EMI relief', numeric: true, hint: 'Monthly' },
];
const TOP = 8;

function sortValue(r: DashboardGroup, k: SortKey): number | string {
  if (k === 'name') return r.name ?? '';
  if (k === 'emi_relief') return toNumber(r.emi_relief);
  return r[k] ?? -1; // no decisions yet sorts last
}

interface Props {
  rows?: DashboardGroup[];
  selectedId?: string;
  /** Omitted for branch-restricted users, who cannot change the branch. */
  /** ``picked``: the branch was already in the filter (so the click removes it). */
  onSelect?: (id: number | undefined, picked: boolean) => void;
  loading?: boolean;
}

/** ⑦ Branches side by side; click a row to filter the whole dashboard to that branch. */
export default function BranchLeaderboard({ rows = [], selectedId, onSelect, loading }: Props) {
  const theme = useTheme();
  const { resch: RESCH, restr: RESTR } = useChartColors();
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'cases', desc: true });
  const [all, setAll] = useState(false);
  const sorted = [...rows].sort((a, b) => {
    const x = sortValue(a, sort.key);
    const y = sortValue(b, sort.key);
    const c = typeof x === 'string' ? x.localeCompare(String(y)) : x - (y as number);
    return sort.desc ? -c : c;
  });
  const shown = all ? sorted : sorted.slice(0, TOP);
  const max = Math.max(1, ...rows.map((r) => r.cases));

  return (
    <ChartCard title="Branch leaderboard"
      subtitle={onSelect ? 'Click a branch to filter the dashboard to it' : 'Your branch'}
      loading={loading} empty={!rows.length} chart={false} height={300}
      action={rows.length > TOP ? (
        <Button onClick={() => setAll(!all)}>{all ? `Top ${TOP}` : `Show all ${rows.length}`}</Button>
      ) : undefined}>
      <TableContainer sx={{ maxHeight: all ? 420 : undefined }}>
        <Table size="small" stickyHeader>
          <TableHead>
            <TableRow>
              {COLUMNS.map((c) => (
                <TableCell key={c.key} align={c.numeric ? 'right' : 'left'} sortDirection={sort.key === c.key ? (sort.desc ? 'desc' : 'asc') : false}
                  sx={{ bgcolor: 'background.paper', fontWeight: 600 }}>
                  <Tooltip title={c.hint ?? ''}>
                    <TableSortLabel active={sort.key === c.key} direction={sort.key === c.key && !sort.desc ? 'asc' : 'desc'}
                      onClick={() => setSort({ key: c.key, desc: sort.key === c.key ? !sort.desc : c.key !== 'name' })}>
                      {c.label}
                    </TableSortLabel>
                  </Tooltip>
                </TableCell>
              ))}
            </TableRow>
          </TableHead>
          <TableBody>
            {shown.map((r) => {
              // the branch filter may hold several ids, comma-separated
              const selected = selectedId !== undefined && selectedId.split(',').includes(String(r.id));
              return (
                <TableRow key={r.id ?? r.name} hover={Boolean(onSelect)} selected={selected}
                  onClick={onSelect ? () => onSelect(r.id, selected) : undefined}
                  sx={{ cursor: onSelect ? 'pointer' : 'default', '&.Mui-selected': { bgcolor: alpha(theme.palette.primary.main, 0.08) } }}>
                  <TableCell sx={{ fontWeight: 500 }}>{r.name}</TableCell>
                  <TableCell align="right">
                    <Stack direction="row" alignItems="center" justifyContent="flex-end" gap={1}>
                      <Tooltip title={`${num(r.rescheduling)} rescheduling · ${num(r.restructuring)} restructuring`}>
                        <Box sx={{ width: 72, height: 8, display: 'flex', gap: '2px' }} aria-hidden>
                          <Box sx={{ width: `${(r.rescheduling / max) * 100}%`, bgcolor: RESCH, borderRadius: '4px 0 0 4px' }} />
                          <Box sx={{ width: `${(r.restructuring / max) * 100}%`, bgcolor: RESTR, borderRadius: '0 4px 4px 0' }} />
                        </Box>
                      </Tooltip>
                      <Typography variant="body2" sx={{ minWidth: 28, fontWeight: 600 }}>{num(r.cases)}</Typography>
                    </Stack>
                  </TableCell>
                  <TableCell align="right" sx={{ color: r.pending ? 'text.primary' : 'text.disabled' }}>{num(r.pending)}</TableCell>
                  <TableCell align="right">{r.approval_rate === null ? '–' : `${r.approval_rate}%`}</TableCell>
                  <TableCell align="right">{r.avg_tat_days === null ? '–' : `${r.avg_tat_days} d`}</TableCell>
                  <TableCell align="right">
                    <Tooltip title={inr(r.emi_relief)}><span>{inrCompact(r.emi_relief)}</span></Tooltip>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </TableContainer>
    </ChartCard>
  );
}
