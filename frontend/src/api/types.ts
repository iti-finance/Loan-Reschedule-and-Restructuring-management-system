// Monetary values arrive from the API as decimal strings (never floats).
export type Money = string;

export interface Role { id: number; code: string; name: string; description?: string; branch_restricted?: boolean }
export interface RoleDetail extends Role {
  permissions: string[]; user_count: number; is_system: boolean;
  /** Admin, Maker, Checker, Approver: the workflow's own roles, which cannot be deleted. */
  built_in?: boolean;
}
export interface Permission {
  code: string; description: string;
  /** Works for head office users only; a role limited to branches cannot have it. */
  head_office_only?: boolean;
}
export interface Branch {
  id: number; code: string; name: string; state: string;
  /** false = retired: kept on existing loans and users, not offered for new ones. */
  is_active?: boolean;
}
export interface Product { id: number; code: string; name: string; loan_count?: number }
export interface State { id: number; code?: string | null; name: string; branch_count?: number }

export interface User {
  id: number; username: string; full_name: string; email?: string; employee_code?: string; designation?: string;
  is_active: boolean; role: Role; permissions: string[]; last_login_at?: string;
  /** Home branch; null = head office. */
  branch?: Branch | null;
  /** Other branches the user covers (branch-restricted users see the data of all of them). */
  additional_branches?: Branch[];
  /** Invited; has not set a password yet. */
  activation_pending?: boolean;
}

/** A "Request access" submission from the sign-in page. */
export interface AccessRequest {
  id: number; full_name: string; email: string; employee_code?: string | null; designation?: string | null;
  branch_text?: string | null; note?: string | null; status: 'PENDING' | 'APPROVED' | 'REJECTED'; created_at: string;
  decided_at?: string | null; decided_by?: string | null; decision_reason?: string | null; user_id?: number | null;
}

export interface Page<T> { items: T[]; total: number; page: number; page_size: number }

export interface Loan {
  id: number; loan_account_number: string; customer_id: string; customer_name: string; mobile_number?: string;
  branch: Branch; product: Product; vehicle_registration_number?: string; dealer_name?: string;
  disbursement_date: string; original_loan_amount: Money; original_tenure: number; interest_rate: Money;
  interest_rate_type: string; emi_amount: Money; emi_frequency: string; first_emi_date: string;
  last_emi_due_date?: string; next_due_date: string; maturity_date: string; principal_outstanding: Money;
  current_dpd: number; emis_paid: number; emis_pending: number; last_payment_date?: string; data_as_of_date: string;
  spoke_branch?: string | null; vehicle_condition?: string | null; manufacturer?: string | null;
  loan_status?: string | null; closure_date?: string | null; due_day?: number | null; emis_due?: number | null;
  emis_balance?: number | null; npa_flag?: string | null; npa_sub_class?: string | null;
  /** PTC (Pass Through Certificate / securitised pool): Y | N */
  ptc_flag?: string | null;
  source: string; overdue_components: { component_code: string; amount: Money }[]; total_overdue: Money;
  has_actual_schedule: boolean; updated_at: string;
  /** Data issues flagged by the server, e.g. no future EMIs (cannot be rescheduled). */
  flags?: string[];
  /** Derived from the loan's proposals: RESTRUCTURED wins over RESCHEDULED once implemented. */
  restructure_status: 'NORMAL' | 'RESCHEDULED' | 'RESTRUCTURED';
  restructured_on?: string | null; restructure_ref?: string | null;
  /** A proposal now submitted / under review / approved / communicated. */
  in_progress_ref?: string | null;
  /** Loan Accounts list only: active loans of the same Customer_Id. */
  customer_loan_count?: number | null;
}

export interface ScheduleRow {
  instalment_no: number; due_date: string; opening_principal: Money; emi: Money; principal_component: Money;
  interest_component: Money; closing_principal: Money; cumulative_interest: Money;
}

export interface Violation { code: string; message: string; severity: 'ERROR' | 'WARNING' }

export interface ComponentLine {
  component: string; label: string; amount: Money; eligible: boolean; capitalised: Money; payable_separately: Money;
}

