import { createTheme, PaletteMode, Theme } from '@mui/material/styles';

/**
 * Ivory + Teal with a coral accent.
 *  - Ivory  #F3ECE9  page background (60%)
 *  - Teal   #234E4B  top bar, links, selection, focus (30%)
 *  - Coral  #EC6745  accent (10%): the one main button per screen and a single headline word, nothing else.
 *
 * Coral is kept free of meaning, so the colours that carry meaning move away from orange:
 *  - cost (extra interest, longer tenure) = plum, warning = ochre, error = crimson.
 *  Benefit / cost pair checked with the dataviz validator: light ΔE CVD 18.3 / normal 29.1,
 *  dark ΔE CVD 21.1 / normal 31.6, all ≥ 3:1 against their surfaces.
 */
export const TEAL = '#234E4B';
export const CORAL = '#EC6745';
/** Coral deep enough for white button text (≈4.9:1); #EC6745 itself gives only ≈3.2:1. */
export const CORAL_BUTTON = '#C4472A';
export const BENEFIT = '#1B7F3B';
export const COST = '#7B3FA0';
/** Kept for imports that mean "the brand's dark colour". */
export const NAVY = TEAL;

/** Dark mode is its own set of steps (checked against its own surface), not an automatic inversion. */
const MODE = {
  light: {
    primary: TEAL, secondary: '#4F5BD5', success: BENEFIT, warning: '#8F6200', error: '#A8233A', info: '#2F6690',
    cost: COST, accent: CORAL, button: CORAL_BUTTON, buttonHover: '#A83A20',
    background: { default: '#F3ECE9', paper: '#FBF8F6' }, border: '#E3D8D3', tableHead: '#F1E8E4', appBar: TEAL,
    text: { primary: '#1E2423', secondary: '#5C6461' },
  },
  dark: {
    primary: '#7FC4BC', secondary: '#7F86F2', success: '#45B04F', warning: '#E0B04A', error: '#F08A99', info: '#7FB0D9',
    cost: '#A878DE', accent: '#F08A6E', button: '#F08A6E', buttonHover: '#F4A189',
    background: { default: '#121817', paper: '#1A2220' }, border: '#2C3634', tableHead: '#222B29', appBar: '#173230',
    text: { primary: '#ECE6E3', secondary: '#A9B2AF' },
  },
} as const;

/** Cost colour for a mode (charts, schedule differences, comparison tables). */
export const costColor = (mode: PaletteMode) => MODE[mode].cost;
/** The coral accent for a mode (a single headline word, focus glow). */
export const accentColor = (mode: PaletteMode) => MODE[mode].accent;

export function createAppTheme(mode: PaletteMode): Theme {
  const m = MODE[mode];
  return createTheme({
    palette: {
      mode,
      primary: { main: m.primary },
      secondary: { main: m.secondary },
      success: { main: m.success },
      warning: { main: m.warning },
      error: { main: m.error },
      info: { main: m.info },
      background: { ...m.background },
      text: { ...m.text },
      divider: m.border,
    },
    shape: { borderRadius: 8 },
    spacing: 7,
    typography: {
      fontFamily: '"Inter", "Segoe UI", Roboto, Arial, sans-serif',
      fontSize: 12.5,
      h4: { fontSize: '1.6rem', fontWeight: 600 },
      h5: { fontSize: '1.3rem', fontWeight: 600 },
      h6: { fontSize: '1.05rem', fontWeight: 600 },
      subtitle1: { fontSize: '0.9rem' },
      body1: { fontSize: '0.85rem' },
      body2: { fontSize: '0.8rem' },
      caption: { fontSize: '0.72rem' },
      button: { textTransform: 'none', fontWeight: 600, fontSize: '0.8rem' },
    },
    components: {
      MuiPaper: {
        defaultProps: { elevation: 0 },
        styleOverrides: { root: { border: `1px solid ${m.border}`, backgroundImage: 'none' } },
      },
      MuiAppBar: { styleOverrides: { root: { border: 'none', backgroundColor: m.appBar, color: '#fff' } } },
      MuiToolbar: { defaultProps: { variant: 'dense' } },
      MuiTable: { defaultProps: { size: 'small' } },
      MuiTableCell: {
        styleOverrides: {
          root: { fontSize: '0.8rem', padding: '6px 10px' },
          head: { fontWeight: 600, backgroundColor: m.tableHead },
        },
      },
      // The main action of a screen (a contained primary button) is the coral accent; everything else stays teal.
      MuiButton: {
        defaultProps: { size: 'small', disableElevation: true },
        styleOverrides: {
          containedPrimary: {
            backgroundColor: m.button, color: mode === 'dark' ? '#1A1210' : '#FFFFFF',
            '&:hover': { backgroundColor: m.buttonHover },
          },
        },
      },
      MuiIconButton: { defaultProps: { size: 'small' } },
      MuiSvgIcon: { styleOverrides: { root: { fontSize: '1.25rem' } } },
      MuiListItemText: { styleOverrides: { primary: { fontSize: '0.82rem' } } },
      MuiInputBase: { styleOverrides: { root: { fontSize: '0.82rem' } } },
      MuiInputLabel: { styleOverrides: { root: { fontSize: '0.82rem' } } },
      // hints under form boxes: small and tight, so they read as notes rather than content
      MuiFormHelperText: { styleOverrides: { root: { fontSize: '0.68rem', lineHeight: 1.35, marginTop: 3 } } },
      // Every dropdown row looks the same, whether it comes from a select (MenuItem) or a searchable list (Autocomplete)
      MuiMenuItem: { styleOverrides: { root: { fontSize: '0.82rem', minHeight: 34, paddingTop: 6, paddingBottom: 6 } } },
      MuiMenu: { styleOverrides: { paper: { maxHeight: 360 } } },
      MuiAutocomplete: {
        styleOverrides: {
          listbox: { maxHeight: 360, paddingTop: 4, paddingBottom: 4 },
          option: {
            fontSize: '0.82rem', lineHeight: 1.5, minHeight: '34px !important', paddingTop: '6px !important',
            paddingBottom: '6px !important', paddingLeft: '16px !important', paddingRight: '16px !important',
            // tick boxes inside multi-select rows: no taller than the text
            '& .MuiCheckbox-root': { padding: 0, marginRight: 10 },
            '& .MuiCheckbox-root .MuiSvgIcon-root': { fontSize: '1.15rem' },
          },
          noOptions: { fontSize: '0.82rem', padding: '8px 16px' },
          loading: { fontSize: '0.82rem', padding: '8px 16px' },
          groupLabel: { fontSize: '0.72rem', fontWeight: 600, lineHeight: '30px' },
          tag: { maxWidth: 140 },
        },
      },
      MuiChip: { styleOverrides: { root: { fontSize: '0.72rem' } } },
      MuiTablePagination: { styleOverrides: { root: { fontSize: '0.78rem' } } },
      MuiTextField: { defaultProps: { size: 'small', fullWidth: true } },
      MuiSelect: { defaultProps: { size: 'small' } },
    },
  });
}

/** Light theme, for code that needs a theme outside the provider. */
export const theme = createAppTheme('light');
