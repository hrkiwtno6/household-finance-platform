import { ChangeDetectionStrategy, Component, computed, effect, inject } from '@angular/core';
import { CommonModule, CurrencyPipe } from '@angular/common';
import { RouterLink } from '@angular/router';

import { DashboardService } from '../core/dashboard.service';
import { TrendTransactionRow } from '../core/dashboard-model';
import {
  CategoryMonthlyTotal,
  CategoryMovement,
  UNCATEGORIZED_KEY,
  buildCategoryBreakdown,
  monthTotals,
  observedMonths,
} from './metrics-categories';
import { MetricsConditionsService, monthLabel } from './metrics-conditions';
import { buildBaseline, comparableValue, compareToBaseline, monthStatus } from './metrics-forecast';
import { advanceAmountShown } from '../shared/advance-fold';
import { AdvanceLinesComponent, AdvanceMarkComponent } from '../shared/advance-mark';
import { today } from '../shared/calendar';
import { formatYenDifference } from '../shared/yen';

@Component({
  selector: 'app-metrics-factors',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [AdvanceLinesComponent, AdvanceMarkComponent, CommonModule, CurrencyPipe, RouterLink],
  template: `
    <section class="detail-card metrics-panel">
      @if (baseline().confidence === 'insufficient') {
        <p class="metrics-empty" role="status">
          比較に必要な履歴が不足しています（完了した月が{{ baseline().monthsUsed }}か月）。
        </p>
      } @else {
        <header class="factors-head">
          <h2>今月の利用状況</h2>
          <p class="metrics-basis">{{ basisText() }}</p>
        </header>

        <div class="metrics-kpis">
          <div class="kpi">
            <p class="kpi-label">{{ status() === 'pending' ? '月末予測' : '確定利用額' }}</p>
            <strong>{{ comparable() | currency:'JPY':'symbol':'1.0-0' }}</strong>
          </div>
          <div class="kpi">
            <p class="kpi-label">平常月の目安</p>
            <strong>{{ baseline().centre | currency:'JPY':'symbol':'1.0-0' }}</strong>
            <span class="kpi-note">{{ periodText() }}の中央値</span>
          </div>
          <div class="kpi kpi--delta">
            <p class="kpi-label">差</p>
            <strong>{{ signedAmount(comparison().difference) }}</strong>
            <span class="kpi-note">{{ deltaNote() }}</span>
          </div>
        </div>

        <h3 class="factors-title">カテゴリ別の増減要因</h3>
        <p class="factors-note">
          カテゴリごとに、その平常月（{{ periodText() }}の中央値）との差を並べています。
          中央値は合算できないため、合計は上の差と一致しません。
        </p>
        <div class="factors-legend">
          <span class="legend-item"><span class="swatch swatch--down"></span>減少（支出が少ない）</span>
          <span class="legend-item"><span class="swatch swatch--up"></span>増加（支出が多い）</span>
        </div>

        @if (movements().length === 0) {
          <p class="metrics-empty">比較できるカテゴリがありません。</p>
        } @else {
          <ul class="factor-bars">
            @for (movement of movements(); track movement.category) {
              <li class="factor-row" [class.selected]="movement.category === selectedCategory()">
                <button
                  type="button"
                  class="factor-button"
                  [attr.aria-pressed]="movement.category === selectedCategory()"
                  (click)="selectCategory(movement.category)"
                >
                  <span class="factor-name">{{ label(movement.category) }}</span>
                  <span class="factor-track" aria-hidden="true">
                    <span class="factor-axis"></span>
                    <span
                      class="factor-fill"
                      [class.factor-fill--up]="(movement.comparison.difference ?? 0) > 0"
                      [style.left.%]="barLeft(movement)"
                      [style.width.%]="barWidth(movement)"
                    ></span>
                  </span>
                  <span
                    class="factor-amount"
                    [class.up]="(movement.comparison.difference ?? 0) > 0"
                    [class.down]="(movement.comparison.difference ?? 0) < 0"
                  >{{ signedAmount(movement.comparison.difference) }}</span>
                </button>
              </li>
            }
          </ul>
        }

        @if (irregular().length > 0) {
          <h3 class="factors-title">新規または不定期の支出</h3>
          <p class="factors-note">
            直近{{ baselineMonthCount() }}完了月のうち利用が2か月以下のカテゴリです。多い少ないの判定は行いません。
          </p>
          <table class="factors-table">
            <thead>
              <tr>
                <th scope="col">カテゴリ</th>
                <th scope="col">過去の利用</th>
                <th scope="col">前回の利用額</th>
                <th scope="col">今回の利用額</th>
              </tr>
            </thead>
            <tbody>
              @for (item of irregular(); track item.category) {
                <tr>
                  <th scope="row">{{ label(item.category) }}</th>
                  <td>{{ item.monthsWithUsage }}か月</td>
                  <td>
                    @if (item.previousAmount === null) { — } @else {
                      {{ item.previousAmount | currency:'JPY':'symbol':'1.0-0' }}（{{ monthLabelOf(item.previousMonth) }}）
                    }
                  </td>
                  <td>{{ item.currentAmount | currency:'JPY':'symbol':'1.0-0' }}</td>
                </tr>
              }
            </tbody>
          </table>
        }

        @if (selectedCategory(); as category) {
          <div class="factors-detail-head">
            <h3 class="factors-title"><span class="factors-detail-name">{{ label(category) }}</span> の利用明細</h3>
            <a
              class="factors-detail-link"
              [routerLink]="['/metrics', 'daily']"
              [queryParams]="conditions.linkParams({ category })"
            >日別・明細で確認 →</a>
          </div>
          @if (selectedRows().length === 0) {
            <p class="metrics-empty">この月の{{ label(category) }}の明細はありません。</p>
          } @else {
            <table class="factors-table">
              <thead>
                <tr>
                  <th scope="col">利用日</th>
                  <th scope="col">利用先</th>
                  <th scope="col">金額</th>
                  <th scope="col">区分</th>
                </tr>
              </thead>
              <tbody>
                @for (row of selectedRows(); track row.transactionId) {
                  <tr>
                    <td>{{ row.dateKey }}</td>
                    <td class="wrap-name">{{ row.merchant }}</td>
                    <td class="numeric"><app-advance-lines #breakdown [payer]="row.advancePayerUserId" [members]="row.advanceMembers" [leading]="1" [nameColumns]="1" [trailing]="1" padding="8px 10px" /> <span class="advance-parent-amount">{{ amountShown(row) | currency:'JPY':'symbol':'1.0-0' }}</span></td>
                    <!-- apiScope, not the display fallback: the ledger shows
                         neither block selected for an unsorted row and this
                         table said 共有 (#183 review, Codex round 4). -->
                    <!-- An advance row is personal by construction; what it is, is an advance (#456). -->
                    <td>
                      @if (row.advanceGroupId) {
                        <app-advance-mark [payer]="row.advancePayerUserId" [registeredBy]="row.advanceRegisteredBy" [members]="row.advanceMembers" />
                      } @else {
                        {{ row.apiScope === null ? '未仕分け' : (row.apiScope === 'shared' ? '共有' : '個人') }}
                      }
                    </td>
                  </tr>
                  <ng-container [ngTemplateOutlet]="breakdown.rows" />
                }
              </tbody>
            </table>
          }
        }
      }
    </section>
  `,
  styles: [`
    :host { display: block; }
    .metrics-panel { padding: 24px; }
    .factors-head h2 { margin: 0; font-size: 1.25rem; }
    .metrics-basis { margin: 6px 0 18px; color: var(--muted); font-size: 0.85rem; }
    .metrics-empty { margin: 12px 0; color: var(--muted); }
    .metrics-kpis {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 16px;
      margin-bottom: 24px;
    }
    .kpi-label { margin: 0 0 4px; color: var(--muted); font-size: 0.85rem; }
    .kpi strong { display: block; font-size: clamp(1.3rem, 2.6vw, 1.8rem); font-variant-numeric: tabular-nums; }
    .kpi-note { display: block; margin-top: 4px; color: var(--muted); font-size: 0.78rem; }
    .factors-title { margin: 24px 0 6px; font-size: 1.05rem; }
    .factors-note { margin: 0 0 10px; color: var(--muted); font-size: 0.8rem; }
    .factors-legend { display: flex; gap: 16px; margin-bottom: 10px; font-size: 0.78rem; color: var(--muted); }
    .legend-item { display: inline-flex; align-items: center; gap: 6px; }
    .swatch { width: 14px; height: 10px; border-radius: 2px; }
    .swatch--up { background: var(--delta-up-text); }
    .swatch--down { background: var(--delta-down-text); }
    .factor-bars { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
    .factor-button {
      display: grid;
      grid-template-columns: minmax(6em, 9em) 1fr minmax(6em, auto);
      align-items: center;
      gap: 12px;
      width: 100%;
      min-height: 40px;
      padding: 4px 8px;
      border: none;
      border-radius: 8px;
      background: none;
      color: var(--text);
      cursor: pointer;
      text-align: left;
    }
    .factor-row.selected .factor-button { background: var(--surface-3); }
    .factor-button:active {
      background: rgba(var(--color-primary-rgb), var(--state-pressed-opacity));
    }

    .factor-button:hover {
      background: var(--control-hover-surface);
      box-shadow: inset 0 0 0 1px var(--control-hover-border);
    }
    .factor-button:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: -2px; }
    .factor-track { position: relative; display: block; height: 18px; }
    .factor-axis { position: absolute; left: 50%; top: 0; bottom: 0; width: 1px; background: var(--border); }
    .factor-fill {
      position: absolute;
      top: 3px;
      bottom: 3px;
      background: var(--delta-down-text);
      border-radius: 2px;
    }
    .factor-fill--up { background: var(--delta-up-text); }
    .factor-amount { font-variant-numeric: tabular-nums; text-align: right; }
    .factor-amount.up { color: var(--delta-up-text); }
    .factor-amount.down { color: var(--delta-down-text); }
    .factors-detail-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 12px; }
    .factors-detail-name { color: var(--accent); }
    .factors-detail-link {
      color: var(--accent);
      font-size: 0.85rem;
      text-decoration: none;
      text-underline-offset: 3px;
    }
    .factors-detail-link:hover { text-decoration: underline; text-decoration-thickness: 2px; }
    .factors-detail-link:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
    .factors-table { width: 100%; border-collapse: collapse; margin-top: 8px; }
    .factors-table th, .factors-table td { padding: 8px 10px; border-bottom: 1px solid var(--border); text-align: left; }
    .factors-table thead th { color: var(--muted); font-weight: var(--font-weight-medium); font-size: 0.8rem; }
    .factors-table .numeric { white-space: nowrap; text-align: right; font-variant-numeric: tabular-nums; }
    @media (max-width: 720px) {
      .factor-button { grid-template-columns: minmax(5em, 7em) 1fr; grid-template-areas: 'name amount' 'track track'; }
      .factor-name { grid-area: name; }
      .factor-amount { grid-area: amount; }
      .factor-track { grid-area: track; }
      .factors-table { display: block; overflow-x: auto; }
    }
  `],
})
export class MetricsFactorsComponent {
  protected amountShown(row: TrendTransactionRow): number {
    return advanceAmountShown(row.signedAmount, row.advanceTotal, row.advanceMembers);
  }