export interface Scenario {
  scenario_type: 'EXISTING' | 'RESCHEDULING' | 'RESTRUCTURING';
  principal_outstanding: Money; interest_rate: Money; emi: Money; remaining_tenure: number;
  total_future_interest: Money; total_scheduled_payments: Money; overdue_total: Money; overdue_capitalised: Money;
  overdue_payable_separately: Money; processing_fee: Money; total_future_repayment: Money; maturity_date: string | null;
  component_breakdown: ComponentLine[]; violations: Violation[]; notes: string[]; schedule_basis: string;
  schedule?: ScheduleRow[]; inputs?: Record<string, unknown>;
  /** Reduced EMI period: `emi` applies to the first `reduced_emi_months` instalments, then `emi_after_period`. */
  reduced_emi_months?: number; emi_after_period?: Money | null;
  /** Moratorium: no EMI (`emi` = 0) for `moratorium_months`; the interest accrued then is treated per scheme policy. */
  moratorium_months?: number; moratorium_interest?: MoratoriumInterest | null; moratorium_interest_amount?: Money;
  /** Reduced EMI period with a moratorium first: this many no-EMI instalments come before the reduced period
   * (which is then instalments pre+1 .. pre+reduced_emi_months). moratorium_interest* describe its interest. */
  pre_moratorium_months?: number;
}

export interface MetricDelta {
  metric: string; label: string; existing: string; proposed: string; change: string;
  direction: 'BENEFIT' | 'COST' | 'NEUTRAL';
}

export interface Comparison {
  scenario_type: string; emi_reduction: Money; emi_reduction_pct: string; additional_tenure: number;
  maturity_shift_months: number | null; additional_interest: Money; total_repayment_difference: Money;
  overdue_capitalised: Money; metrics: MetricDelta[]; verdict: string; verdict_code: string;
}

export interface Benefit {
  current_emi: Money; proposed_emi: Money; monthly_saving: Money; emi_reduction_pct: string;
  additional_repayment_period: number; existing_future_interest: Money; proposed_future_interest: Money;
  additional_interest_cost: Money; existing_future_repayment: Money; proposed_future_repayment: Money;
  conclusions: { monthly_affordability: string; total_interest: string; repayment_period: string; overall: string };
  verdict_code: string; reduced_emi_months?: number; emi_after_period?: Money | null; moratorium_months?: number;
  pre_moratorium_months?: number;
  /** Newer proposals only (absent on ones saved earlier). Overdue capitalised + EMI relief over a temporary period. */
  near_term_relief?: Money | null;
  headline?: string;
  takeaways?: { label: string; text: string }[];
}

export interface SchemeResult {
  scheme_version_id: number; scheme_name: string; version_no: number;
  proposed: Scenario; comparison: Comparison; explanation: string; benefit: Benefit;
}

export interface PreviewResponse {
  loan_account_id: number; existing: Scenario; rescheduling: SchemeResult | null; restructuring: SchemeResult | null;
}

export type TenureMode = 'PROPOSED_EMI' | 'ADDITIONAL_TENURE' | 'MATURITY_DATE' | 'KEEP_TENURE' | 'REDUCED_EMI_PERIOD' | 'MORATORIUM';
/** How interest accrued during a moratorium is treated (scheme policy). */
export type MoratoriumInterest = 'CAPITALISE';

export interface ProposalParams {
  tenure_mode: TenureMode; proposed_emi?: string | null; additional_tenure?: number | null;
  proposed_maturity_date?: string | null; next_due_date?: string | null;
  reduced_emi?: string | null; reduced_emi_months?: number | null; moratorium_months?: number | null;
  /** Moratorium: EMI after it. CONTRACTUAL / CUSTOM (proposed_emi) keep the EMI fixed and extend the tenure. */
  moratorium_emi_basis?: MoratoriumEmiBasis | null;
  /** Reduced EMI period: EMI after it. CONTRACTUAL (default) / CUSTOM (proposed_emi) extend the tenure;
   * RECALCULATED repays by the current maturity (+ moratorium months + additional_tenure). */
  emi_after_basis?: MoratoriumEmiBasis | null;
}

