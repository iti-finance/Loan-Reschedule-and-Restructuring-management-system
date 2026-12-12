import { Box, Button, Step, StepButton, Stepper, Typography, useMediaQuery, useTheme } from '@mui/material';
import HistoryIcon from '@mui/icons-material/History';
import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api, errorMessage } from '../api/client';
import type { ActiveVersion, Batch, Branch, LoanCriteria, MatchSummary, Product, SchemeMode } from '../api/types';
import LoanCriteriaPanel, { DEFAULT_CRITERIA, cleanCriteria, criteriaChips } from '../components/bulk/LoanCriteriaPanel';
import ProcessGuide, { collapseGuideAfterFirstRun } from '../components/bulk/ProcessGuide';
import ReviewStep from '../components/bulk/ReviewStep';
import SchemeStep, { SCHEME_MODES, schemeLabel } from '../components/bulk/SchemeStep';
import SummaryPanel, { Nav, SummaryBar } from '../components/bulk/SummaryPanel';
import TermsStep, { EMPTY_TERMS, TermsForm, termsShort, toParams } from '../components/bulk/TermsStep';
import { ErrorAlert, PageHeader } from '../components/common';
import { inrCompact } from '../utils/format';

const STEPS = ['Choose loans', 'Pick scheme', 'Set terms', 'Review & run'];

/** Words for the criteria "Match loans" changed. */
const PATCH_LABEL: Record<string, string> = {
  dpd_min: 'DPD', dpd_max: 'DPD', product_ids: 'products', states: 'states', branch_ids: 'hub branches',
  pos_min: 'minimum POS', emis_pending_min: 'minimum EMIs pending',
};

/** Criteria a link can start with, e.g. from Loan Accounts: ?branch_ids=1,2&dpd=31-60&loan_ids=4,5 */
function criteriaFromUrl(sp: URLSearchParams): LoanCriteria {
  const ids = (k: string) => (sp.get(k) ?? '').split(',').map(Number).filter((n) => n > 0);
  const c: LoanCriteria = { ...DEFAULT_CRITERIA };
  if (ids('branch_ids').length) c.branch_ids = ids('branch_ids');
  if (ids('loan_ids').length) c.loan_ids = ids('loan_ids');
  if (ids('product_ids').length) c.product_ids = ids('product_ids');
  const dpd = sp.get('dpd');
  // a DPD bucket from the link becomes the DPD from/to range shown in the criteria
  const range: Record<string, [number, number | undefined]> = {
    '0': [0, 0], '1-30': [1, 30], '31-60': [31, 60], '61-90': [61, 90], '90+': [91, undefined] };
  if (dpd && range[dpd]) [c.dpd_min, c.dpd_max] = range[dpd];
  return c;
}

