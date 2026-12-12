import { CssBaseline, GlobalStyles, PaletteMode, ThemeProvider, useMediaQuery } from '@mui/material';
import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { createAppTheme } from './theme';

type Choice = PaletteMode | 'system';
const KEY = 'lrrms_color_mode';

interface ColorModeState {
  mode: PaletteMode;
  choice: Choice;
  setChoice: (c: Choice) => void;
  /**
   * Print in light mode whatever is on screen (browsers drop dark backgrounds when printing), with the
   * content narrowed to the printable width first so charts measure themselves for the page.
   */
  printLight: () => void;
  printing: boolean;
}

/** Content width that fits A4 landscape with 10 mm margins at 96 dpi. */
export const PRINT_WIDTH = 1040;

const Ctx = createContext<ColorModeState | undefined>(undefined);

export function ColorModeProvider({ children }: { children: ReactNode }) {
  const prefersDark = useMediaQuery('(prefers-color-scheme: dark)', { noSsr: true });
  const [choice, setChoiceState] = useState<Choice>(() => (localStorage.getItem(KEY) as Choice | null) ?? 'system');
  const [printing, setPrinting] = useState(false);
  const mode: PaletteMode = printing ? 'light' : choice === 'system' ? (prefersDark ? 'dark' : 'light') : choice;
  const theme = useMemo(() => createAppTheme(mode), [mode]);

  const setChoice = useCallback((c: Choice) => {
    localStorage.setItem(KEY, c);
    setChoiceState(c);
  }, []);

  const printLight = useCallback(() => setPrinting(true), []);
  useEffect(() => {
    if (!printing) return undefined;
    const done = () => setPrinting(false);
    window.addEventListener('afterprint', done);
    // let the light theme render (and charts re-measure) before the print dialog opens
    const t = window.setTimeout(() => window.print(), 300);
    return () => {
      window.clearTimeout(t);
      window.removeEventListener('afterprint', done);
    };
  }, [printing]);

  return (
    <Ctx.Provider value={{ mode, choice, setChoice, printLight, printing }}>
      <ThemeProvider theme={theme}>
        <CssBaseline enableColorScheme />
        <GlobalStyles styles={(t) => ({
          ':root': { '--lrrms-text-primary': t.palette.text.primary },
          '.print-only': { display: 'none' },
          '@page': { size: 'A4 landscape', margin: '10mm' },
          '@media print': {
            body: { background: '#fff' },
            '.no-print': { display: 'none !important' },
            '.print-only': { display: 'block !important' },
            '.print-keep': { breakInside: 'avoid' },
          },
        })} />
        {children}
      </ThemeProvider>
    </Ctx.Provider>
  );
}

export function useColorMode(): ColorModeState {
  const c = useContext(Ctx);
  if (!c) throw new Error('useColorMode must be used inside ColorModeProvider');
  return c;
}