export type MoratoriumEmiBasis = 'RECALCULATED' | 'CONTRACTUAL' | 'CUSTOM';

export interface ActiveVersion {
  id: number; scheme_id: number; scheme_code: string; scheme_name: string;
  scheme_type: 'RESCHEDULING' | 'RESTRUCTURING'; version_no: number; config: SchemeConfig; currently_valid: boolean;
}

export interface SchemeConfig {
  min_additional_tenure?: number | null; max_additional_tenure?: number | null; max_total_remaining_tenure?: number | null;
  min_emi?: string | null; max_emi?: string | null; eligible_components: string[];
  interest_rate_mode: 'EXISTING' | 'FIXED' | 'SPREAD'; interest_rate_value?: string | null;
  processing_fee_pct: string; processing_fee_flat: string; processing_fee_min?: string | null;
  processing_fee_max?: string | null; processing_fee_tax_pct: string;
  day_count: 'PERIODIC_30_360' | 'ACTUAL_365' | 'ACTUAL_360';
  rounding: { emi_unit: string; emi_mode: string; component_unit: string };
  dpd_min?: number | null; dpd_max?: number | null; eligible_products: string[]; eligible_states: string[];
  /** Hub branch codes; empty = all branches. */
  eligible_branches?: string[];
  /** Minimum POS incl. overdue principal (₹), and minimum future EMIs; null = no minimum. */
  min_pos?: string | null; min_emis_pending?: number | null;
  valid_from?: string | null; valid_to?: string | null; approval_authority_limit?: string | null;
  /** Target hours from submission to the approve/reject decision; null = no target. */
  review_sla_hours?: number | null;
  allow_reduced_emi?: boolean; max_reduced_emi_months?: number | null; min_reduced_emi?: string | null;
  allow_moratorium?: boolean; max_moratorium_months?: number | null; moratorium_interest?: MoratoriumInterest;
}

export interface SchemeVersion {
  id: number; version_no: number; status: 'DRAFT' | 'ACTIVE' | 'RETIRED'; effective_from?: string; effective_to?: string;
  config: SchemeConfig; change_note?: string; created_at: string; activated_at?: string;
}

export interface Scheme {
  id: number; code: string; name: string; scheme_type: 'RESCHEDULING' | 'RESTRUCTURING'; description?: string;
  is_active: boolean; versions: SchemeVersion[];
}

export interface SimulationSummary {
  id: number; simulation_ref: string; scheme_type: string; status: string; revision_no: number; is_locked: boolean;
  loan_account_id: number; loan_account_number: string; customer_name: string; branch: string; product: string;
  scheme_name: string; scheme_version_no: number; existing_emi: Money; proposed_emi: Money; overdue_capitalised: Money;
  additional_interest: Money; has_blocking_violations: boolean; created_by: string; created_at: string;
  existing_tenure?: number | null; proposed_tenure?: number | null; implementation_reference?: string | null;
  implemented_on?: string | null; signed_copy: boolean;
  /** When set, proposed_emi applies only for these first instalments; emi_after_period applies after. */
  moratorium_months?: number; reduced_emi_months?: number; emi_after_period?: Money | null;
  /** No-EMI months before a reduced EMI period (proposed_emi then applies to the reduced instalments after them). */
  pre_moratorium_months?: number;
  /** Bulk simulation the proposal was saved from, if any. */
  batch_id?: number | null;
  /** Reference of an approved later revision that replaces this proposal (list and detail only). */
  superseded_by?: string | null;
}

export interface WorkflowHistory {
  action: string; from_status: string; to_status: string; remarks?: string; acted_by: string; acted_at: string;
  actor_role?: string | null; actor_code?: string | null;
  /** The action was allowed only through the administrator maker-checker override. */
  segregation_override?: boolean;
}