export default function BulkSimulatorPage() {
  const nav = useNavigate();
  const [sp] = useSearchParams();
  const wide = useMediaQuery(useTheme().breakpoints.up('lg'));
  const [step, setStep] = useState(0);
  const [criteria, setCriteria] = useState<LoanCriteria>(() => criteriaFromUrl(sp));
  const [match, setMatch] = useState<MatchSummary | null>(null);
  const [matching, setMatching] = useState(false);
  const [versions, setVersions] = useState<ActiveVersion[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [branches, setBranches] = useState<Branch[]>([]);
  // One scheme per run; the compare / best-fit modes are no longer offered on this page.
  const schemeMode: SchemeMode = 'SINGLE';
  const [chosen, setChosen] = useState<number[]>([]);
  const [terms, setTerms] = useState<TermsForm>(EMPTY_TERMS);
  const [name, setName] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    api.get<ActiveVersion[]>('/schemes/active-versions').then((r) => setVersions(r.data)).catch((e) => setError(errorMessage(e)));
    api.get<Product[]>('/masters/products').then((r) => setProducts(r.data)).catch(() => undefined);
    api.get<Branch[]>('/masters/branches').then((r) => setBranches(r.data)).catch(() => undefined);
  }, []);

  const sent = useMemo(() => cleanCriteria(criteria), [criteria]);
  const key = JSON.stringify(sent);
  useEffect(() => {   // live count of the matching loans, debounced
    setMatching(true);
    const t = setTimeout(() => {
      api.post<MatchSummary>('/simulation-batches/match', sent)
        .then((r) => { setMatch(r.data); setError(null); })
        .catch((e) => setError(errorMessage(e)))
        .finally(() => setMatching(false));
    }, 400);
    return () => clearTimeout(t);
  }, [key]);

  const params = toParams(terms);
  const chosenVersions = chosen.map((id) => versions.find((v) => v.id === id)).filter(Boolean) as ActiveVersion[];
  const loansOk = Boolean(match && match.count > 0 && !match.exceeds_limit);
  const schemesOk = schemeMode === 'SINGLE' ? chosen.length === 1 : chosen.length >= 2;
  const valid = [loansOk, schemesOk, Boolean(params)];
  const reachable = (i: number) => valid.slice(0, i).every(Boolean);

  // nothing narrows the selection (the "Leave out" switches only remove loans): the run would cover the whole book
  const wholeBook = Object.keys(sent).every((k) => k.startsWith('exclude_'));

  const go = (i: number) => {
    if (!reachable(i)) return;
    if (step === 0 && i > 0 && wholeBook && match && !window.confirm(
      `No filters are set, so all ${match.count.toLocaleString('en-IN')} loans you can access (POS ${inrCompact(match.total_pos)}) are selected.\n\nContinue with the whole loan book?`)) return;
    setStep(i);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const toggle = (id: number) => {
    if (schemeMode === 'SINGLE') setChosen(chosen.includes(id) ? [] : [id]);
    else setChosen(chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id].slice(0, 6));
  };
  const move = (i: number, d: number) => {
    const next = [...chosen];
    [next[i], next[i + d]] = [next[i + d], next[i]];
    setChosen(next);
  };

  /**
   * The step 1 criteria narrowed to what a scheme accepts (DPD, products, states, branches, minimum POS / EMIs pending).
   * Intersects with what the user already set, never widens it. `criteria: null` when nothing can be left.
   */
  const narrowTo = (base: LoanCriteria, v: ActiveVersion): { criteria: LoanCriteria | null; changed: string[] } => {
    const c = v.config;
    const out: LoanCriteria = { ...base };
    const changed = new Set<string>();
    const tighten = <K extends keyof LoanCriteria>(k: K, val: LoanCriteria[K]) => {
      if (base[k] !== val) { out[k] = val; changed.add(PATCH_LABEL[k as string] ?? String(k)); }
    };
    const both = <T,>(mine: T[] | undefined, theirs: T[]) => (mine?.length ? mine.filter((x) => theirs.includes(x)) : theirs);
    if (c.dpd_min != null) tighten('dpd_min', Math.max(base.dpd_min ?? 0, c.dpd_min));
    if (c.dpd_max != null) tighten('dpd_max', base.dpd_max != null ? Math.min(base.dpd_max, c.dpd_max) : c.dpd_max);
    if (out.dpd_min != null && out.dpd_max != null && out.dpd_min > out.dpd_max) return { criteria: null, changed: [] };
    if (c.min_pos != null && Number(base.pos_min ?? 0) < Number(c.min_pos)) tighten('pos_min', String(c.min_pos));
    if (c.min_emis_pending != null && (base.emis_pending_min ?? 0) < c.min_emis_pending) tighten('emis_pending_min', c.min_emis_pending);
    const lists: [keyof LoanCriteria, (string | number)[] | null][] = [
      ['product_ids', c.eligible_products?.length ? products.filter((p) => c.eligible_products.includes(p.code)).map((p) => p.id) : null],
      ['states', c.eligible_states?.length ? c.eligible_states : null],
      ['branch_ids', c.eligible_branches?.length ? branches.filter((b) => c.eligible_branches!.includes(b.code)).map((b) => b.id) : null],
    ];
    for (const [k, theirs] of lists) {
      if (!theirs) continue;
      const mine = base[k] as (string | number)[] | undefined;
      const next = both(mine, theirs);
      if (!next.length) return { criteria: null, changed: [] };   // an empty list would mean "any": nothing matches
      if (next.length !== (mine?.length ?? -1)) tighten(k, next as never);
    }
    return { criteria: out, changed: Array.from(changed) };
  };

  /** "Keep only matching loans": narrow step 1's selection to the scheme's loan rules. */
  const matchScheme = (v: ActiveVersion) => {
    const { criteria: next, changed } = narrowTo(criteria, v);
    if (!next) {
      setNote(`None of the selected loans meet the loan rules of ${schemeLabel(v)}, so the selection was not changed.`);
      return;
    }
    setCriteria(next);
    setNote(changed.length
      ? `Loans narrowed to ${schemeLabel(v)}: ${changed.join(', ')}. Your earlier filters still apply.`
      : `Every selected loan already meets the loan rules of ${schemeLabel(v)}.`);
  };

  // Step 2: how many of the selected loans meet each scheme's loan rules (DPD, state, product, branch, POS, EMIs).
  const [fits, setFits] = useState<Record<number, number | null>>({});
  const fitsKey = `${key}|${versions.map((v) => v.id).join(',')}|${products.length}|${branches.length}`;
  useEffect(() => {
    if (step !== 1 || !versions.length) return;
    let live = true;
    setFits({});
    versions.forEach((v) => {
      const { criteria: c } = narrowTo(criteria, v);
      if (!c) { setFits((f) => ({ ...f, [v.id]: 0 })); return; }
      api.post<MatchSummary>('/simulation-batches/match', cleanCriteria(c))
        .then((r) => { if (live) setFits((f) => ({ ...f, [v.id]: r.data.count })); })
        .catch(() => { if (live) setFits((f) => ({ ...f, [v.id]: null })); });
    });
    return () => { live = false; };
  }, [step, fitsKey]);

  const run = async () => {
    if (!params) return;
    setRunning(true);
    setError(null);
    try {
      const { data } = await api.post<Batch>('/simulation-batches', {
        name: name.trim() || null, criteria: sent, scheme_mode: schemeMode, scheme_version_ids: chosen, params,
      });
      collapseGuideAfterFirstRun();
      nav(`/bulk-simulations/${data.id}`);
    } catch (e) {
      setError(errorMessage(e));
      setRunning(false);
    }
  };

  const modeTitle = SCHEME_MODES.find((m) => m.mode === schemeMode)!.title;
  const schemeLines = chosenVersions.length
    ? [...(schemeMode === 'SINGLE' ? [] : [modeTitle]), ...chosenVersions.map((v, i) => `${schemeMode === 'SINGLE' ? '' : `${i + 1}. `}${schemeLabel(v)}`)] : null;
  const captions = [
    match ? `${match.count.toLocaleString('en-IN')} loans · ${inrCompact(match.total_pos)}` : null,
    chosenVersions.length ? (schemeMode === 'SINGLE' ? schemeLabel(chosenVersions[0]) : `${modeTitle} · ${chosenVersions.length} schemes`) : null,
    termsShort(params),
    null,
  ];

  const navState: Nav = {
    step, last: STEPS.length - 1, canNext: valid[step] ?? true, running, canRun: Boolean(params) && schemesOk && loansOk,
    onBack: () => go(step - 1), onNext: () => go(step + 1), onRun: run, onGo: go,
  };

  return (
    <Box>
      <PageHeader title="Bulk simulation" back="/bulk-simulations"
        subtitle="Simulate a scheme on many loans at once. Nothing is saved as a proposal until you choose to."
        actions={<Button startIcon={<HistoryIcon />} onClick={() => nav('/bulk-simulations')}>Previous runs</Button>} />
      <ErrorAlert error={error} />
      <ProcessGuide current={step} />

      <Stepper nonLinear activeStep={step} sx={{ mb: 2.5 }}>
        {STEPS.map((l, i) => (
          <Step key={l} completed={i < step && valid[i]} disabled={!reachable(i)}>
            <StepButton onClick={() => go(i)} sx={{ textAlign: 'left' }}
              optional={captions[i] ? <Typography variant="caption" color="text.secondary">{captions[i]}</Typography> : undefined}>
              {l}
            </StepButton>
          </Step>
        ))}
      </Stepper>

      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', lg: 'minmax(0, 1fr) 340px' }, alignItems: 'start' }}>
        <Box>
          {step === 0 && <LoanCriteriaPanel value={criteria} onChange={setCriteria} matched={matching ? undefined : match?.count} />}
          {step === 1 && (
            <SchemeStep versions={versions} mode={schemeMode} chosen={chosen} onToggle={toggle}
              onMove={move} onMatch={matchScheme} note={note} onNoteClose={() => setNote(null)}
              fits={fits} selected={match?.count ?? null} />
          )}
          {step === 2 && <TermsStep value={terms} onChange={setTerms} />}
          {step === 3 && (
            <ReviewStep m={match} mode={schemeMode} versions={chosenVersions} params={params}
              chips={criteriaChips(criteria, branches, products).map((c) => c.label)} name={name} onName={setName} onGo={go} />
          )}
        </Box>
        {wide && (
          // sticky near the window's top (there is no top bar); never taller than the window, so the step buttons stay in view
          <Box sx={{ position: 'sticky', top: 24, maxHeight: 'calc(100vh - 48px)', overflowY: 'auto', borderRadius: 1 }}>
            <SummaryPanel m={match} loading={matching} scheme={schemeLines} terms={termsShort(params)} nav={navState} wholeBook={wholeBook} />
          </Box>
        )}
      </Box>
      {!wide && <SummaryBar m={match} loading={matching} nav={navState} wholeBook={wholeBook} />}
    </Box>
  );
}
