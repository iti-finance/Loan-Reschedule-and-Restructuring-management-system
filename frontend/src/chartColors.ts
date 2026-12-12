import { alpha, useTheme } from '@mui/material/styles';
import { costColor } from './theme';

/**
 * Colours for charts and benefit/cost cues, per colour mode. Never the coral accent: it is reserved for actions.
 *
 * Scheme pair (teal / indigo), checked with the dataviz validator, every check passing:
 *  - light on #FBF8F6: CVD ΔE 20.0, normal-vision ΔE 23.4, contrast ≥ 3:1;
 *  - dark on #1A2220: CVD ΔE 15.9, normal-vision ΔE 20.8, contrast ≥ 3:1.
 * Colour follows the scheme type, never its rank or position.
 */
export const SCHEME_LABEL: Record<string, string> = { RESCHEDULING: 'Rescheduling', RESTRUCTURING: 'Restructuring' };

export function useChartColors() {
  const t = useTheme();
  const dark = t.palette.mode === 'dark';
  const resch = dark ? '#33B5A3' : '#009683';
  const restr = dark ? '#7F86F2' : '#4F5BD5';
  return {
    dark,
    resch,
    restr,
    scheme: { RESCHEDULING: resch, RESTRUCTURING: restr } as Record<string, string>,
    /** The existing loan, drawn next to a proposal: a neutral warm grey (it is the baseline, not a series). */
    existing: dark ? '#C9C2BE' : '#5E5753',
    benefit: t.palette.success.main,
    cost: costColor(t.palette.mode),
    surface: t.palette.background.paper,
    grid: dark ? '#2C3634' : '#E8DFDB',
    tick: { fontSize: 11, fill: t.palette.text.secondary },
    muted: dark ? t.palette.grey[600] : t.palette.grey[400],
    cursorFill: alpha(t.palette.primary.main, dark ? 0.16 : 0.06),
    /** Spread onto Recharts <Tooltip> so its box follows the theme. */
    tooltip: {
      contentStyle: {
        background: t.palette.background.paper, border: `1px solid ${t.palette.divider}`, borderRadius: 8,
        color: t.palette.text.primary, fontSize: 12,
      },
      labelStyle: { color: t.palette.text.primary, fontWeight: 600 },
      itemStyle: { padding: 0 },
    },
  };
}
