import { DashboardScopeKey, TrendPoint } from '../core/dashboard-model';
import { VisibleScope } from '../core/group-display-settings.service';
import { ADVANCE_PART_LABEL } from './advance-mark';


export interface DepositAmounts {
  sharedAmount: number;
  personalAmount: number;
  advanceAmount?: number;
}

export interface ScopeSubtotalAmounts {
  sharedTotal: number;
  personalTotal: number;
}

export interface ScopeAmount {
  key: DashboardScopeKey;
  label: string;
  amount: number;
}

export function depositBreakdownParts(
  row: DepositAmounts,
  scopes: readonly VisibleScope[],
  format: (amount: number) => string,
): string[] {
  const parts: string[] = [];
  if (scopes.includes('share') && row.sharedAmount !== 0) {
    parts.push(`共有 ${format(row.sharedAmount)}`);
  }
  if (row.personalAmount !== 0) {
    parts.push(`個人 ${format(row.personalAmount)}`);
  }
  if ((row.advanceAmount ?? 0) !== 0) {
    parts.push(`${ADVANCE_PART_LABEL} ${format(row.advanceAmount ?? 0)}`);
  }
  return parts;
}

export function depositScopeAmounts(
  row: DepositAmounts,
  scopes: readonly VisibleScope[],
): ScopeAmount[] {
  const amounts: ScopeAmount[] = [];
  if (scopes.includes('share') && row.sharedAmount !== 0) {
    amounts.push({ key: 'share', label: '共有', amount: row.sharedAmount });
  }
  if (row.personalAmount !== 0) {
    amounts.push({ key: 'mine', label: '個人', amount: row.personalAmount });
  }
  if ((row.advanceAmount ?? 0) !== 0) {
    amounts.push({ key: 'mine', label: ADVANCE_PART_LABEL, amount: row.advanceAmount ?? 0 });
  }
  return amounts;
}

export function scopeSubtotals(
  totals: ScopeSubtotalAmounts,
  scopes: readonly VisibleScope[],
): ScopeAmount[] {
  const subtotals: ScopeAmount[] = [];
  if (scopes.includes('share')) {
    subtotals.push({ key: 'share', label: '共有小計', amount: totals.sharedTotal });
  }
  subtotals.push({ key: 'mine', label: '個人小計', amount: totals.personalTotal });
  return subtotals;
}

export function trendTotalFor(row: TrendPoint, scope: DashboardScopeKey | 'unsorted'): number {
  if (scope === 'share') {
    return row.shareTotal;
  }
  if (scope === 'mine') {
    return row.mineTotal;
  }
  return row.unsortedTotal ?? 0;
}
