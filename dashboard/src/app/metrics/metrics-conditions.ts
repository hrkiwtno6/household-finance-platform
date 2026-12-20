import { Injectable, computed, inject } from '@angular/core';
import { Router } from '@angular/router';
import { toSignal } from '@angular/core/rxjs-interop';
import { map } from 'rxjs';

import { DisplayScope } from './metrics-categories';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { monthKey, monthsBefore, shiftMonth, today } from '../shared/calendar';

export const BASELINE_WINDOW = 6;

export const TREND_WINDOWS = [6, 12] as const;
export type TrendWindow = (typeof TREND_WINDOWS)[number];

export const MAX_TREND_WINDOW = 12;

export const MONTH_OPTION_COUNT = 24;

const MONTH_PATTERN = /^\d{4}-(0[1-9]|1[0-2])$/;
const DAY_PATTERN = /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;

export interface MetricsConditionPatch {
  month?: string | null;
  scope?: DisplayScope | (string & {}) | null;
  series?: ReadonlySet<string> | null;
  category?: string | null;
  day?: string | null;
  window?: TrendWindow | null;
}

@Injectable({ providedIn: 'root' })
export class MetricsConditionsService {
  private readonly router = inject(Router);
  private readonly display = inject(GroupDisplaySettingsService);

  private readonly params = toSignal(
    this.router.routerState.root.queryParamMap.pipe(map((params) => ({
      month: params.get('month'),
      scope: params.get('scope'),
      series: params.get('series'),
      category: params.get('category'),
      day: params.get('day'),
      window: params.get('window'),
    }))),
    { initialValue: { month: null, scope: null, series: null, category: null, day: null, window: null } },
  );

  readonly month = computed(() => {
    const value = this.params().month ?? '';
    const current = currentMonthKey();
    if (!MONTH_PATTERN.test(value)) return current;
    return value > current ? current : value;
  });

  readonly canStepForward = computed(() => this.month() < currentMonthKey());

  readonly monthOptions = computed(() => {
    const current = currentMonthKey();
    const months = [current, ...monthsBefore(current, MONTH_OPTION_COUNT - 1)].sort().reverse();
    return months.includes(this.month()) ? months : [this.month(), ...months];
  });

  readonly displayScope = computed<DisplayScope>(() => {
    if (this.viewedMemberId() !== null) {
      return 'mine';
    }
    if (!this.display.showShared()) {
      return 'mine';
    }
    const self = this.display.selfUserId();
    const drawn = this.series();
    const hasShared = drawn.has('share');
    const hasOwn = drawn.has(self);
    if (hasShared && !hasOwn) {
      return 'share';
    }
    if (hasOwn && !hasShared) {
      return 'mine';
    }
    return 'all';
  });

  readonly viewedMemberId = computed<string | null>(() => {
    const scope = this.params().scope;
    if (!this.scopeMayNameSomeone()) {
      return null;
    }
    return this.display.grantedMemberIds().includes(scope!) ? scope : null;
  });

  private readonly scopeMayNameSomeone = computed(() => {
    const scope = this.params().scope;
    return !!scope && scope !== 'all' && scope !== 'share' && scope !== 'mine';
  });

  readonly ledgerOwnerKnown = computed(() => !this.scopeMayNameSomeone() || this.display.loaded());

  readonly memberSettingsFailed = computed(() => !this.ledgerOwnerKnown() && this.display.error() !== null);

  readonly ledgerOwner = computed<string>(() => this.viewedMemberId() ?? 'me');

  readonly series = computed<ReadonlySet<string>>(() => {
    const offered = this.display.ownLedgerDivisions();
    const asked = this.params().series;
    if (asked) {
      return clampSeries(asked, offered);
    }
    const scope = this.params().scope;
    const self = this.display.selfUserId();
    if (scope === 'share' && offered.includes('share')) {
      return new Set(['share']);
    }
    if (scope === 'mine' && offered.includes(self)) {
      return new Set([self]);
    }
    return new Set(offered);
  });

