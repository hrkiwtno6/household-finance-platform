import { CategoryMovement, DisplayScope, UNCATEGORIZED_KEY } from './metrics-categories';
import { BaselineComparison, DIFFERENCE_RATE_THRESHOLD, NORMAL_BAND_SIGMAS } from './metrics-forecast';

export const MAX_HIGHLIGHTS = 3;

const RUN_LENGTH = 3;

const FIXED_COST_STEADY_RATE = 5;

const MIX_SHIFT_POINTS = 10;

export type HighlightTone = 'up' | 'down' | 'steady';
export type HighlightTab = 'factors' | 'daily';

export interface Highlight {
  readonly id: string;
  readonly tone: HighlightTone;
  readonly reason: string;
  readonly title: string;
  readonly detail: string;
  readonly target: { readonly tab: HighlightTab; readonly category?: string };
}

export interface HighlightContext {
  readonly movements: readonly CategoryMovement[];
  readonly categoryHistory: ReadonlyMap<string, readonly number[]>;
  readonly overall: BaselineComparison;
  readonly comparisonPeriodLabel: string;
  readonly fixedCostCategories: ReadonlySet<string>;
  readonly categoryLabel: (key: string) => string;
  readonly sharedRatio: number | null;
  readonly baselineSharedRatio: number | null;
  readonly displayScope: DisplayScope;
  readonly headlineStatesOverall: boolean;
}

export function buildHighlights(context: HighlightContext): Highlight[] {
  const highlights: Highlight[] = [];
  const usedCategories = new Set<string>();

  const take = (highlight: Highlight): void => {
    if (highlights.length >= MAX_HIGHLIGHTS) return;
    const category = highlight.target.category;
    if (category && usedCategories.has(category)) return;
    if (category) usedCategories.add(category);
    highlights.push(highlight);
  };

  for (const movement of context.movements) {
    const history = context.categoryHistory.get(movement.category);
    const run = history ? runDirection(history.slice(-RUN_LENGTH)) : null;
    if (!run) continue;
    const label = context.categoryLabel(movement.category);
    take({
      id: `run:${movement.category}`,
      tone: run === 'up' ? 'up' : 'down',
      reason: `直近${RUN_LENGTH}完了月で連続${run === 'up' ? '増加' : '減少'}`,
      title: `${label}は${RUN_LENGTH}か月連続で${run === 'up' ? '増加' : '減少'}`,
      detail: `${label}の利用額は直近${RUN_LENGTH}完了月で続けて${run === 'up' ? '増えて' : '減って'}います。`,
      target: { tab: 'factors', category: movement.category },
    });
  }

  const { differenceRate, robustScore } = context.overall;
  const farByRate = differenceRate !== null && Math.abs(differenceRate) >= DIFFERENCE_RATE_THRESHOLD;
  const farBySpread = robustScore !== null && Math.abs(robustScore) >= NORMAL_BAND_SIGMAS;
  if ((farByRate || farBySpread) && !context.headlineStatesOverall) {
    const up = (context.overall.difference ?? 0) > 0;
    take({
      id: 'overall',
      tone: up ? 'up' : 'down',
      reason: '月全体の水準',
      title: `月末予測は平常月より${up ? '多い' : '少ない'}見込み`,
      detail: `${context.comparisonPeriodLabel}の中央値と比べています。`,
      target: { tab: 'factors' },
    });
  }

  context.movements.forEach((movement, index) => {
    if (movement.comparison.difference === null || movement.comparison.difference === 0) return;
    const up = movement.comparison.difference > 0;
    const label = context.categoryLabel(movement.category);
    take({
      id: `moved:${movement.category}`,
      tone: up ? 'up' : 'down',
      reason: `差額が大きい順で${index + 1}位`,
      title: `${label}は平常月より${up ? '増加' : '減少'}`,
      detail: `${context.comparisonPeriodLabel}の中央値との差です。`,
      target: { tab: 'factors', category: movement.category },
    });
  });

  const fixedCost = context.movements.filter((movement) => context.fixedCostCategories.has(movement.category));
  const steadyFixedCost = fixedCost.every(
    (movement) =>
      movement.comparison.differenceRate !== null &&
      Math.abs(movement.comparison.differenceRate) <= FIXED_COST_STEADY_RATE,
  );
  if (fixedCost.length > 0 && steadyFixedCost) {
    take({
      id: 'fixed-cost',
      tone: 'steady',
      reason: `固定費が目安の±${FIXED_COST_STEADY_RATE}%以内`,
      title: '固定費は平常月と同水準',
      detail: `家賃・通信費などの固定費は${context.comparisonPeriodLabel}の中央値の±${FIXED_COST_STEADY_RATE}%以内です。`,
      target: { tab: 'factors' },
    });
  }

  if (
    context.displayScope === 'all' &&
    context.sharedRatio !== null &&
    context.baselineSharedRatio !== null
  ) {
    const shift = (context.sharedRatio - context.baselineSharedRatio) * 100;
    if (Math.abs(shift) >= MIX_SHIFT_POINTS) {
      take({
        id: 'mix',
        tone: shift > 0 ? 'up' : 'down',
        reason: `共有／個人の構成比が${MIX_SHIFT_POINTS}ポイント以上変化`,
        title: `共有の割合が平常月より${Math.abs(Math.round(shift))}ポイント${shift > 0 ? '高い' : '低い'}`,
        detail: `${context.comparisonPeriodLabel}の共有／個人の構成比と比べています。`,
        target: { tab: 'daily' },
      });
    }
  }

  return highlights.slice(0, MAX_HIGHLIGHTS);
}

function runDirection(values: readonly number[]): 'up' | 'down' | null {
  if (values.length < RUN_LENGTH) return null;
  let rising = true;
  let falling = true;
  for (let index = 1; index < values.length; index += 1) {
    if (values[index] <= values[index - 1]) rising = false;
    if (values[index] >= values[index - 1]) falling = false;
  }
  if (rising) return 'up';
  if (falling) return 'down';
  return null;
}

export function highlightCategoryParam(highlight: Highlight): string | null {
  const category = highlight.target.category;
  if (!category || category === UNCATEGORIZED_KEY) return null;
  return category;
}
