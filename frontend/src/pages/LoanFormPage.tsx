import { Alert, Box, Button, Divider, MenuItem, Paper, TextField, Typography } from '@mui/material';
import { useEffect, useState } from 'react';
import { Controller, RegisterOptions, useForm } from 'react-hook-form';
import { useNavigate, useParams } from 'react-router-dom';
import { api, errorMessage } from '../api/client';
import type { Branch, Loan, Product } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { ErrorAlert, GridBox, PageHeader } from '../components/common';
import { branchLabel, userBranches } from '../utils/branches';
import { inr, placeName, titleCase, toNumber } from '../utils/format';

type F = Record<string, string>;

const OVERDUE = [
  ['overdue_principal', 'Overdue principal', 'OVERDUE_PRINCIPAL'],
  ['overdue_interest', 'Overdue interest', 'OVERDUE_INTEREST'],
  ['penal_interest', 'Penal interest / charges', 'PENAL_INTEREST'],
  ['bounce_charges', 'Bounce charges', 'BOUNCE_CHARGES'],
  ['other_charges', 'Other charges', 'OTHER_CHARGES'],
] as const;

// LMS attributes carried by the bulk upload (optional, informational)
const LMS_TEXT = [
  ['spoke_branch', 'Spoke branch'],
  ['vehicle_condition', 'Old / New'],
  ['manufacturer', 'Manufacturer'],
  ['loan_status', 'Loan status'],
  ['npa_flag', 'NPA flag'],
  ['npa_sub_class', 'NPA sub class'],
  ['nach_flag', 'NACH'],
] as const;
const optInt = { pattern: { value: /^\d+$/, message: 'Whole number' } };
// EMI counts reported by the LMS can be partial, e.g. 11.65
const optCount = { pattern: { value: /^\d+(\.\d{1,2})?$/, message: 'Number (max 2 decimals)' } };
const LMS_NUM = [
  ['due_day', 'Due day (1–31)', optInt],
  ['emis_due', 'EMIs due till date', optInt],
  ['emis_balance', 'EMI balance (LMS)', optCount],
] as const;

const req = { required: 'Required' };
const money = { required: 'Required', pattern: { value: /^\d+(\.\d{1,2})?$/, message: 'Enter an amount (max 2 decimals)' } };
const int = { required: 'Required', pattern: { value: /^\d+$/, message: 'Whole number' } };
const count = { required: 'Required', ...optCount };