  readonly category = computed(() => this.params().category || null);

  readonly day = computed(() => {
    const value = this.params().day ?? '';
    if (!DAY_PATTERN.test(value)) return null;
    return value.slice(0, 7) === this.month() ? value : null;
  });

  readonly trendWindow = computed<TrendWindow>(() => (this.params().window === '6' ? 6 : 12));

  readonly baselineMonths = computed(() => monthsBefore(this.month(), BASELINE_WINDOW));

  readonly trendMonths = computed(() => [
    ...monthsBefore(this.month(), MAX_TREND_WINDOW - 1),
    this.month(),
  ]);

  readonly visibleTrendMonths = computed(() => this.trendMonths().slice(-this.trendWindow()));

  readonly requiredMonths = computed(() => [
    ...new Set([...this.baselineMonths(), ...this.trendMonths()]),
  ]);

  patch(patch: MetricsConditionPatch): void {
    const queryParams: Record<string, string | null> = {};
    if ('month' in patch) queryParams['month'] = patch.month ?? null;
    if ('scope' in patch) {
      queryParams['scope'] = patch.scope ?? null;
      if (!('series' in patch)) {
        queryParams['series'] = null;
      }
    }
    if ('series' in patch) {
      const chosen = patch.series ? [...patch.series] : [];
      const offered = this.display.ownLedgerDivisions();
      const isEverything = chosen.length === offered.length
        && offered.every((division) => chosen.includes(division));
      queryParams['series'] = chosen.length === 0 || isEverything ? null : chosen.join(',');
    }
    if ('category' in patch) queryParams['category'] = patch.category ?? null;
    if ('day' in patch) queryParams['day'] = patch.day ?? null;
    if ('window' in patch) queryParams['window'] = patch.window ? String(patch.window) : null;
    void this.router.navigate([], { queryParams, queryParamsHandling: 'merge' });
  }

  stepMonth(offset: number): void {
    const next = shiftMonth(this.month(), offset);
    if (next > currentMonthKey()) return;
    this.patch({ month: next, day: null });
  }

  selectMonth(monthKey: string): void {
    if (!MONTH_PATTERN.test(monthKey) || monthKey > currentMonthKey()) return;
    this.patch({ month: monthKey, day: null });
  }

  linkParams(extra: MetricsConditionPatch = {}): Record<string, string> {
    const merged: Record<string, string> = {
      month: this.month(),
      scope: this.viewedMemberId() ?? this.displayScope(),
      window: String(this.trendWindow()),
    };
    const category = 'category' in extra ? extra.category : this.category();
    const day = 'day' in extra ? extra.day : this.day();
    if (category) merged['category'] = category;
    if (day) merged['day'] = day;
    if (extra.month) merged['month'] = extra.month;
    if (extra.scope) merged['scope'] = extra.scope;
    const drawn = [...this.series()];
    const offered = this.display.ownLedgerDivisions();
    const isEverything = drawn.length === offered.length
      && offered.every((division) => drawn.includes(division));
    if (drawn.length > 0 && !isEverything) {
      merged['series'] = drawn.join(',');
    }
    return merged;
  }
}

export { monthsBefore, shiftMonth };

export function currentMonthKey(reference: Date = today()): string {
  return monthKey(reference);
}

export function clampDisplayScope(requested: string | null | undefined, showShared: boolean): DisplayScope {
  if (!showShared) {
    return 'mine';
  }
  return requested === 'share' || requested === 'mine' ? requested : 'all';
}

export function clampSeries(
  requested: string | null | undefined,
  offered: readonly string[],
): ReadonlySet<string> {
  const asked = (requested ?? '').split(',').map((part) => part.trim()).filter(Boolean);
  const kept = asked.filter((division) => offered.includes(division));
  return new Set(kept.length > 0 ? kept : offered);
}

export function monthLabel(monthKey: string): string {
  const [year, month] = monthKey.split('-');
  return `${year}年${month}月`;
}
