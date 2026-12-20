
import { daysInMonth, monthKey as monthKeyOf } from '../shared/calendar';

export const ROBUST_SCALE = 1.4826;

export const NORMAL_BAND_SIGMAS = 2;

export const DIFFERENCE_RATE_THRESHOLD = 10;

export const MIN_MONTHS_FOR_BASELINE = 3;

export const PREFERRED_MONTHS_FOR_BASELINE = 6;

export const MIN_MONTHS_FOR_CATEGORY_BASELINE = 3;

export type BaselineConfidence = 'full' | 'provisional' | 'insufficient';

export interface NormalBaseline {
  readonly centre: number | null;
  readonly mad: number | null;
  readonly robustSigma: number | null;
  readonly band: { readonly low: number; readonly high: number } | null;
  readonly monthsUsed: number;
  readonly confidence: BaselineConfidence;
  readonly mean: number | null;
}

export type Verdict = 'higher' | 'lower' | 'similar' | 'unknown';

export interface BaselineComparison {
  readonly difference: number | null;
  readonly differenceRate: number | null;
  readonly robustScore: number | null;
  readonly verdict: Verdict;
}

export function median(values: readonly number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 1 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

export function medianAbsoluteDeviation(values: readonly number[]): number | null {
  const centre = median(values);
  if (centre === null) return null;
  return median(values.map((value) => Math.abs(value - centre)));
}

export function buildBaseline(completedMonthTotals: readonly number[]): NormalBaseline {
  const monthsUsed = completedMonthTotals.length;
  if (monthsUsed < MIN_MONTHS_FOR_BASELINE) {
    return {
      centre: null,
      mad: null,
      robustSigma: null,
      band: null,
      monthsUsed,
      confidence: 'insufficient',
      mean: null,
    };
  }
  const centre = median(completedMonthTotals) as number;
  const mad = medianAbsoluteDeviation(completedMonthTotals) as number;
  const robustSigma = ROBUST_SCALE * mad;
  const spread = NORMAL_BAND_SIGMAS * robustSigma;
  return {
    centre,
    mad,
    robustSigma,
    band: robustSigma > 0 ? { low: centre - spread, high: centre + spread } : null,
    monthsUsed,
    confidence: monthsUsed >= PREFERRED_MONTHS_FOR_BASELINE ? 'full' : 'provisional',
    mean: completedMonthTotals.reduce((sum, value) => sum + value, 0) / monthsUsed,
  };
}

export function compareToBaseline(value: number | null, baseline: NormalBaseline): BaselineComparison {
  if (value === null || baseline.centre === null) {
    return { difference: null, differenceRate: null, robustScore: null, verdict: 'unknown' };
  }
  const difference = value - baseline.centre;
  const differenceRate = baseline.centre === 0 ? null : (difference / baseline.centre) * 100;
  const robustScore =
    baseline.robustSigma !== null && baseline.robustSigma > 0 ? difference / baseline.robustSigma : null;
  return { difference, differenceRate, robustScore, verdict: verdictFor(difference, differenceRate, robustScore) };
}

function verdictFor(difference: number, differenceRate: number | null, robustScore: number | null): Verdict {
  if (robustScore !== null) {
    if (robustScore >= NORMAL_BAND_SIGMAS) return 'higher';
    if (robustScore <= -NORMAL_BAND_SIGMAS) return 'lower';
    return 'similar';
  }
  if (differenceRate !== null) {
    if (differenceRate >= DIFFERENCE_RATE_THRESHOLD) return 'higher';
    if (differenceRate <= -DIFFERENCE_RATE_THRESHOLD) return 'lower';
    return 'similar';
  }
  if (difference > 0) return 'higher';
  if (difference < 0) return 'lower';
  return 'similar';
}

export { daysInMonth };

export function elapsedDaysInMonth(monthKey: string, reference: Date): number {
  const total = daysInMonth(monthKey);
  const referenceKey = monthKeyOf(reference);
  if (referenceKey > monthKey) return total;
  if (referenceKey < monthKey) return 0;
  return Math.min(reference.getDate(), total);
}

export function forecastMonthEnd(actual: number, monthKey: string, reference: Date): number | null {
  const elapsed = elapsedDaysInMonth(monthKey, reference);
  if (elapsed <= 0) return null;
  return (actual / elapsed) * daysInMonth(monthKey);
}

export type MonthStatus = 'confirmed' | 'pending' | 'future';

export function monthStatus(monthKey: string, reference: Date): MonthStatus {
  const referenceKey = monthKeyOf(reference);
  if (monthKey < referenceKey) return 'confirmed';
  if (monthKey > referenceKey) return 'future';
  return 'pending';
}

export function comparableValue(
  actual: number,
  monthKey: string,
  status: MonthStatus,
  reference: Date,
): number | null {
  if (status === 'future') return null;
  if (status === 'confirmed') return actual;
  return forecastMonthEnd(actual, monthKey, reference);
}