export default function LoanFormPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const { user } = useAuth();
  const [branches, setBranches] = useState<Branch[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, control, reset, watch, formState: { errors, isSubmitting } } = useForm<F>({
    defaultValues: {
      interest_rate_type: 'FIXED', emi_frequency: 'MONTHLY', current_dpd: '0',
      overdue_principal: '0', overdue_interest: '0', penal_interest: '0', bounce_charges: '0', other_charges: '0',
      branch_code: user?.role.branch_restricted ? user.branch?.code || '' : '',
      data_as_of_date: new Date().toISOString().slice(0, 10),
    },
  });

  useEffect(() => {
    api.get<Branch[]>('/masters/branches').then((r) => setBranches(r.data));
    api.get<Product[]>('/masters/products').then((r) => setProducts(r.data));
    if (id) {
      api.get<Loan>(`/loans/${id}`).then(({ data: l }) => {
        const od = Object.fromEntries(l.overdue_components.map((o) => [o.component_code, o.amount]));
        reset({
          customer_id: l.customer_id, customer_name: l.customer_name, mobile_number: l.mobile_number || '',
          loan_account_number: l.loan_account_number, branch_code: l.branch.code, product_code: l.product.code,
          vehicle_registration_number: l.vehicle_registration_number || '', dealer_name: l.dealer_name || '',
          disbursement_date: l.disbursement_date, original_loan_amount: l.original_loan_amount,
          original_tenure: String(l.original_tenure), interest_rate: l.interest_rate, interest_rate_type: l.interest_rate_type,
          emi_amount: l.emi_amount, emi_frequency: l.emi_frequency, first_emi_date: l.first_emi_date,
          last_emi_due_date: l.last_emi_due_date || '', next_due_date: l.next_due_date, maturity_date: l.maturity_date,
          principal_outstanding: l.principal_outstanding, current_dpd: String(l.current_dpd), emis_paid: String(l.emis_paid),
          emis_pending: String(l.emis_pending), last_payment_date: l.last_payment_date || '', data_as_of_date: l.data_as_of_date,
          ...Object.fromEntries(LMS_TEXT.map(([k]) => [k, (l[k] as string | null | undefined) || ''])),
          ...Object.fromEntries(LMS_NUM.map(([k]) => [k, l[k] == null ? '' : String(l[k])])),
          closure_date: l.closure_date || '',
          nach_end_date: l.nach_end_date || '',
          ...Object.fromEntries(OVERDUE.map(([k, , code]) => [k, od[code] || '0'])),
        });
      }).catch((e) => setError(errorMessage(e)));
    }
  }, [id, reset]);

  const onSubmit = async (f: F) => {
    setError(null);
    const opt = (v: string) => (v && v.trim() ? v.trim() : null);
    const body = {
      customer_id: f.customer_id.trim(), customer_name: f.customer_name.trim(), mobile_number: opt(f.mobile_number),
      loan_account_number: f.loan_account_number.trim(), branch_code: f.branch_code, product_code: f.product_code,
      vehicle_registration_number: opt(f.vehicle_registration_number), dealer_name: opt(f.dealer_name),
      disbursement_date: f.disbursement_date, original_loan_amount: f.original_loan_amount,
      original_tenure: Number(f.original_tenure), interest_rate: f.interest_rate, interest_rate_type: f.interest_rate_type,
      emi_amount: f.emi_amount, emi_frequency: f.emi_frequency, first_emi_date: f.first_emi_date,
      last_emi_due_date: opt(f.last_emi_due_date), next_due_date: f.next_due_date, maturity_date: f.maturity_date,
      principal_outstanding: f.principal_outstanding, current_dpd: Number(f.current_dpd), emis_paid: Number(f.emis_paid),
      emis_pending: Number(f.emis_pending), last_payment_date: opt(f.last_payment_date), data_as_of_date: f.data_as_of_date,
      overdue: Object.fromEntries(OVERDUE.map(([k]) => [k, f[k] || '0'])),
      ...Object.fromEntries(LMS_TEXT.map(([k]) => [k, opt(f[k] || '')])),
      ...Object.fromEntries(LMS_NUM.map(([k]) => [k, opt(f[k] || '') === null ? null : Number(f[k])])),
      closure_date: opt(f.closure_date || ''),
      nach_end_date: opt(f.nach_end_date || ''),
    };
    try {
      const { data } = id ? await api.put<Loan>(`/loans/${id}`, body) : await api.post<Loan>('/loans', body);
      nav(`/loans/${data.id}`);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const T = (name: string, label: string, rules: RegisterOptions<F> = {}, type = 'text', extra: object = {}) => (
    <TextField label={label} type={type} {...register(name, rules)} error={!!errors[name]}
      helperText={errors[name]?.message as string | undefined} InputLabelProps={type === 'date' ? { shrink: true } : undefined} {...extra} />
  );
  const S = (name: string, label: string, options: [string, string][], disabled = false) => (
    <Controller name={name} control={control} rules={req} render={({ field }) => (
      <TextField select label={label} {...field} value={field.value || ''} disabled={disabled}
        error={!!errors[name]} helperText={errors[name]?.message as string | undefined}>
        {options.map(([v, l]) => <MenuItem key={v} value={v}>{l}</MenuItem>)}
      </TextField>
    )} />
  );

  const total = OVERDUE.reduce((s, [k]) => s + toNumber(watch(k)), 0);
  const maker = Boolean(user?.role.branch_restricted);
  // Branch users pick among their own branches; with only one, it is fixed.
  const mine = new Set(userBranches(user).map((b) => b.code));
  // inactive branches take no new loans: offered only when the loan is already there
  const current = watch('branch_code');
  const branchOptions = (maker ? branches.filter((b) => mine.has(b.code)) : branches)
    .filter((b) => b.is_active !== false || b.code === current);

  return (
    <Box>
      <PageHeader back={id ? `/loans/${id}` : '/loans'} title={id ?'Edit loan account' : 'New loan account'} subtitle="All fields are validated again on the server." />
      <ErrorAlert error={error} />
      <form onSubmit={handleSubmit(onSubmit)} noValidate>
        <Paper sx={{ p: 2, mb: 2 }}>
          <Typography variant="subtitle1" gutterBottom>Borrower information</Typography>
          <GridBox min={220}>
            {T('customer_id', 'Customer ID', req)}
            {T('customer_name', 'Customer name', req)}
            {T('mobile_number', 'Mobile number', { pattern: { value: /^[6-9]\d{9}$/, message: '10-digit Indian mobile' } })}
            {T('loan_account_number', 'Loan account number', req, 'text', { InputProps: { readOnly: Boolean(id) } })}
            {S('branch_code', 'Branch', branchOptions.map((b) => [b.code, `${branchLabel(b)} · ${placeName(b.state)}`]), maker && mine.size <= 1)}
            {S('product_code', 'Product', products.map((p) => [p.code, titleCase(p.name)]))}
            {T('vehicle_registration_number', 'Vehicle registration no.')}
            {T('dealer_name', 'Dealer / DSA name')}
          </GridBox>
        </Paper>
        <Paper sx={{ p: 2, mb: 2 }}>
          <Typography variant="subtitle1" gutterBottom>Loan information</Typography>
          <GridBox min={200}>
            {T('disbursement_date', 'Disbursement date', req, 'date')}
            {T('original_loan_amount', 'Original loan amount (₹)', money)}
            {T('original_tenure', 'Original tenure (instalments)', int)}
            {T('interest_rate', 'Interest rate (% p.a.)', money)}
            {S('interest_rate_type', 'Interest rate type', [['FIXED', 'Fixed'], ['FLOATING', 'Floating']])}
            {T('emi_amount', 'EMI amount (₹)', money)}
            {S('emi_frequency', 'EMI frequency', [['MONTHLY', 'Monthly'], ['QUARTERLY', 'Quarterly'], ['HALF_YEARLY', 'Half-yearly']])}
            {T('first_emi_date', 'First EMI date', req, 'date')}
            {T('last_emi_due_date', 'Last EMI due date (fell due)', {}, 'date')}
            {T('next_due_date', 'Next EMI due date', req, 'date')}
            {T('maturity_date', 'Loan maturity date', req, 'date')}
            {T('principal_outstanding', 'Principal outstanding (₹)', money)}
            {T('current_dpd', 'Current DPD', int)}
            {T('emis_paid', 'Number of EMIs paid', count)}
            {T('emis_pending', 'Number of EMIs pending', int)}
            {T('last_payment_date', 'Last payment date', {}, 'date')}
            {T('data_as_of_date', 'Data as-of date', req, 'date')}
          </GridBox>
        </Paper>
        <Paper sx={{ p: 2, mb: 2 }}>
          <Typography variant="subtitle1" gutterBottom>LMS details</Typography>
          <GridBox min={200}>
            {LMS_TEXT.map(([k, l]) => (k === 'nach_flag' ? (
              <Controller key={k} name={k} control={control} render={({ field }) => (
                <TextField select label="NACH" {...field} value={field.value || ''}>
                  <MenuItem value=""><em>Not specified</em></MenuItem>
                  <MenuItem value="Y">Yes</MenuItem>
                  <MenuItem value="N">No</MenuItem>
                </TextField>
              )} />
            ) : <Box key={k}>{T(k, l)}</Box>))}
            {T('nach_end_date', 'NACH end date', {}, 'date')}
            {LMS_NUM.map(([k, l, rules]) => <Box key={k}>{T(k, l, rules)}</Box>)}
            {T('closure_date', 'Closure date', {}, 'date')}
          </GridBox>
        </Paper>
        <Paper sx={{ p: 2, mb: 2 }}>
          <Typography variant="subtitle1" gutterBottom>Overdue information</Typography>
          <GridBox min={200}>
            {OVERDUE.map(([k, l]) => <Box key={k}>{T(k, `${l} (₹)`, money)}</Box>)}
            <TextField label="Total overdue (₹)" value={inr(total, 2)} InputProps={{ readOnly: true }} />
          </GridBox>
          <Divider sx={{ my: 2 }} />
          <Alert severity="info">
            Eligibility of each component for capitalisation is decided by the scheme configuration, not on this screen.
          </Alert>
        </Paper>
        <Button type="submit" variant="contained" disabled={isSubmitting}>{id ? 'Save changes' : 'Create loan'}</Button>
        <Button sx={{ ml: 1 }} onClick={() => nav(-1)}>Cancel</Button>
      </form>
    </Box>
  );
}
