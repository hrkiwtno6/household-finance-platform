import type { AdvanceMemberItem } from '../core/api';
import type { ScopeTransactionRow } from '../core/dashboard-model';

export function foldAdvanceRows<T extends ScopeTransactionRow>(rows: readonly T[]): T[] {
  const folded: T[] = [];
  const positionOf = new Map<string, number>();
  for (const row of rows) {
    const bundle = row.advanceGroupId;
    if (!bundle || row.advanceTotal === null || row.advanceMembers === null) {
      folded.push(row);
      continue;
    }
    const position = positionOf.get(bundle);
    if (position === undefined) {
      positionOf.set(bundle, folded.length);
      folded.push(row);
      continue;
    }
    const first = folded[position];
    folded[position] = { ...first, signedAmount: first.signedAmount + row.signedAmount };
  }
  return folded;
}

export function advanceAmountShown(
  amount: number,
  advanceTotal: number | null | undefined,
  advanceMembers: readonly AdvanceMemberItem[] | null | undefined,
): number {
  return advanceTotal != null && advanceMembers != null ? advanceTotal : amount;
}