export interface SimulationDetail extends SimulationSummary {
  engine_version: string; scheme_version_id: number; scheme_config: SchemeConfig;
  loan_snapshot: Record<string, unknown>; params: ProposalParams; comparison: Comparison; benefit: Benefit;
  generated_explanation: string; explanation_text: string; explanation_edited: boolean;
  existing: Scenario; proposed: Scenario; existing_schedule: ScheduleRow[]; proposed_schedule: ScheduleRow[];
  workflow: {
    status: string; maker_id: number; checker_id?: number; checker_verified: boolean; approver_id?: number;
    submitted_at?: string; decided_at?: string; implementation_reference?: string; history: WorkflowHistory[];
  };
  signed_acceptances: SignedAcceptance[];
  allowed_actions: string[];
}

export interface SignedAcceptance {
  id: number; file_name: string; content_type: string; file_size: number; sha256: string;
  signed_on?: string; remarks?: string; uploaded_by: string; uploaded_at?: string;
}

export interface ReportColumn { key: string; label: string; money: boolean }
/** GET /dashboard */
export interface DashboardKpis {
  cases: number; rescheduling: number; restructuring: number; pending: number; approved: number; rejected: number;
  implemented: number; approval_rate: number | null; avg_tat_days: number | null; overdue: Money; emi_relief: Money;
}
export interface DashboardGroup extends DashboardKpis { name: string; id?: number }
export interface ImpactPoint {
  id: number; ref: string; loan_account_number: string; scheme_type: string; status: string;
  emi_reduction_pct: number; additional_interest: Money;
}
export interface DashboardMonth extends Omit<DashboardKpis, 'avg_tat_days'> { month: string }
export interface DashboardAction { key: string; label: string; severity: 'info' | 'warning' | 'error'; count: number }
export interface Dashboard {
  generated_at: string;
  period: { date_from: string | null; date_to: string | null; previous_from: string | null; previous_to: string | null };
  kpis: { current: DashboardKpis; previous: DashboardKpis | null };
  pipeline: { stages: { status: string; count: number }[]; rejected: number };
  actions: DashboardAction[];
  dpd_distribution: DashboardGroup[];
  branches: DashboardGroup[];
  states: DashboardGroup[];
  products: DashboardGroup[];
  impact: { limit: number; points: ImpactPoint[] };
  /** The signed-in user's own queues; ``link`` = Proposals-list query parameters. */
  /** ``overdue``: waiting in the queue over 7 days; null for a queue without such a clock (drafts). */
  my_work: { key: string; label: string; count: number; overdue: number | null; link: Record<string, string> }[];
  monthly_trend: DashboardMonth[];
  sparkline: DashboardMonth[];
}

export interface ReportResult { code: string; title: string; columns: ReportColumn[]; rows: Record<string, unknown>[]; total: number; page: number; page_size: number }

// ------------------------------------------------------------------ bulk (multi-loan) simulation

export type DpdBucket = '0' | '1-30' | '31-60' | '61-90' | '90+';

/** Loan selection for a bulk simulation. Every field is optional; empty = any. */
export interface LoanCriteria {
  loan_ids?: number[]; loan_numbers?: string[];
  pos_min?: string; pos_max?: string; overdue_min?: string; overdue_max?: string; emi_min?: string; emi_max?: string;
  dpd_min?: number; dpd_max?: number; dpd_buckets?: DpdBucket[];
  emis_paid_min?: number; emis_paid_max?: number; emis_pending_min?: number; emis_pending_max?: number;
  vintage_min?: number; vintage_max?: number; rate_min?: string; rate_max?: string;
  states?: string[]; branch_ids?: number[]; product_ids?: number[]; manufacturers?: string[];
  vehicle_conditions?: string[]; npa_flags?: string[]; npa_sub_classes?: string[]; ptc_flags?: string[];
  exclude_in_progress?: boolean; exclude_restructured?: boolean; exclude_flagged?: boolean;
}

export interface LoanBrief {
  id: number; loan_account_number: string; customer_name: string; branch: string; state: string; product: string;
  current_dpd: number; principal_outstanding: Money; emi_amount: Money; emis_pending: number;
}

export interface MatchSummary {
  count: number; total_pos: Money; total_overdue: Money; dpd_mix: Record<DpdBucket, number>;
  limit: number; exceeds_limit: boolean; sample: LoanBrief[];
}

