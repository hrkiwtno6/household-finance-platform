import { CommonModule, DatePipe, DecimalPipe } from '@angular/common';
import { Component, computed, effect, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TransactionItem } from '../../core/api';
import { TransactionsStore } from '../../core/transactions.store';
import { CategoryCatalogStore } from '../../core/category-presentation';

interface MerchantReviewGroup {
  merchantKey: string;
  merchantName: string;
  merchantVariants: string[];
  latestUsageDate: string;
  count: number;
  totalAmount: number;
  category: string;
  categorySource?: string | null;
  needsReview: boolean;
  feedbackStatus?: 'success' | 'failure' | null;
  transactions: TransactionItem[];
}

@Component({
  selector: 'app-categorization-review',
  standalone: true,
  imports: [CommonModule, FormsModule, DatePipe, DecimalPipe],
  template: `
    <section class="review-section">
      <div class="section-head">
        <div>
          <p class="eyebrow">Categorization Review</p>
          <h2>明細カテゴライズ</h2>
          <p class="description">店名ごとにまとめて正誤判定し、学習データとして登録します。</p>
        </div>
      </div>

      <div class="controls">
        <input
          type="text"
          placeholder="店名で検索..."
          class="search-input"
          [ngModel]="searchTerm()"
          (ngModelChange)="searchTerm.set($event)"
        />
        <select class="month-selector" [ngModel]="selectedMonth()" (ngModelChange)="selectedMonth.set(toNumber($event))">
          <option [ngValue]="-1">全月</option>
          <option *ngFor="let month of months; let i = index" [ngValue]="i">{{ month }}</option>
        </select>
        <select class="year-selector" [ngModel]="selectedYear()" (ngModelChange)="selectedYear.set(toNumber($event))">
          <option [ngValue]="0">全年</option>
          <option *ngFor="let year of years()" [ngValue]="year">{{ year }}</option>
        </select>
      </div>

      <div class="bulk-actions">
        <button
          type="button"
          class="switch-button switch-true"
          [disabled]="isMutating() || selectedCount() === 0"
          (click)="submitSelection('success')"
        >
          正解として登録
        </button>
        <button
          type="button"
          class="switch-button switch-false"
          [disabled]="isMutating() || selectedCount() === 0"
          (click)="submitSelection('failure')"
        >
          誤りとして登録
        </button>
        <button
          type="button"
          class="clear-button"
          [disabled]="isMutating() || selectedCount() === 0"
          (click)="clearSelection()"
        >
          選択解除
        </button>
        <span class="selection-count">{{ selectedCount() }} 件選択中</span>
      </div>

      @if (loading()) {
        <p class="info-text">Loading transactions...</p>
      } @else if (error()) {
        <p class="error-text">Error loading data: {{ error() }}</p>
      } @else {
        @if (formError()) {
          <p class="error-text">{{ formError() }}</p>
        }
        <div class="table-wrapper">
          <table class="review-table">
            <thead>
              <tr>
                <th class="table-header check-column">
                  <input
                    type="checkbox"
                    [checked]="allVisibleSelected()"
                    [indeterminate]="someVisibleSelected()"
                    (change)="toggleSelectAll($any($event.target).checked)"
                  />
                </th>
                <th class="table-header">店名</th>
                <th class="table-header">カテゴリ</th>
                <th class="table-header">件数</th>
                <th class="table-header">合計金額</th>
                <th class="table-header">最新日付</th>
              </tr>
            </thead>
            <tbody>
              @for (group of filteredGroups(); track group.merchantKey) {
                <tr>
                  <td class="table-cell check-column">
                    <input
                      type="checkbox"
                      [checked]="isSelected(group.merchantKey)"
                      [disabled]="isMutating()"
                      (change)="toggleSelection(group.merchantKey, $any($event.target).checked)"
                    />
                  </td>
                  <td class="table-cell merchant-cell">
                    <div class="merchant-title">{{ group.merchantName }}</div>
                    @if (group.merchantVariants.length > 1) {
                      <div class="merchant-variants">{{ group.merchantVariants.join(' / ') }}</div>
                    }
                  </td>
                  <td class="table-cell category-cell">
                    <span class="category-badge">{{ categoryLabel(group.category) }}</span>
                    @if (group.categorySource) {
                      <span class="category-meta">{{ group.categorySource }}</span>
                    }
                    @if (group.needsReview) {
                      <span class="category-meta review-meta">review</span>
                    }
                    @if (group.feedbackStatus) {
                      <span
                        class="category-meta"
                        [class.feedback-success]="group.feedbackStatus === 'success'"
                        [class.feedback-failure]="group.feedbackStatus === 'failure'"
                      >
                        {{ group.feedbackStatus }}
                      </span>
                    }
                  </td>
                  <td class="table-cell">{{ group.count | number }}</td>
                  <td class="table-cell">¥{{ group.totalAmount | number }}</td>
                  <td class="table-cell">{{ group.latestUsageDate | date:'yyyy/MM/dd' }}</td>
                </tr>
              }
              @if (filteredGroups().length === 0) {
                <tr>
                  <td colspan="6" class="empty-state">対象の店名はありません</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      }
    </section>
  `,
  styles: [`
    .review-section {
      background-color: var(--surface);
      box-shadow: 0 12px 30px rgba(2, 6, 23, 0.45);
      padding: 1rem;
      border-radius: 0.5rem;
      border: 1px solid var(--border);
    }

    .section-head {
      margin-bottom: 1rem;
    }

    .eyebrow {
      margin: 0 0 0.2rem;
      font-size: 0.72rem;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--muted);
    }

    h2 {
      margin: 0;
      color: var(--text);
    }

    .description {
      margin: 0.35rem 0 0;
      color: var(--muted);
      font-size: 0.9rem;
    }

    .controls {
      display: flex;
      gap: 0.5rem;
      margin-bottom: 0.75rem;
      flex-wrap: wrap;
    }

    .search-input,
    .month-selector,
    .year-selector {
      padding: 0.5rem;
      border: 1px solid var(--border);
      border-radius: 0.375rem;
      background: var(--surface-2);
      color: var(--text);
    }

    .search-input {
      flex-grow: 1;
    }

    .month-selector,
    .year-selector {
      width: 110px;
    }

    .bulk-actions {
      display: flex;
      align-items: center;
      gap: 0.5rem;
      margin-bottom: 1rem;
      flex-wrap: wrap;
    }

    .selection-count {
      color: var(--muted);
      font-size: 0.85rem;
      margin-left: auto;
    }

    .clear-button {
      border: 1px solid var(--border);
      border-radius: 999px;
      background: transparent;
      color: var(--muted);
      padding: 0.45rem 0.9rem;
      cursor: pointer;
    }

    .table-wrapper {
      overflow-x: auto;
    }

    .review-table {
      width: 100%;
      border-collapse: collapse;
    }

    .table-header {
      padding: 0.65rem 1rem;
      border-bottom: 1px solid var(--border);
      text-align: left;
      font-size: 0.875rem;
      color: var(--muted);
    }

    .table-cell {
      padding: 0.75rem 1rem;
      border-bottom: 1px solid var(--border);
      font-size: 0.875rem;
      color: var(--text);
      vertical-align: middle;
    }

    .check-column {
      width: 48px;
      text-align: center;
      padding-left: 0.5rem;
      padding-right: 0.5rem;
    }

    .merchant-cell {
      min-width: 260px;
    }

    .merchant-title {
      font-weight: 600;
    }

    .merchant-variants {
      margin-top: 0.2rem;
      color: var(--muted);
      font-size: 0.75rem;
    }

    .category-cell {
      white-space: nowrap;
    }

    .category-badge {
      display: inline-flex;
      align-items: center;
      padding: 0.2rem 0.55rem;
      border-radius: 999px;
      background: rgba(148, 163, 184, 0.16);
      color: var(--text);
      font-size: 0.8rem;
      font-weight: 600;
    }

    .category-meta {
      margin-left: 0.45rem;
      color: var(--muted);
      font-size: 0.75rem;
    }

    .review-meta {
      color: #f59e0b;
      font-weight: 600;
    }

    .feedback-success {
      color: #93c5fd;
      font-weight: 700;
    }

    .feedback-failure {
      color: #fca5a5;
      font-weight: 700;
    }

    .switch-button {
      border: none;
      border-radius: 999px;
      padding: 0.45rem 0.9rem;
      font-size: 0.82rem;
      cursor: pointer;
      color: white;
      transition: transform 120ms ease, opacity 120ms ease;
    }

    .switch-button:disabled,
    .clear-button:disabled {
      opacity: 0.55;
      cursor: default;
    }

    .switch-button:hover:not(:disabled) {
      transform: translateY(-1px);
    }

    .switch-true {
      background: linear-gradient(135deg, #2563eb, #1d4ed8);
    }

    .switch-false {
      background: linear-gradient(135deg, #dc2626, #b91c1c);
    }

    .info-text,
    .empty-state {
      color: var(--muted);
      text-align: center;
      padding: 1rem;
    }

    .error-text {
      color: #fca5a5;
      margin: 0 0 0.75rem;
    }
  `],
})
export class CategorizationReview {
  readonly searchTerm = signal('');
  readonly selectedMonth = signal(-1);
  readonly selectedYear = signal(0);
  readonly isMutating = signal(false);
  readonly formError = signal<string | null>(null);
  readonly selectedMerchantKeys = signal<Set<string>>(new Set());

