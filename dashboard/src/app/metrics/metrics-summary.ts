import { ChangeDetectionStrategy, Component, computed, effect, inject } from '@angular/core';
import { CommonModule, CurrencyPipe } from '@angular/common';
import { Router, RouterLink } from '@angular/router';

import { DashboardService } from '../core/dashboard.service';
import { ledgerScopeOf, GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { UserProfileService } from '../core/user-profile.service';
import { UI_COPY } from '../shared/ui-copy';
import {
  CategoryMonthlyTotal,
  UNCATEGORIZED_KEY,
  buildCategoryBreakdown,
  monthTotals,
  observedMonths,
  scopeMatches,
} from './metrics-categories';
import { MetricsConditionsService, TREND_WINDOWS, TrendWindow, monthLabel } from './metrics-conditions';
import {
  buildBaseline,
  comparableValue,
  compareToBaseline,
  elapsedDaysInMonth,
  monthStatus,
} from './metrics-forecast';
import { Highlight, buildHighlights } from './metrics-highlights';
import { MetricsTrendChartComponent, TrendChartPoint, TrendChartSeries } from './metrics-trend-chart';
import { TrendBarChartComponent } from './trend-bar-chart';
import { today } from '../shared/calendar';
import { formatYenDifference } from '../shared/yen';

@Component({
  selector: 'app-metrics-summary',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [CommonModule, CurrencyPipe, RouterLink, MetricsTrendChartComponent, TrendBarChartComponent],
  template: `
    <section class="detail-card metrics-panel">
      @if (baseline().confidence === 'insufficient') {
        <h2 class="metrics-verdict">比較に必要な履歴が不足しています</h2>
        <p class="metrics-basis">
          平常月の目安は完了した月が3か月以上必要です（現在{{ baseline().monthsUsed }}か月）。
        </p>
      } @else {
        <h2 class="metrics-verdict" [attr.data-tone]="tone()">{{ verdictText() }}</h2>
        <p class="metrics-basis">
          {{ basisText() }}
          @if (baseline().confidence === 'provisional') {
            <span class="metrics-caution">履歴が少ないため参考値です。</span>
          }
        </p>

        <div class="metrics-kpis">
          <div class="kpi">
            <p class="kpi-label">今月の利用額</p>
            <strong>{{ actual() | currency:'JPY':'symbol':'1.0-0' }}</strong>
            <span class="kpi-note">{{ elapsedText() }}</span>
          </div>
          <div class="kpi">
            <p class="kpi-label">{{ status() === 'pending' ? '月末予測' : '確定利用額' }}</p>
            <strong>{{ comparable() | currency:'JPY':'symbol':'1.0-0' }}</strong>
            <span class="kpi-note">
              {{ status() === 'pending' ? 'このペースで進んだ場合の月末予測です。' : '確定した利用額です。' }}
            </span>
          </div>
          <div class="kpi">
            <p class="kpi-label">平常月の目安</p>
            <strong>{{ baseline().centre | currency:'JPY':'symbol':'1.0-0' }}</strong>
            <span class="kpi-note">直近{{ baseline().monthsUsed }}か月の中央値（{{ periodText() }}）</span>
          </div>
          <div class="kpi kpi--delta" [attr.data-tone]="tone()">
            <p class="kpi-label">平常月との差</p>
            <strong>{{ signedAmount() }}</strong>
            <span class="kpi-note">{{ deltaNote() }}</span>
          </div>
        </div>

        }

        <!-- The chart is drawn whether or not there is enough history to judge
             against: the months that do exist are still worth seeing. -->
        <div class="metrics-chart-head">
          <h2>{{ copy.trend.title }}</h2>
          <div class="metrics-window" role="group" aria-label="表示期間">
          @for (size of windows; track size) {
            <button
              type="button"
              class="window-option"
              [class.active]="conditions.trendWindow() === size"
              [attr.aria-pressed]="conditions.trendWindow() === size"
              (click)="conditions.patch({ window: size })"
            >{{ size }}か月</button>
          }
          </div>
        </div>

        <!-- Wide screens get the line and the normal band; narrow ones keep the
             bar chart built for phones in #97, where a shaded band across a
             thumb-width plot is noise. Both read the same months. -->
        <div class="chart-wide">
          <app-metrics-trend-chart
            [series]="chartSeries()"
            (seriesToggle)="toggleSeries($event)"
            [median]="baseline().centre"
            [band]="baseline().band"
          />
        </div>
        <div class="chart-narrow">
          <app-trend-bar-chart
            [rows]="barRows()"
            [selectedKey]="conditions.month()"
            [selectedScope]="barScope()"
            [windowSize]="barWindow()"
            (selectionChange)="conditions.patch({ month: $event.key, scope: $event.scope })"
          />
        </div>

        @if (highlights().length > 0) {
          <h3 class="metrics-highlights-title">注目のポイント</h3>
          <ul class="metrics-highlights">
            @for (highlight of highlights(); track highlight.id) {
              <li class="highlight" [attr.data-tone]="highlight.tone">
                <p class="highlight-reason">{{ highlight.reason }}</p>
                <p class="highlight-title">
                  <span class="highlight-sign" aria-hidden="true">{{ sign(highlight) }}</span>
                  {{ highlight.title }}
                </p>
                <p class="highlight-detail">{{ highlight.detail }}</p>
                <a
                  class="highlight-link"
                  [routerLink]="['/metrics', highlight.target.tab]"
                  [queryParams]="conditions.linkParams({ category: highlight.target.category ?? null })"
                >{{ highlight.target.tab === 'factors' ? '増減要因を見る' : '日別・明細を見る' }} →</a>
              </li>
            }
          </ul>
        }
    </section>
  `,
  styles: [`
    :host { display: block; }
    .metrics-panel { padding: 24px; }
    .metrics-verdict { margin: 0; font-size: clamp(1.5rem, 3.4vw, 2.4rem); }
    .metrics-verdict[data-tone='up'] { color: var(--delta-up-text); }
    .metrics-verdict[data-tone='down'] { color: var(--delta-down-text); }
    .metrics-basis { margin: 8px 0 20px; color: var(--muted); }
    .metrics-caution { color: var(--attention-text); margin-left: 6px; }
    .metrics-empty { margin: 0; color: var(--muted); }
    .metrics-kpis {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 16px;
      margin-bottom: 24px;
    }
    .kpi-label { margin: 0 0 4px; color: var(--muted); font-size: 0.85rem; }
    .kpi strong { display: block; font-size: clamp(1.4rem, 3vw, 2rem); font-variant-numeric: tabular-nums; }
    .kpi-note { display: block; margin-top: 4px; color: var(--muted); font-size: 0.78rem; }
    .kpi--delta[data-tone='up'] strong { color: var(--delta-up-text); }
    .kpi--delta[data-tone='down'] strong { color: var(--delta-down-text); }
    .metrics-chart-head {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 12px;
    }
    .metrics-chart-head h2 { margin: 0; font-size: 1.05rem; }
    .metrics-window { display: inline-flex; gap: 6px; }
    .window-option {
      min-height: 34px;
      padding: 0 14px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      cursor: pointer;
    }
    .window-option:hover { border-color: var(--control-hover-border); background: var(--control-hover-surface); }
    .window-option.active {
      border-color: var(--color-primary);
      border-left: 3px solid var(--color-primary);
      background-color: var(--color-primary-container);
      background-image: none;
      color: var(--color-on-primary-container);
    }

    .window-option:active {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity)),
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity))
      );
    }

    .window-option:disabled {
      cursor: not-allowed;
      opacity: var(--state-disabled-content-opacity);
    }
    .window-option:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
    .chart-narrow { display: none; }
    @media (max-width: 720px) {
      .chart-wide { display: none; }
      .chart-narrow { display: block; }
    }
    .metrics-highlights-title { margin: 28px 0 12px; font-size: 1.1rem; }
    .metrics-highlights {
      list-style: none;
      margin: 0;
      padding: 0;
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
      gap: 16px;
    }
    .highlight {
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px;
      background: var(--surface-2);
    }
    .highlight-reason {
      margin: 0 0 6px;
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      background: var(--surface-3);
      color: var(--muted);
      font-size: 0.7rem;
    }
    .highlight-title { margin: 0 0 6px; font-weight: var(--font-weight-semibold); }
    .highlight-sign { margin-right: 6px; }
    .highlight[data-tone='up'] .highlight-sign { color: var(--delta-up-text); }
    .highlight[data-tone='down'] .highlight-sign { color: var(--delta-down-text); }
    .highlight[data-tone='steady'] .highlight-sign { color: var(--muted); }
    .highlight-detail { margin: 0 0 10px; color: var(--muted); font-size: 0.85rem; }
    .highlight-link {
      color: var(--accent);
      font-size: 0.85rem;
      text-decoration: none;
      text-underline-offset: 3px;
    }
    .highlight-link:hover { text-decoration: underline; text-decoration-thickness: 2px; }
    .highlight-link:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
  `],
})
export class MetricsSummaryComponent {
  protected readonly copy = UI_COPY;
  protected readonly conditions = inject(MetricsConditionsService);
  protected readonly dashboard = inject(DashboardService);
  private readonly router = inject(Router);
  private readonly display = inject(GroupDisplaySettingsService);
  private readonly profile = inject(UserProfileService);

  protected readonly windows = TREND_WINDOWS;
  protected readonly monthText = computed(() => monthLabel(this.conditions.month()));

  private readonly reference = today();

  constructor() {
    this.profile.ensureLoaded();
    effect(() => {
      this.dashboard.ensureCategories();
      this.dashboard.ensureCategoryMonthlyTotals(this.conditions.requiredMonths());
    });
  }

  private readonly rows = computed<CategoryMonthlyTotal[]>(() =>
    this.dashboard
      .getCategoryMonthlyTotals(this.conditions.requiredMonths())
      .map((item) => ({
        month: item.month,
        scope: item.scope,
        category: item.category,
        amount: item.amount,
        transactionCount: item.transaction_count,
      })),
  );

  private readonly totals = computed(() => monthTotals(this.rows(), this.conditions.displayScope()));

  protected readonly status = computed(() => monthStatus(this.conditions.month(), this.reference));

  protected readonly actual = computed(() => this.totals().get(this.conditions.month()) ?? 0);

  protected readonly comparable = computed(() =>
    comparableValue(this.actual(), this.conditions.month(), this.status(), this.reference),
  );

  protected readonly observedBaselineMonths = computed(() =>
    observedMonths(this.rows(), this.conditions.baselineMonths(), this.conditions.displayScope()),
  );

  protected readonly baseline = computed(() =>
    buildBaseline(this.observedBaselineMonths().map((month) => this.totals().get(month) ?? 0)),
  );

  protected readonly comparison = computed(() => compareToBaseline(this.comparable(), this.baseline()));

  protected readonly tone = computed(() => {
    const verdict = this.comparison().verdict;
    if (verdict === 'higher') return 'up';
    if (verdict === 'lower') return 'down';
    return 'steady';
  });

  protected readonly verdictText = computed(() => {
    const prefix = this.status() === 'pending' ? '月末予測は' : '利用額は';
    switch (this.comparison().verdict) {
      case 'higher':
        return `${prefix}平常月より多い${this.status() === 'pending' ? '見込み' : '結果'}`;
      case 'lower':
        return `${prefix}平常月より少ない${this.status() === 'pending' ? '見込み' : '結果'}`;
      default:
        return '平常月と同水準';
    }
  });

  protected readonly periodText = computed(() => {
    const months = this.observedBaselineMonths();
    if (months.length === 0) return '比較できる期間なし';
    return `${monthLabel(months[0])} - ${monthLabel(months[months.length - 1])}`;
  });

  protected readonly basisText = computed(() => {
    const basis = `${this.reference.getMonth() + 1}月${this.reference.getDate()}日`;
    const what = this.status() === 'pending' ? `${basis}時点の利用額をもとにした月末予測` : '確定した利用額';
    return `${what}と、${this.periodText()}の中央値を比べています。`;
  });

  protected readonly elapsedText = computed(() => {
    const month = this.conditions.month();
    const elapsed = elapsedDaysInMonth(month, this.reference);
    const [, monthNumber] = month.split('-');
    return `${Number(monthNumber)}月1日 - ${Number(monthNumber)}月${elapsed}日・${elapsed}日間`;
  });

  protected readonly signedAmount = computed(() => {
    return formatYenDifference(this.comparison().difference);
  });

  protected readonly deltaNote = computed(() => {
    const { differenceRate, robustScore } = this.comparison();
    const parts: string[] = [];
    if (differenceRate !== null) parts.push(`${differenceRate > 0 ? '+' : ''}${differenceRate.toFixed(1)}%`);
    if (robustScore !== null) parts.push(`偏差度 ${robustScore.toFixed(1)}`);
    if (robustScore === null) parts.push('ばらつきが無いため偏差度は算出できません');
    return parts.join(' / ');
  });

  protected readonly barRows = computed(() =>
    this.conditions.trendMonths().map((month) => {
      const rows = this.rows().filter((row) => row.month === month);
      return {
        key: month,
        label: monthLabel(month),
        shareTotal: rows.filter((row) => row.scope === 'shared').reduce((sum, row) => sum + row.amount, 0),
        mineTotal: rows.filter((row) => row.scope === 'personal').reduce((sum, row) => sum + row.amount, 0),
        unsortedTotal:
          this.conditions.displayScope() === 'all'
            ? rows.filter((row) => row.scope === null).reduce((sum, row) => sum + row.amount, 0)
            : 0,
      };
    }),
  );

  protected readonly barScope = computed(() => (this.conditions.displayScope() === 'mine' ? 'mine' : 'share'));

  protected readonly barWindow = computed(() => Math.min(this.conditions.trendWindow(), 6));

  private pointsFor(totals: ReadonlyMap<string, number>): TrendChartPoint[] {
    return this.conditions.visibleTrendMonths().map((month) => {
      const status = monthStatus(month, this.reference);
      return {
        month,
        amount: comparableValue(totals.get(month) ?? 0, month, status, this.reference),
        forecast: status === 'pending',
      };
    });
  }

  protected readonly chartSeries = computed<TrendChartSeries[]>(() => {
    const drawn = this.conditions.series();
    const self = this.display.selfUserId();
    const offered = this.display.ownLedgerDivisions();
    const entries: TrendChartSeries[] = [];

    const divisions: Array<{
      key: string;
      label: string;
      tone: TrendChartSeries['tone'];
      scope: 'share' | 'mine';
      drawn: boolean;
    }> = offered.map((division) => ({
      key: division,
      label: division === 'share' ? '共有' : this.labelForDivision(division),
      tone: (division === 'share' ? 'shared' : 'personal') as TrendChartSeries['tone'],
      scope: ledgerScopeOf(division),
      drawn: drawn.has(division),
    }));
    const drawnCount = divisions.filter((division) => division.drawn).length;

    if (drawnCount > 1) {
      entries.push({
        key: 'all', label: '合計', tone: 'total', primary: true, drawn: true, togglable: false,
        points: this.pointsFor(this.totals()),
      });
    }
    for (const division of divisions) {
      entries.push({
        key: division.key,
        label: division.label,
        tone: division.tone,
        primary: drawnCount <= 1,
        drawn: division.drawn,
        togglable: divisions.length > 1,
        points: this.pointsFor(
          drawnCount <= 1 ? this.totals() : monthTotals(this.rows(), division.scope),
        ),
      });
    }
    return entries;
  });

  private labelForDivision(division: string): string {
    return this.profile.displayName(division);
  }

  protected toggleSeries(key: string): void {
    if (key === 'all') {
      return;
    }
    const drawn = new Set(this.conditions.series());
    if (drawn.has(key)) {
      if (drawn.size === 1) {
        return;
      }
      drawn.delete(key);
    } else {
      drawn.add(key);
    }
    this.conditions.patch({ series: drawn });
  }

  protected readonly highlights = computed<Highlight[]>(() => {
    const baselineMonths = this.observedBaselineMonths();
    const breakdown = buildCategoryBreakdown({
      rows: this.rows(),
      targetMonth: this.conditions.month(),
      targetStatus: this.status(),
      baselineMonths,
      displayScope: this.conditions.displayScope(),
      reference: this.reference,
    });
    const options = this.dashboard.getCategoryOptions();
    const labels = new Map(options.map((option) => [option.key, option.label]));
    const fixedCost = new Set(
      options.filter((option) => option.cashflowGroup === 'fixed_expense').map((option) => option.key),
    );

    const history = new Map<string, number[]>();
    for (const movement of breakdown.movements) {
      history.set(
        movement.category,
        baselineMonths.map((month) =>
          this.rows()
            .filter(
              (row) =>
                row.month === month
                && scopeMatches(row.scope, this.conditions.displayScope())
                && (row.category ?? UNCATEGORIZED_KEY) === movement.category,
            )
            .reduce((sum, row) => sum + row.amount, 0),
        ),
      );
    }

    return buildHighlights({
      movements: breakdown.movements,
      categoryHistory: history,
      overall: this.comparison(),
      comparisonPeriodLabel: this.periodText(),
      fixedCostCategories: fixedCost,
      categoryLabel: (key) => labels.get(key) ?? '未分類',
      sharedRatio: this.sharedRatio(this.conditions.month()),
      baselineSharedRatio: this.averageSharedRatio(baselineMonths),
      displayScope: this.conditions.displayScope(),
      headlineStatesOverall: this.comparison().verdict !== 'unknown',
    });
  });

  protected sign(highlight: Highlight): string {
    if (highlight.tone === 'up') return '↗';
    return highlight.tone === 'down' ? '↘' : '＝';
  }

  private sharedRatio(month: string): number | null {
    const rows = this.rows().filter(
      (row) => row.month === month && (row.scope === 'shared' || row.scope === 'personal'),
    );
    const sorted = rows.reduce((sum, row) => sum + row.amount, 0);
    if (sorted === 0) return null;
    const shared = rows.filter((row) => row.scope === 'shared').reduce((sum, row) => sum + row.amount, 0);
    return shared / sorted;
  }

  private averageSharedRatio(months: readonly string[]): number | null {
    const ratios = months.map((month) => this.sharedRatio(month)).filter((ratio): ratio is number => ratio !== null);
    if (ratios.length === 0) return null;
    return ratios.reduce((sum, ratio) => sum + ratio, 0) / ratios.length;
  }
}