  protected readonly conditions = inject(MetricsConditionsService);
  protected readonly dashboard = inject(DashboardService);

  private readonly reference = today();

  protected readonly monthText = computed(() => monthLabel(this.conditions.month()));
  protected readonly baselineMonthCount = computed(() => this.conditions.baselineMonths().length);

  constructor() {
    effect(() => {
      this.dashboard.ensureCategories();
      if (!this.conditions.ledgerOwnerKnown()) {
        return;
      }
      this.dashboard.ensureCategoryMonthlyTotals(this.conditions.requiredMonths(), this.conditions.ledgerOwner());
      this.dashboard.ensureLedgerTransactions(this.conditions.month(), this.conditions.displayScope(), this.conditions.ledgerOwner());
    });
  }

  private readonly rows = computed<CategoryMonthlyTotal[]>(() =>
    this.dashboard.getCategoryMonthlyTotals(this.conditions.requiredMonths(), this.conditions.ledgerOwner()).map((item) => ({
      month: item.month,
      scope: item.scope,
      category: item.category,
      amount: item.amount,
      transactionCount: item.transaction_count,
    })),
  );

  private readonly totals = computed(() => monthTotals(this.rows(), this.conditions.displayScope()));

  protected readonly status = computed(() => monthStatus(this.conditions.month(), this.reference));