  readonly months = Array.from({ length: 12 }, (_, index) => `${index + 1}月`);
  readonly years = computed(() => {
    const years = new Set<number>();
    for (const item of this.transactionsStore.items()) {
      const date = item.usage_date ? new Date(item.usage_date) : null;
      if (date && !Number.isNaN(date.getTime())) {
        years.add(date.getFullYear());
      }
    }
    return Array.from(years).sort((a, b) => b - a);
  });

  readonly filteredTransactions = computed(() => {
    const term = this.searchTerm().trim().toLowerCase();
    const selectedMonth = this.selectedMonth();
    const selectedYear = this.selectedYear();

    return this.transactionsStore.items().filter((transaction) => {
      const date = transaction.usage_date ? new Date(transaction.usage_date) : null;
      const monthMatches = selectedMonth === -1 || (date ? date.getMonth() === selectedMonth : false);
      const yearMatches = selectedYear === 0 || (date ? date.getFullYear() === selectedYear : false);
      const merchantKey = (transaction.merchant_normalized || transaction.merchant || '').toLowerCase();
      const merchantMatches =
        term.length === 0 ||
        merchantKey.includes(term) ||
        (transaction.merchant || '').toLowerCase().includes(term);
      return monthMatches && yearMatches && merchantMatches;
    });
  });

