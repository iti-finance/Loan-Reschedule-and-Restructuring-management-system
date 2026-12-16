import type { Branch, User } from '../api/types';
import { placeName } from './format';

/** The user's branches: home branch first, then the additional ones. Empty for head office users. */
export function userBranches(user?: User | null): Branch[] {
  if (!user?.branch) return [];
  return [user.branch, ...(user.additional_branches ?? []).filter((b) => b.id !== user.branch!.id)];
}

/** Head office user = no home branch. */
export const isHeadOffice = (user?: User | null) => Boolean(user) && !user!.branch;

/** Download permission is set by the administrator on the user's role. */
export const canDownloadProposal = (user: User | null | undefined, can: (p: string) => boolean) =>
  Boolean(user) && can('proposal:generate');

/** A branch in a list: "Ahmednagar", or "Kharadi (PUNE-KH)" when its code is not just its name. */
export function branchLabel(b: { name: string; code?: string | null }): string {
  const name = placeName(b.name);
  return b.code && b.code.toUpperCase() !== b.name.toUpperCase() ? `${name} (${b.code})` : name;
}

/** "Pune", "Pune, Nashik" or "Pune +3"; `fallback` when the user has no branch. */
export function branchesLabel(user?: User | null, fallback = 'own branch', max = 2): string {
  const list = userBranches(user);
  if (!list.length) return fallback;
  if (list.length <= max) return list.map((b) => placeName(b.name)).join(', ');
  return `${placeName(list[0].name)} +${list.length - 1}`;
}