  protected readonly observedBaselineMonths = computed(() =>
    observedMonths(this.rows(), this.conditions.baselineMonths(), this.conditions.displayScope()),
  );

  protected readonly baseline = computed(() =>
    buildBaseline(this.observedBaselineMonths().map((month) => this.totals().get(month) ?? 0)),
  );

  protected readonly comparable = computed(() =>
    comparableValue(this.totals().get(this.conditions.month()) ?? 0, this.conditions.month(), this.status(), this.reference),
  );

  protected readonly comparison = computed(() => compareToBaseline(this.comparable(), this.baseline()));

  private readonly breakdown = computed(() =>
    buildCategoryBreakdown({
      rows: this.rows(),
      targetMonth: this.conditions.month(),
      targetStatus: this.status(),
      baselineMonths: this.observedBaselineMonths(),
      displayScope: this.conditions.displayScope(),
      reference: this.reference,
    }),
  );

  protected readonly movements = computed(() => this.breakdown().movements);
  protected readonly irregular = computed(() => this.breakdown().irregular);
  protected readonly selectedCategory = computed(() => this.conditions.category());

  private readonly widest = computed(() =>
    Math.max(...this.movements().map((movement) => Math.abs(movement.comparison.difference ?? 0)), 1),
  );

  protected readonly selectedRows = computed<TrendTransactionRow[]>(() => {
    const category = this.selectedCategory();
    if (!category) return [];
    const month = this.conditions.month();
    return this.dashboard
      .getLedgerTransactions(month, this.conditions.displayScope(), this.conditions.ledgerOwner())
      .filter((row) => (row.apiCategory ?? UNCATEGORIZED_KEY) === category)
      .sort((a, b) => b.usageDate.localeCompare(a.usageDate));
  });