  readonly filteredGroups = computed<MerchantReviewGroup[]>(() => {
    const grouped = new Map<string, TransactionItem[]>();
    for (const transaction of this.filteredTransactions()) {
      const merchantKey = transaction.merchant_normalized || transaction.merchant;
      if (!merchantKey) {
        continue;
      }
      const current = grouped.get(merchantKey) ?? [];
      current.push(transaction);
      grouped.set(merchantKey, current);
    }

    return Array.from(grouped.entries())
      .map(([merchantKey, transactions]) => this.buildGroup(merchantKey, transactions))
      .sort((a, b) => {
        if (a.latestUsageDate !== b.latestUsageDate) {
          return a.latestUsageDate < b.latestUsageDate ? 1 : -1;
        }
        return a.merchantName.localeCompare(b.merchantName, 'ja');
      });
  });

  readonly selectedCount = computed(() => this.selectedMerchantKeys().size);
  readonly allVisibleSelected = computed(() => {
    const groups = this.filteredGroups();
    return groups.length > 0 && groups.every((group) => this.selectedMerchantKeys().has(group.merchantKey));
  });
  readonly someVisibleSelected = computed(() => {
    const groups = this.filteredGroups();
    const selected = this.selectedMerchantKeys();
    return groups.some((group) => selected.has(group.merchantKey)) && !this.allVisibleSelected();
  });

