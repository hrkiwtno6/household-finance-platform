import {
  BaselineComparison,
  MIN_MONTHS_FOR_CATEGORY_BASELINE,
  MonthStatus,
  NormalBaseline,
  buildBaseline,
  comparableValue,
  compareToBaseline,
} from './metrics-forecast';

export const UNCATEGORIZED_KEY = '__uncategorized__';

export type DisplayScope = 'all' | 'share' | 'mine';

export interface CategoryMonthlyTotal {
  readonly month: string;
  readonly scope: 'shared' | 'personal' | null;
  readonly category: string | null;
  readonly amount: number;
  readonly transactionCount: number;
}

export interface CategoryMovement {
  readonly category: string;
  readonly current: number | null;
  readonly baseline: NormalBaseline;
  readonly comparison: BaselineComparison;
  readonly monthsWithUsage: number;
}

export interface IrregularCategory {
  readonly category: string;
  readonly monthsWithUsage: number;
  readonly previousMonth: string | null;
  readonly previousAmount: number | null;
  readonly currentAmount: number;
}

export interface CategoryBreakdown {
  readonly movements: readonly CategoryMovement[];
  readonly irregular: readonly IrregularCategory[];
}

export function scopeMatches(rowScope: 'shared' | 'personal' | null, display: DisplayScope): boolean {
  if (display === 'all') return true;
  return display === 'share' ? rowScope === 'shared' : rowScope === 'personal';
}

export function observedMonths(
  rows: readonly CategoryMonthlyTotal[],
  candidates: readonly string[],
  displayScope: DisplayScope,
): string[] {
  const earliest = rows.reduce<string | null>(
    (found, row) =>
      !scopeMatches(row.scope, displayScope) || (found !== null && row.month >= found)
        ? found
        : row.month,
    null,
  );
  if (earliest === null) return [];
  return candidates.filter((month) => month >= earliest);
}

export function buildCategoryBreakdown(options: {
  readonly rows: readonly CategoryMonthlyTotal[];
  readonly targetMonth: string;
  readonly targetStatus: MonthStatus;
  readonly baselineMonths: readonly string[];
  readonly displayScope: DisplayScope;
  readonly reference: Date;
}): CategoryBreakdown {
  const { rows, targetMonth, targetStatus, baselineMonths, displayScope, reference } = options;

  const byCategory = new Map<string, Map<string, number>>();
  for (const row of rows) {
    if (!scopeMatches(row.scope, displayScope)) continue;
    const key = row.category ?? UNCATEGORIZED_KEY;
    const months = byCategory.get(key) ?? new Map<string, number>();
    months.set(row.month, (months.get(row.month) ?? 0) + row.amount);
    byCategory.set(key, months);
  }

  const movements: CategoryMovement[] = [];
  const irregular: IrregularCategory[] = [];

  for (const [category, months] of byCategory) {
    const baselineTotals = baselineMonths.map((month) => months.get(month) ?? 0);
    const monthsWithUsage = baselineTotals.filter((amount) => amount !== 0).length;
    const currentAmount = months.get(targetMonth) ?? 0;

    if (monthsWithUsage < MIN_MONTHS_FOR_CATEGORY_BASELINE) {
      if (currentAmount === 0 && monthsWithUsage === 0) continue;
      const previousIndex = lastIndexWithUsage(baselineTotals);
      irregular.push({
        category,
        monthsWithUsage,
        previousMonth: previousIndex === -1 ? null : baselineMonths[previousIndex],
        previousAmount: previousIndex === -1 ? null : baselineTotals[previousIndex],
        currentAmount,
      });
      continue;
    }

    const baseline = buildBaseline(baselineTotals);
    const current = comparableValue(currentAmount, targetMonth, targetStatus, reference);
    movements.push({
      category,
      current,
      baseline,
      comparison: compareToBaseline(current, baseline),
      monthsWithUsage,
    });
  }

  movements.sort((a, b) => {
    const byMove = Math.abs(b.comparison.difference ?? 0) - Math.abs(a.comparison.difference ?? 0);
    return byMove !== 0 ? byMove : a.category.localeCompare(b.category);
  });
  irregular.sort((a, b) => b.currentAmount - a.currentAmount || a.category.localeCompare(b.category));

  return { movements, irregular };
}

function lastIndexWithUsage(totals: readonly number[]): number {
  for (let index = totals.length - 1; index >= 0; index -= 1) {
    if (totals[index] !== 0) return index;
  }
  return -1;
}

export function monthTotals(
  rows: readonly CategoryMonthlyTotal[],
  displayScope: DisplayScope,
): Map<string, number> {
  const totals = new Map<string, number>();
  for (const row of rows) {
    if (!scopeMatches(row.scope, displayScope)) continue;
    totals.set(row.month, (totals.get(row.month) ?? 0) + row.amount);
  }
  return totals;
}