  protected readonly periodText = computed(() => {
    const months = this.observedBaselineMonths();
    if (months.length === 0) return '比較できる期間なし';
    return `${monthLabel(months[0])} - ${monthLabel(months[months.length - 1])}`;
  });

  protected readonly basisText = computed(() => {
    const basis = `${this.reference.getMonth() + 1}月${this.reference.getDate()}日`;
    return this.status() === 'pending'
      ? `${basis}時点の月末予測と、${this.periodText()}の中央値の比較です。`
      : `確定した利用額と、${this.periodText()}の中央値の比較です。`;
  });

  protected readonly deltaNote = computed(() => {
    const { differenceRate, robustScore } = this.comparison();
    const parts: string[] = [];
    if (differenceRate !== null) parts.push(`${differenceRate > 0 ? '+' : ''}${differenceRate.toFixed(1)}%`);
    if (robustScore !== null) parts.push(`偏差度 ${robustScore.toFixed(1)}`);
    return parts.join(' / ') || '差率は算出できません';
  });

  protected selectCategory(category: string): void {
    this.conditions.patch({ category: this.selectedCategory() === category ? null : category });
  }

  protected label(key: string): string {
    if (key === UNCATEGORIZED_KEY) return '未分類';
    return this.dashboard.getCategoryOptions().find((option) => option.key === key)?.label ?? key;
  }

  protected monthLabelOf(monthKey: string | null): string {
    return monthKey ? monthLabel(monthKey) : '—';
  }

  protected signedAmount(difference: number | null): string {
    return formatYenDifference(difference);
  }

  protected barLeft(movement: CategoryMovement): number {
    const difference = movement.comparison.difference ?? 0;
    return difference >= 0 ? 50 : 50 - this.barWidth(movement);
  }

  protected barWidth(movement: CategoryMovement): number {
    const difference = Math.abs(movement.comparison.difference ?? 0);
    return (difference / this.widest()) * 50;
  }
}