  constructor(
    private readonly transactionsStore: TransactionsStore,
    private readonly categoryCatalogStore: CategoryCatalogStore,
  ) {
    this.categoryCatalogStore.loadOnce();
    effect(() => {
      this.transactionsStore.loadOnce();
      const years = this.years();
      if (years.length > 0 && this.selectedYear() === 0) {
        this.selectedYear.set(years[0]);
      }
    });
  }

  items() {
    return this.transactionsStore.items();
  }

  loading() {
    return this.transactionsStore.loading();
  }

  error() {
    return this.transactionsStore.error();
  }

  toggleSelection(merchantKey: string, checked: boolean) {
    this.selectedMerchantKeys.update((current) => {
      const next = new Set(current);
      if (checked) {
        next.add(merchantKey);
      } else {
        next.delete(merchantKey);
      }
      return next;
    });
  }

  toggleSelectAll(checked: boolean) {
    const visibleKeys = this.filteredGroups().map((group) => group.merchantKey);
    this.selectedMerchantKeys.update((current) => {
      const next = new Set(current);
      for (const key of visibleKeys) {
        if (checked) {
          next.add(key);
        } else {
          next.delete(key);
        }
      }
      return next;
    });
  }

  clearSelection() {
    this.selectedMerchantKeys.set(new Set());
  }

  isSelected(merchantKey: string) {
    return this.selectedMerchantKeys().has(merchantKey);
  }

  submitSelection(status: 'success' | 'failure') {
    const selectedKeys = this.selectedMerchantKeys();
    const groups = this.filteredGroups().filter((group) => selectedKeys.has(group.merchantKey));
    if (groups.length === 0 || this.isMutating()) {
      return;
    }

    this.isMutating.set(true);
    this.formError.set(null);
    this.transactionsStore
      .submitMerchantCategoryFeedback({
        items: groups.map((group) => ({
          merchant_name: group.merchantName,
          merchant_normalized: group.merchantKey,
          category: group.category,
          status,
        })),
      })
      .subscribe({
        next: () => {
          this.isMutating.set(false);
          this.clearSelection();
        },
        error: (err) => {
          console.error('Failed to save category feedback', err);
          this.formError.set('カテゴリ評価の保存に失敗しました。');
          this.isMutating.set(false);
        },
      });
  }

  toNumber(value: unknown): number {
    return Number(value);
  }

  categoryLabel(category: string | null | undefined): string {
    return this.categoryCatalogStore.formatCategoryLabel(category);
  }

  private buildGroup(merchantKey: string, transactions: TransactionItem[]): MerchantReviewGroup {
    const sorted = [...transactions].sort((a, b) => {
      const aDate = a.usage_date ?? '';
      const bDate = b.usage_date ?? '';
      return aDate < bDate ? 1 : -1;
    });
    const representative = sorted[0];
    const category = this.pickMostCommon(
      sorted.map((item) => item.category || 'uncategorized'),
      'uncategorized',
    );
    const categorySource = representative.category_source ?? null;
    const feedbackStatus = this.pickMostCommon(
      sorted
        .map((item) => item.category_feedback_status)
        .filter((item): item is 'success' | 'failure' => item === 'success' || item === 'failure'),
      null,
    );

    return {
      merchantKey,
      merchantName: representative.merchant_normalized || representative.merchant,
      merchantVariants: Array.from(new Set(sorted.map((item) => item.merchant))),
      latestUsageDate: representative.usage_date,
      count: sorted.length,
      totalAmount: sorted.reduce((sum, item) => sum + (item.amount || 0), 0),
      category,
      categorySource,
      needsReview: sorted.some((item) => item.needs_review),
      feedbackStatus,
      transactions: sorted,
    };
  }

  private pickMostCommon<T>(values: T[], fallback: T): T {
    if (values.length === 0) {
      return fallback;
    }
    const counts = new Map<T, number>();
    for (const value of values) {
      counts.set(value, (counts.get(value) ?? 0) + 1);
    }
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1])[0][0];
  }
}