export interface FilterOptions {
  manufacturers: string[]; vehicle_conditions: string[]; npa_flags: string[]; npa_sub_classes: string[]; ptc_flags: string[];
}

export interface CriteriaPreset {
  id: number; name: string; description?: string | null; criteria: LoanCriteria; created_by: string; created_by_id: number;
  created_at: string; updated_at: string; can_edit: boolean;
}

export type SchemeMode = 'SINGLE' | 'COMPARE' | 'AUTO';

export interface BatchParams {
  tenure_mode: TenureMode; additional_tenure?: number | null; proposed_emi_pct?: string | null;
  maturity_extension_months?: number | null; reduced_emi_pct?: string | null; reduced_emi_months?: number | null;
  moratorium_months?: number | null; moratorium_emi_basis?: MoratoriumEmiBasis | null;
  emi_after_basis?: MoratoriumEmiBasis | null;
}

export interface BatchScheme { id: number; scheme_name: string; scheme_type: 'RESCHEDULING' | 'RESTRUCTURING'; version_no: number }

export interface Batch {
  id: number; batch_ref: string; name?: string | null; status: 'QUEUED' | 'RUNNING' | 'COMPLETED' | 'FAILED';
  criteria: LoanCriteria; scheme_mode: SchemeMode; schemes: BatchScheme[]; params: BatchParams;
  total_loans: number; processed_loans: number; eligible_count: number; ineligible_count: number; error_count: number;
  saved_count: number; error_message?: string | null; created_by: string; created_by_id: number; created_at: string;
  started_at?: string | null; finished_at?: string | null;
}

export interface BatchReason { code: string; message: string; scheme?: string | null; severity?: 'ERROR' | 'WARNING' }

export type BatchOutcome = 'ELIGIBLE' | 'INELIGIBLE' | 'ERROR';

export interface BatchItem {
  id: number; loan_account_id: number; loan_account_number: string; customer_name: string; branch: string;
  state?: string | null; product: string; current_dpd: number; dpd_bucket: DpdBucket; principal_outstanding: Money;
  overdue_total: Money; scheme_version_id?: number | null; scheme_name?: string | null; scheme_type?: string | null;
  scheme_version_no?: number | null; outcome: BatchOutcome; reasons: BatchReason[]; params?: ProposalParams | null;
  existing_emi?: Money | null; proposed_emi?: Money | null; emi_after_period?: Money | null;
  existing_tenure?: number | null; proposed_tenure?: number | null; additional_interest?: Money | null;
  overdue_capitalised?: Money | null; processing_fee?: Money | null; proposed_maturity_date?: string | null;
  simulation_id?: number | null; simulation_ref?: string | null; simulation_status?: string | null; promote_note?: string | null;
}

type OutcomeCounts = { ELIGIBLE: number; INELIGIBLE: number; ERROR: number };

export interface BatchSummary {
  loans: number; eligible_loans: number; ineligible_loans: number; error_loans: number; saved: number;
  total_pos: Money; eligible_pos: Money; total_overdue: Money;
  per_scheme: (BatchScheme & { eligible: number; ineligible: number; error: number; existing_emi: Money;
    proposed_emi: Money; additional_interest: Money; overdue_capitalised: Money })[];
  by_dpd: ({ bucket: DpdBucket } & OutcomeCounts)[];
  by_branch: ({ branch: string } & OutcomeCounts)[];
  /** DRAFT proposals saved from this batch (not yet submitted). */
  drafts: number;
  top_reasons: { code: string; outcome: 'INELIGIBLE' | 'ERROR'; count: number; title: string; example: string }[];
}

export interface BatchItemDetail {
  item: BatchItem; scheme_name: string; version_no: number; scheme_type: string; engine_version: string;
  existing: Scenario; proposed: Scenario; comparison: Comparison; explanation: string; benefit: Benefit;
  loan_changed: boolean;
}

export interface BatchActionResult {
  created?: { item_id: number; simulation_id: number; simulation_ref: string; loan_account_number: string }[];
  submitted?: string[];
  skipped: { item_id?: number; loan_account_number?: string; simulation_ref?: string; reason: string }[];
  remaining: number;
}
