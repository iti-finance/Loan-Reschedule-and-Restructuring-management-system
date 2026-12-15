import { api } from '../api/client';
import type { Loan } from '../api/types';

/**
 * Asks for confirmation, then deletes the loan. Resolves to a success message, or null when cancelled.
 * Throws the API error (e.g. LOAN_IN_USE when the loan has proposals in progress).
 */
export async function confirmDeleteLoan(loan: Pick<Loan, 'id' | 'loan_account_number' | 'customer_name'>): Promise<string | null> {
  const ok = window.confirm(
    `Delete loan ${loan.loan_account_number} (${loan.customer_name})?\n\n` +
      'It will be removed from Loan Accounts, together with its draft simulations. ' +
      'Rejected and implemented proposals are kept as history. ' +
      'Uploading or creating the same Loan_No again starts a fresh loan record.',
  );
  if (!ok) return null;
  const { data } = await api.delete<{ message: string; draft_simulations_deleted: string[] }>(`/loans/${loan.id}`);
  const n = data.draft_simulations_deleted.length;
  return n ? `${data.message}, with ${n} draft simulation${n > 1 ? 's' : ''}.` : `${data.message}.`;
}
