import { Injectable, WritableSignal, computed, effect, inject, signal, untracked } from '@angular/core';
import { finalize, forkJoin } from 'rxjs';
import {
  dateKey as toDateKey,
  isDepositReminderWindow,
  monthKey,
  shiftMonth,
  today,
} from '../shared/calendar';
import {
  ApiService,
  CategoryCatalogItem,
  CategoryMonthlyTotalItem,
  LedgerOwner,
  OWN_LEDGER,
  TransactionItem,
  TransactionSummary,
  RefileItem,
  TransactionOverridePayload,
  isRowMovedRefusal,
  refusalSentence,
  refusedStoredField,
} from './api';
import {
  DashboardScopeKey,
  MonthOption,
  RowDivision,
  ScopeTransactionRow,
  TrendTransactionRow,
  cardTextOf,
  transactionOriginOf,
} from './dashboard-model';
import { GroupDisplaySettingsService } from './group-display-settings.service';
import { PaymentFlowApiService, PaymentScheduleItem, PaymentScheduleResponse, PaymentStatusItem } from './payment-flow-api.service';
import { UserProfileService } from './user-profile.service';
import { foldAdvanceRows } from '../shared/advance-fold';
import { UI_COPY } from '../shared/ui-copy';

export interface CategoryOption {
  key: string;
  label: string;
  emoji: string;
  cashflowGroup: string;
}

type ScopeChangeCandidate = Pick<
  ScopeTransactionRow,
  'id' | 'transactionId' | 'scope' | 'usageDate' | 'signedAmount' | 'merchant' | 'category'
> & { apiScope?: ScopeTransactionRow['apiScope'] };

const LOAD_ERROR_MESSAGE = '画面データの読み込みに失敗しました。';

export type LedgerScope = DashboardScopeKey | 'all';

const FALLBACK_CATEGORY_OPTIONS: CategoryOption[] = [
  { key: 'uncategorized', label: '未分類', emoji: '❓', cashflowGroup: 'variable_expense' },
  { key: 'cafe', label: 'カフェ', emoji: '☕', cashflowGroup: 'variable_expense' },
  { key: 'dining', label: '外食', emoji: '🍽️', cashflowGroup: 'variable_expense' },
  { key: 'groceries', label: '食料品', emoji: '🛒', cashflowGroup: 'variable_expense' },
  { key: 'shopping', label: '買い物', emoji: '🛍️', cashflowGroup: 'variable_expense' },
  { key: 'subscription', label: 'サブスクリプション', emoji: '🔁', cashflowGroup: 'fixed_expense' },
  { key: 'transport', label: '交通', emoji: '🚃', cashflowGroup: 'variable_expense' },
  { key: 'utilities', label: '光熱費', emoji: '💡', cashflowGroup: 'fixed_expense' },
];

const CATEGORY_LABELS_JA: Record<string, string> = {
  beauty: '美容',
  cafe: 'カフェ',
  convenience_store: 'コンビニ',
  dining: '外食',
  entertainment: '娯楽',
  groceries: '食料品',
  healthcare: '医療・健康',
  home: '住まい',
  income_other: 'その他収入',
  mobility: '移動',
  pets: 'ペット',
  salary: '給与',
  shopping: '買い物',
  subscription: 'サブスクリプション',
  telecom: '通信費',
  transport: '交通',
  travel: '旅行',
  uncategorized: '未分類',
  utilities: '光熱費',
};

type ApiScope = 'shared' | 'personal';
const TREND_MONTH_WINDOW = 24;

@Injectable({
  providedIn: 'root',
})
export class DashboardService {
  private readonly display = inject(GroupDisplaySettingsService);

  private settingsScopedResets: Array<() => void> | undefined;

  private settingsGeneration = 0;
  private lastFingerprint: string | null = null;

  private settingsScoped<T>(factory: () => T): WritableSignal<T> {
    const state = signal(factory());
    (this.settingsScopedResets ??= []).push(() => state.set(factory()));
    return state;
  }

  readonly updatedAt = signal<string | null>(null);
  readonly loading = signal(false);
  readonly savingScopeChanges = signal(false);
  private readonly categoryWritesInFlight = signal(0);
  readonly savingCategory = computed(() => this.categoryWritesInFlight() > 0);
  readonly error = signal<string | null>(null);
  readonly notice = signal<string | null>(null);
  readonly noticeTone = signal<'success' | 'error' | null>(null);

  private readonly pendingScopeByTransactionId = signal<Record<string, RowDivision>>({});
  private readonly undoneScopeIds = new Set<string>();
  private scopesInFlight: Readonly<Record<string, { scope: RowDivision; before: RowDivision | null }>> | null = null;
  private cancelledWhileSaving = { carried: 0, later: 0 };
  private readonly stagedRowFacts = new Map<string, { month: string; side: RowDivision | null }>();
  private readonly trendTransactionsCache = this.settingsScoped<Record<string, TrendTransactionRow[]>>(() => ({}));
  private readonly categoryOptionsState = signal<CategoryOption[]>(FALLBACK_CATEGORY_OPTIONS);
  private readonly learnableCategoryKeys = signal<ReadonlySet<string>>(new Set());
  private readonly overviewMonth = signal(this.defaultOverviewMonthKey());
  private readonly paymentStatuses = signal<Record<string, PaymentStatusItem>>({});
  private readonly paymentScheduleState = this.settingsScoped<PaymentScheduleResponse | null>(() => null);
  private readonly paymentHistoryState = this.settingsScoped<PaymentScheduleResponse | null>(() => null);
  private readonly savingPaymentIds = signal<Record<string, true>>({});
  private readonly paymentTransactionCache = new Map<string, ScopeTransactionRow[]>();
  private readonly loadingTransactionKeys = signal<Record<string, true>>({});
  private readonly categoryTotalsCache = this.settingsScoped<Record<string, CategoryMonthlyTotalItem[]>>(() => ({}));
  private readonly inFlightCategoryMonths = new Set<string>();
  private initialized = false;
  private categoriesRequested = false;
  private scheduleLoading = false;
  private readonly monthWriteGeneration = new Map<string, number>();
  private paymentRowsGeneration = 0;
  private scheduleRereadQueued = false;
  private historyRereadQueued = false;
  private scheduleHeldForStatusWrite = false;
  private historyHeldForStatusWrite = false;
  private historyLoading = false;
  private historyLoaded = false;
  private analyticsRequestsInFlight = 0;

  constructor(
    private readonly api: ApiService,
    private readonly paymentFlowApi: PaymentFlowApiService,
    private readonly userProfile: UserProfileService,
  ) {
    effect(() => {
      if (!this.display.loaded()) {
        return;
      }
      const fingerprint = this.display.settingsFingerprint();
      untracked(() => this.settingsChangedTo(fingerprint));
    });
  }

  private settingsChangedTo(fingerprint: string): void {
    const previous = this.lastFingerprint;
    this.lastFingerprint = fingerprint;
    if (previous === null || previous === fingerprint) {
      return;
    }
    this.settingsGeneration += 1;
    for (const reset of this.settingsScopedResets ?? []) {
      reset();
    }
    this.paymentTransactionCache.clear();
    this.discardStagedScopesTheHouseholdCanNoLongerSee();
    if (this.initialized) {
      this.loadPaymentSchedule();
    }
    if (this.historyLoaded) {
      this.loadPaymentHistory({ force: true });
    }
  }

  private discardStagedScopesTheHouseholdCanNoLongerSee(): void {
    const stillThere = (division: RowDivision) => (
      division === 'mine'
      || (division === 'share' ? this.display.showShared() : this.display.grantedMemberIds().includes(division))
    );
    const dropped = Object.entries(this.pendingScopeByTransactionId()).filter(([, division]) => !stillThere(division));
    const droppedIds = dropped.map(([transactionId]) => transactionId);
    if (droppedIds.length === 0) {
      return;
    }
    this.pendingScopeByTransactionId.update((staged) => Object.fromEntries(
      Object.entries(staged).filter(([, division]) => stillThere(division)),
    ));
    if (droppedIds.length === 0) {
      return;
    }
    if (!this.savingScopeChanges()) {
      this.noticeCancelledScopes(droppedIds.length);
      return;
    }
    const later = dropped.filter(([transactionId, division]) => this.scopesInFlight?.[transactionId]?.scope !== division).length;
    this.cancelledWhileSaving = {
      carried: this.cancelledWhileSaving.carried + droppedIds.length - later,
      later: this.cancelledWhileSaving.later + later,
    };
    if (later > 0) {
      this.noticeCancelledScopes(later);
    }
  }

  private noticeCancelledScopes(count: number): void {
    this.notice.set(this.cancelledScopesNotice(count));
    this.noticeTone.set('error');
  }

  private cancelledScopesNotice(count: number): string {
    return `共有を表示しない設定になりました。積んでいた共有への仕分け ${count} 件を取り消しました。`;
  }

  private endScopeSave(): { carried: number; later: number } {
    const cancelled = this.cancelledWhileSaving;
    this.cancelledWhileSaving = { carried: 0, later: 0 };
    this.scopesInFlight = null;
    this.savingScopeChanges.set(false);
    return cancelled;
  }

  private noticeScopeSave(message: string, tone: 'success' | 'error', cancelled: { carried: number; later: number }): void {
    const lost = tone === 'success' ? cancelled.later : cancelled.carried + cancelled.later;
    if (lost === 0) {
      this.notice.set(message);
      this.noticeTone.set(tone);
      return;
    }
    this.notice.set(`${message}${this.cancelledScopesNotice(lost)}`);
    this.noticeTone.set('error');
  }

  private answersAnOlderSetting(generation: number): boolean {
    return generation !== this.settingsGeneration;
  }

  private monthGeneration(monthKey: string): number {
    return this.monthWriteGeneration.get(monthKey) ?? 0;
  }

  private monthsWritten(monthKeys: string[]): void {
    for (const monthKey of monthKeys) {
      this.monthWriteGeneration.set(monthKey, this.monthGeneration(monthKey) + 1);
    }
  }

  private answersBeforeAWrite(monthKeys: string[], asked: number[]): boolean {
    return monthKeys.some((monthKey, index) => this.monthGeneration(monthKey) !== asked[index]);
  }

  initialize(): void {
    if (this.initialized) {
      return;
    }
    this.initialized = true;
    this.loadPaymentSchedule();
  }

  ensureCategories(): void {
    if (this.categoriesRequested) {
      return;
    }
    this.categoriesRequested = true;
    this.beginAnalyticsRequest();
    this.api.getCategories().subscribe({
      next: (items) => {
        this.categoryOptionsState.set(items.map((item) => this.toCategoryOption(item)));
        this.learnableCategoryKeys.set(new Set(
          items.filter((item) => item.active === true && item.key !== 'uncategorized').map((item) => item.key),
        ));
        this.endAnalyticsRequest();
      },
      error: (err) => {
        console.error('Failed to load categories', err);
        this.categoriesRequested = false;
        this.error.set(LOAD_ERROR_MESSAGE);
        this.endAnalyticsRequest();
      },
    });
  }

  ensureCategoryMonthlyTotals(monthKeys: string[], owner: LedgerOwner = 'me'): void {
    const missing = [...new Set(monthKeys)].filter((monthKey) => (
      monthKey
      && !this.categoryTotalsCache()[this.categoryCacheKey(monthKey, owner)]
      && !this.inFlightCategoryMonths.has(this.categoryCacheKey(monthKey, owner))
    ));
    if (missing.length === 0) {
      return;
    }
    for (const monthKey of missing) {
      this.inFlightCategoryMonths.add(this.categoryCacheKey(monthKey, owner));
    }
    this.beginAnalyticsRequest();
    const generation = this.settingsGeneration;
    const asked = missing.map((monthKey) => this.monthGeneration(monthKey));
    this.api.getCategoryMonthlySummaries(missing, owner).subscribe({
      next: (items) => {
        if (this.answersAnOlderSetting(generation) || this.answersBeforeAWrite(missing, asked)) {
          this.finishCategoryMonths(missing, owner);
          this.ensureCategoryMonthlyTotals(missing, owner);
          return;
        }
        this.applyCategoryMonthlyTotals(missing, items, owner);
        this.finishCategoryMonths(missing, owner);
      },
      error: (err) => {
        this.finishCategoryMonths(missing, owner);
        if (this.answersAnOlderSetting(generation) || this.answersBeforeAWrite(missing, asked)) {
          this.ensureCategoryMonthlyTotals(missing, owner);
          return;
        }
        console.error('Failed to load category monthly summaries', err);
        this.error.set(LOAD_ERROR_MESSAGE);
      },
    });
  }

  getCategoryMonthlyTotals(monthKeys: string[], owner: LedgerOwner = 'me'): CategoryMonthlyTotalItem[] {
    const cache = this.categoryTotalsCache();
    return [...new Set(monthKeys)].sort().flatMap((monthKey) => cache[this.categoryCacheKey(monthKey, owner)] ?? []);
  }

  hasCategoryMonthlyTotals(monthKeys: string[], owner: LedgerOwner = 'me'): boolean {
    const cache = this.categoryTotalsCache();
    return monthKeys.every((monthKey) => cache[this.categoryCacheKey(monthKey, owner)] !== undefined);
  }

  private applyCategoryMonthlyTotals(monthKeys: string[], items: CategoryMonthlyTotalItem[], owner: LedgerOwner): void {
    const grouped: Record<string, CategoryMonthlyTotalItem[]> = {};
    for (const monthKey of monthKeys) {
      grouped[this.categoryCacheKey(monthKey, owner)] = [];
    }
    for (const item of items) {
      (grouped[this.categoryCacheKey(item.month, owner)] ??= []).push(item);
    }
    this.categoryTotalsCache.update((current) => ({ ...current, ...grouped }));
  }

  private invalidateCategoryMonthlyTotals(monthKeys: string[]): void {
    if (monthKeys.length === 0) {
      return;
    }
    this.categoryTotalsCache.update((cache) => {
      const next = { ...cache };
      for (const monthKey of monthKeys) {
        delete next[this.categoryCacheKey(monthKey)];
      }
      return next;
    });
  }

  private finishCategoryMonths(monthKeys: string[], owner: LedgerOwner): void {
    for (const monthKey of monthKeys) {
      this.inFlightCategoryMonths.delete(this.categoryCacheKey(monthKey, owner));
    }
    this.endAnalyticsRequest();
  }

  currentMonth(): string {
    return this.currentMonthKey();
  }

  isMonthLoading(monthKey: string, scope: DashboardScopeKey): boolean {
    return this.loadingTransactionKeys()[this.trendCacheKey(monthKey, scope)] === true;
  }

  getPaymentSchedule(): PaymentScheduleResponse | null {
    return this.paymentScheduleState();
  }

  getPaymentHistory(): PaymentScheduleResponse | null {
    return this.paymentHistoryState();
  }

  loadPaymentHistory(options: { force?: boolean } = {}): void {
    if (this.historyLoading) {
      if (options.force) {
        this.historyRereadQueued = true;
      }
      return;
    }
    if (this.historyLoaded && !options.force) {
      return;
    }
    this.historyLoading = true;
    this.updateLoadingState();
    const generation = this.settingsGeneration;
    this.paymentFlowApi.getPaymentHistory().subscribe({
      next: (result) => {
        if (this.anyPaymentStatusWriteOut()) {
          this.historyRereadQueued = false;
          this.historyLoading = false;
          this.updateLoadingState();
          this.historyHeldForStatusWrite = true;
          return;
        }
        if (this.answersAnOlderSetting(generation) || this.historyRereadQueued) {
          this.historyRereadQueued = false;
          this.historyLoading = false;
          this.updateLoadingState();
          this.loadPaymentHistory({ force: true });
          return;
        }
        this.paymentHistoryState.set(result);
        this.historyLoaded = true;
        this.historyLoading = false;
        this.updateLoadingState();
      },
      error: (err) => {
        this.historyLoading = false;
        this.updateLoadingState();
        if (this.anyPaymentStatusWriteOut()) {
          this.historyRereadQueued = false;
          this.historyHeldForStatusWrite = true;
          return;
        }
        if (this.answersAnOlderSetting(generation) || this.historyRereadQueued) {
          this.historyRereadQueued = false;
          this.loadPaymentHistory({ force: true });
          return;
        }
        console.error('Failed to load payment history', err);
        this.error.set('支払い履歴の読み込みに失敗しました。');
      },
    });
  }

  loadPaymentTransactions(
    paymentId: string,
    onSuccess: (rows: ScopeTransactionRow[]) => void,
    onError: () => void,
  ): void {
    const cached = this.paymentTransactionCache.get(paymentId);
    if (cached) {
      onSuccess(cached);
      return;
    }
    const generation = this.settingsGeneration;
    const rowsGeneration = this.paymentRowsGeneration;
    this.paymentFlowApi.getPaymentTransactions(paymentId).subscribe({
      next: (result) => {
        if (this.answersAnOlderSetting(generation) || rowsGeneration !== this.paymentRowsGeneration) {
          this.loadPaymentTransactions(paymentId, onSuccess, onError);
          return;
        }
        const rows = foldAdvanceRows((result.items ?? []).map((item) => this.toScopeTransactionRow(item)));
        this.paymentTransactionCache.set(paymentId, rows);
        onSuccess(rows);
      },
      error: (err) => {
        if (this.answersAnOlderSetting(generation) || rowsGeneration !== this.paymentRowsGeneration) {
          this.loadPaymentTransactions(paymentId, onSuccess, onError);
          return;
        }
        console.error('Failed to load payment transactions', err);
        onError();
      },
    });
  }

  getOverviewMonth(): string {
    return this.overviewMonth();
  }

  getPaymentStatus(paymentId: string): PaymentStatusItem['status'] {
    return this.paymentStatuses()[paymentId]?.status ?? 'unpaid';
  }

  isSavingPaymentStatus(paymentId: string): boolean {
    return this.savingPaymentIds()[paymentId] === true;
  }

  updatePaymentStatus(paymentId: string, status: PaymentStatusItem['status']): void {
    if (this.isSavingPaymentStatus(paymentId)) {
      return;
    }
    const rollback = this.applyPaymentStatusLocally(paymentId, status, null);
    this.savingPaymentIds.update((state) => ({ ...state, [paymentId]: true }));
    this.scheduleRereadQueued = this.scheduleRereadQueued || this.scheduleLoading;
    this.historyRereadQueued = this.historyRereadQueued || this.historyLoading;
    this.paymentFlowApi.updatePaymentStatus(paymentId, status).subscribe({
      next: (item) => {
        this.releaseSavingPaymentId(paymentId);
        this.applyPaymentStatusLocally(item.payment_id, item.status, item);
        this.scheduleRereadQueued = this.scheduleRereadQueued || this.scheduleLoading;
        this.historyRereadQueued = this.historyRereadQueued || this.historyLoading;
        this.notice.set(status === 'paid' ? '引き落とし済みにしました。' : '未完了に戻しました。');
        this.noticeTone.set('success');
        this.rereadAfterStatusWrite();
      },
      error: (err) => {
        this.releaseSavingPaymentId(paymentId);
        rollback();
        console.error('Failed to update payment status', err);
        this.notice.set(UI_COPY.common.saveFailed);
        this.noticeTone.set('error');
        this.rereadAfterStatusWrite();
      },
    });
  }

  private anyPaymentStatusWriteOut(): boolean {
    return Object.keys(this.savingPaymentIds()).length > 0;
  }

  private rereadAfterStatusWrite(): void {
    if (this.anyPaymentStatusWriteOut()) {
      return;
    }
    if (this.scheduleHeldForStatusWrite) {
      this.scheduleHeldForStatusWrite = false;
      if (this.scheduleLoading) {
        this.scheduleRereadQueued = true;
      } else {
        this.loadPaymentSchedule();
      }
    }
    if (this.historyHeldForStatusWrite) {
      this.historyHeldForStatusWrite = false;
      this.loadPaymentHistory({ force: true });
    }
  }

  private releaseSavingPaymentId(paymentId: string): void {
    this.savingPaymentIds.update((state) => {
      const { [paymentId]: _released, ...rest } = state;
      return rest;
    });
  }

  private applyPaymentStatusLocally(
    paymentId: string,
    status: PaymentStatusItem['status'],
    confirmed: PaymentStatusItem | null,
  ): () => void {
    const previousItem = this.paymentStatuses()[paymentId];
    const previousSchedule = this.findPaymentStatusFields(this.paymentScheduleState(), paymentId);
    const previousHistory = this.findPaymentStatusFields(this.paymentHistoryState(), paymentId);

    const item: PaymentStatusItem = confirmed ?? {
      payment_id: paymentId,
      status,
      updated_at: previousItem?.updated_at ?? '',
    };
    this.paymentStatuses.update((state) => ({ ...state, [paymentId]: item }));
    this.paymentScheduleState.update((schedule) => this.withPaymentStatus(schedule, paymentId, status, null));
    this.paymentHistoryState.update((history) => this.withPaymentStatus(history, paymentId, status, null));

    return () => {
      this.paymentStatuses.update((state) => {
        if (previousItem === undefined) {
          const { [paymentId]: _removed, ...rest } = state;
          return rest;
        }
        return { ...state, [paymentId]: previousItem };
      });
      this.paymentScheduleState.update((schedule) => previousSchedule
        ? this.withPaymentStatus(schedule, paymentId, previousSchedule.status, previousSchedule.schedule_status)
        : schedule);
      this.paymentHistoryState.update((history) => previousHistory
        ? this.withPaymentStatus(history, paymentId, previousHistory.status, previousHistory.schedule_status)
        : history);
    };
  }

  private findPaymentStatusFields(
    response: PaymentScheduleResponse | null,
    paymentId: string,
  ): Pick<PaymentScheduleItem, 'status' | 'schedule_status'> | null {
    const payment = response?.months
      .flatMap((month) => month.payments)
      .find((row) => row.payment_id === paymentId);
    return payment ? { status: payment.status, schedule_status: payment.schedule_status } : null;
  }

  private withPaymentStatus(
    response: PaymentScheduleResponse | null,
    paymentId: string,
    status: PaymentStatusItem['status'],
    scheduleStatus: PaymentScheduleItem['schedule_status'] | null,
  ): PaymentScheduleResponse | null {
    if (!response) {
      return response;
    }
    return {
      ...response,
      months: response.months.map((month) => ({
        ...month,
        payments: month.payments.map((payment) => payment.payment_id === paymentId
          ? {
              ...payment,
              status,
              schedule_status: scheduleStatus
                ?? (status === 'paid' ? 'completed' : payment.schedule_status),
            }
          : payment),
      })),
    };
  }

  shouldShowDepositReminder(): boolean {
    return isDepositReminderWindow();
  }

  getOverviewMonthOptions(): MonthOption[] {
    return this.recentMonthKeys(TREND_MONTH_WINDOW).map((month) => ({
      key: month,
      label: this.monthLabel(month),
    }));
  }

  setOverviewMonth(month: string): void {
    this.overviewMonth.set(month);
  }

  moveOverviewMonth(direction: -1 | 1): void {
    const options = this.getOverviewMonthOptions();
    const currentIndex = options.findIndex((option) => option.key === this.overviewMonth());
    if (currentIndex < 0) {
      return;
    }
    const nextIndex = currentIndex + direction;
    if (nextIndex < 0 || nextIndex >= options.length) {
      return;
    }
    this.overviewMonth.set(options[nextIndex].key);
  }

  getTransactions(scope: DashboardScopeKey): ScopeTransactionRow[] {
    return this.getTrendTransactions(this.currentMonthKey(), scope);
  }

  getTransactionsForMonth(scope: DashboardScopeKey, monthKey: string): ScopeTransactionRow[] {
    return this.getTrendTransactions(monthKey, scope);
  }

  getTrendTransactions(monthKey: string, scope: DashboardScopeKey, owner: LedgerOwner = 'me'): TrendTransactionRow[] {
    const cacheKey = this.trendCacheKey(monthKey, scope, owner);
    return this.trendTransactionsCache()[cacheKey] ?? [];
  }

  refreshDashboardMonths(monthKeys: string[], failureNotice: string = UI_COPY.common.saveFailed): void {
    const targets = [...new Set(monthKeys.filter((monthKey) => !!monthKey))];
    if (targets.length === 0) {
      return;
    }
    this.monthsWritten(targets);
    this.invalidatePaymentTransactions();
    this.invalidateCategoryMonthlyTotals(targets);
    this.dropOtherMembersLists(targets);

    const generation = this.settingsGeneration;
    const asked = targets.map((monthKey) => this.monthGeneration(monthKey));
    forkJoin(targets.map((monthKey) => forkJoin({
      shareTransactions: this.api.getScopedTransactions('shared', monthKey),
      personalTransactions: this.api.getScopedTransactions('personal', monthKey),
    }))).subscribe({
      next: (results) => {
        if (this.answersAnOlderSetting(generation)) {
          return;
        }
        results.forEach((result, index) => {
          if (this.monthGeneration(targets[index]) === asked[index]) {
            this.applyMonthRefresh(targets[index], result);
          }
        });
      },
      error: (err) => {
        console.error('Failed to refresh dashboard month data', err);
        this.notice.set(failureNotice);
        this.noticeTone.set('error');
      },
    });
  }

  heldMonths(): string[] {
    const keys = [
      ...Object.keys(this.trendTransactionsCache()),
      ...Object.keys(this.categoryTotalsCache()),
      ...Object.keys(this.loadingTransactionKeys()),
    ];
    return [...new Set(keys.map((cacheKey) => cacheKey.split(':')[0]).filter((monthKey) => !!monthKey))].sort();
  }

  private invalidatePaymentTransactions(): void {
    this.paymentTransactionCache.clear();
    this.paymentRowsGeneration += 1;
  }

  divisionOf(row: Pick<ScopeTransactionRow, 'scope' | 'ownerUserId'>): RowDivision {
    if (row.scope === 'share') {
      return 'share';
    }
    const self = this.display.settings().self_user_id;
    return row.ownerUserId && self && row.ownerUserId !== self ? row.ownerUserId : 'mine';
  }

  getDisplayedScope(row: Pick<ScopeTransactionRow, 'transactionId' | 'scope' | 'ownerUserId'>): RowDivision {
    return this.pendingScopeByTransactionId()[row.transactionId] ?? this.divisionOf(row);
  }


  hasPendingScopeChange(row: Pick<ScopeTransactionRow, 'transactionId' | 'scope' | 'apiScope' | 'ownerUserId'>): boolean {
    const staged = this.pendingScopeByTransactionId()[row.transactionId];
    if (staged === undefined) return false;
    return row.apiScope === null || staged !== this.divisionOf(row);
  }

  pendingScopeChangeCount(
    rows: Array<Pick<ScopeTransactionRow, 'transactionId' | 'scope' | 'apiScope' | 'ownerUserId'>>,
  ): number {
    return rows.filter((row) => this.hasPendingScopeChange(row)).length;
  }

  ensureTrendTransactions(monthKey: string, scope: DashboardScopeKey, owner: LedgerOwner = 'me'): void {
    const cacheKey = this.trendCacheKey(monthKey, scope, owner);
    if (!monthKey || this.trendTransactionsCache()[cacheKey] || this.loadingTransactionKeys()[cacheKey]) {
      return;
    }

    this.loadingTransactionKeys.update((state) => ({ ...state, [cacheKey]: true }));
    this.beginAnalyticsRequest();
    const generation = this.settingsGeneration;
    const asked = this.monthGeneration(monthKey);
    this.api.getScopedTransactions(this.toApiScope(scope), monthKey, owner).subscribe({
      next: (summary) => {
        if (this.answersAnOlderSetting(generation) || asked !== this.monthGeneration(monthKey)) {
          this.finishTransactionKey(cacheKey);
          this.ensureTrendTransactions(monthKey, scope, owner);
          return;
        }
        const rows = foldAdvanceRows((summary.items ?? []).map((item) => this.toTrendTransactionRow(item)));
        if (owner === OWN_LEDGER) {
          this.dropStagedScopesWithNothingLeftToStandOn(monthKey, [scope], rows);
        }
        this.trendTransactionsCache.update((cache) => ({
          ...cache,
          [cacheKey]: rows,
        }));
        this.updatedAt.set(this.updatedAt() ?? today().toISOString());
        this.finishTransactionKey(cacheKey);
      },
      error: (err) => {
        this.finishTransactionKey(cacheKey);
        if (this.answersAnOlderSetting(generation) || asked !== this.monthGeneration(monthKey)) {
          this.ensureTrendTransactions(monthKey, scope, owner);
          return;
        }
        console.error('Failed to load trend transactions', err);
        this.error.set(LOAD_ERROR_MESSAGE);
      },
    });
  }

  ensureLedgerTransactions(monthKey: string, scope: LedgerScope, owner: LedgerOwner = 'me'): void {
    if (owner !== OWN_LEDGER) {
      this.ensureTrendTransactions(monthKey, 'mine', owner);
      return;
    }
    if (scope !== 'all') {
      this.ensureTrendTransactions(monthKey, scope);
      return;
    }
    const cacheKey = this.trendCacheKey(monthKey, 'all');
    if (!monthKey || this.trendTransactionsCache()[cacheKey] || this.loadingTransactionKeys()[cacheKey]) {
      return;
    }
    this.loadingTransactionKeys.update((state) => ({ ...state, [cacheKey]: true }));
    this.beginAnalyticsRequest();
    const generation = this.settingsGeneration;
    const asked = this.monthGeneration(monthKey);
    this.api.getAllScopeTransactions(monthKey).subscribe({
      next: (summary) => {
        if (this.answersAnOlderSetting(generation) || asked !== this.monthGeneration(monthKey)) {
          this.finishTransactionKey(cacheKey);
          this.ensureLedgerTransactions(monthKey, 'all');
          return;
        }
        const rows = foldAdvanceRows((summary.items ?? []).map((item) => this.toTrendTransactionRow(item)));
        this.dropStagedScopesWithNothingLeftToStandOn(monthKey, 'every row', rows);
        this.trendTransactionsCache.update((cache) => ({
          ...cache,
          [cacheKey]: rows,
        }));
        this.updatedAt.set(this.updatedAt() ?? today().toISOString());
        this.finishTransactionKey(cacheKey);
      },
      error: (err) => {
        this.finishTransactionKey(cacheKey);
        if (this.answersAnOlderSetting(generation) || asked !== this.monthGeneration(monthKey)) {
          this.ensureLedgerTransactions(monthKey, 'all');
          return;
        }
        console.error('Failed to load ledger transactions', err);
        this.error.set(LOAD_ERROR_MESSAGE);
      },
    });
  }

  getLedgerTransactions(monthKey: string, scope: LedgerScope, owner: LedgerOwner = 'me'): TrendTransactionRow[] {
    if (owner !== OWN_LEDGER) {
      return this.getTrendTransactions(monthKey, 'mine', owner);
    }
    if (scope !== 'all') {
      return this.getTrendTransactions(monthKey, scope);
    }
    return this.trendTransactionsCache()[this.trendCacheKey(monthKey, 'all')] ?? [];
  }

  isLedgerMonthLoading(monthKey: string, scope: LedgerScope, owner: LedgerOwner = 'me'): boolean {
    const asked = owner === OWN_LEDGER ? scope : 'mine';
    return this.loadingTransactionKeys()[this.trendCacheKey(monthKey, asked, owner)] === true;
  }

  reloadTrendTransactions(monthKey: string): void {
    this.monthsWritten([monthKey]);
    this.trendTransactionsCache.update((cache) => {
      const next = { ...cache };
      delete next[this.trendCacheKey(monthKey, 'share')];
      delete next[this.trendCacheKey(monthKey, 'mine')];
      delete next[this.trendCacheKey(monthKey, 'all')];
      return next;
    });
    this.ensureTrendTransactions(monthKey, 'share');
    this.ensureTrendTransactions(monthKey, 'mine');
  }

  getCategoryOptions(): CategoryOption[] {
    return this.categoryOptionsState();
  }

  isLearnableCategory(category: string): boolean {
    return this.learnableCategoryKeys().has(category);
  }

  formatCategoryLabel(category: string): string {
    const item = this.categoryOptionsState().find((option) => option.key === category);
    if (!item) {
      return category;
    }
    return `${item.emoji} ${item.label}`;
  }

  updateTransactionCategory(
    scope: DashboardScopeKey,
    transactionId: string,
    category: string,
    onSaved?: () => void,
    rememberForMerchant = false,
  ): void {
    const current = this.findTransaction(scope, transactionId);
    if (!current) {
      return;
    }

    const payload: TransactionOverridePayload = {
      usage_date: this.toApiUsageDate(current.usageDate),
      amount: current.signedAmount,
      merchant: current.merchant,
      category,
      ...(rememberForMerchant ? { remember_for_merchant: true } : {}),
    };

    this.categoryWritesInFlight.update((count) => count + 1);
    this.api.updateTransactionOverride(current.transactionId, payload).pipe(
      finalize(() => this.categoryWritesInFlight.update((count) => count - 1)),
    ).subscribe({
      next: (response) => {
        if (response.transaction_id !== current.transactionId) {
          console.error('Override target mismatch', {
            expected: current.transactionId,
            actual: response.transaction_id,
          });
          this.notice.set(UI_COPY.common.saveFailed);
          this.noticeTone.set('error');
          return;
        }
        this.applyTransactionPatch(current.transactionId, current.scope, {
          category,
          apiCategory: category,
          categorySource: 'manual',
        });
        this.refreshDashboardMonths([current.usageDate.slice(0, 7)]);
        this.notice.set(UI_COPY.common.changesSaved);
        this.noticeTone.set('success');
        onSaved?.();
      },
      error: (err) => {
        console.error('Failed to update transaction category', err);
        const refused = refusalSentence(err);
        const field = refusedStoredField(err);
        this.notice.set(
          refused !== null
            ? refused
            : field === 'both'
            ? UI_COPY.common.storedAmountAndMerchantRefused
            : field === 'amount'
              ? UI_COPY.common.storedAmountRefused
              : field === 'merchant'
                ? UI_COPY.common.storedMerchantRefused
                : UI_COPY.common.saveFailed,
        );
        this.noticeTone.set('error');
      },
    });
  }

  stageTransactionScope(
    transactionId: string,
    originalScope: RowDivision | null,
    nextScope: RowDivision,
  ): void {
    const undone = originalScope !== null && nextScope === originalScope;
    if (undone) {
      this.undoneScopeIds.add(transactionId);
    } else {
      this.undoneScopeIds.delete(transactionId);
    }
    this.pendingScopeByTransactionId.update((state) => {
      const next = { ...state };
      if (undone) {
        delete next[transactionId];
      } else {
        next[transactionId] = nextScope;
      }
      return next;
    });
    const month = undone ? null : this.monthOfCachedRow(transactionId);
    if (month === null) {
      this.stagedRowFacts.delete(transactionId);
    } else {
      this.stagedRowFacts.set(transactionId, { month, side: originalScope });
    }
  }

  settleSentScopes(sent: Readonly<Record<string, { scope: RowDivision; before: RowDivision | null }>>): void {
    const staged = this.pendingScopeByTransactionId();
    const next = { ...staged };
    for (const [transactionId, { scope, before }] of Object.entries(sent)) {
      const now = staged[transactionId];
      if (now === scope) {
        delete next[transactionId];
      } else if (now === undefined && this.undoneScopeIds.has(transactionId) && before !== null && before !== scope) {
        next[transactionId] = before;
      }
      this.undoneScopeIds.delete(transactionId);
    }
    this.pendingScopeByTransactionId.set(next);
  }

  dropRefusedScopes(sent: Readonly<Record<string, { scope: RowDivision }>>): void {
    const next = { ...this.pendingScopeByTransactionId() };
    for (const [transactionId, { scope }] of Object.entries(sent)) {
      if (next[transactionId] === scope) {
        delete next[transactionId];
        this.stagedRowFacts.delete(transactionId);
      }
      this.undoneScopeIds.delete(transactionId);
    }
    this.pendingScopeByTransactionId.set(next);
  }

  discardPendingScopeChanges(): void {
    this.undoneScopeIds.clear();
    this.pendingScopeByTransactionId.set({});
    this.stagedRowFacts.clear();
  }

  readonly stagedScopeTransactionIds = computed(() => Object.keys(this.pendingScopeByTransactionId()));

  savePendingScopeChanges(rows: ScopeChangeCandidate[], onSaved?: () => void, onFailed?: (rowsMoved?: boolean) => void): boolean {
    if (this.savingScopeChanges()) {
      return false;
    }

    const pendingRows = rows
      .map((row) => ({ row, nextScope: this.pendingScopeByTransactionId()[row.transactionId] }))
      .filter((entry): entry is { row: ScopeTransactionRow | TrendTransactionRow; nextScope: RowDivision } => !!entry.nextScope);

    if (pendingRows.length === 0) {
      return false;
    }

    this.savingScopeChanges.set(true);
    this.clearNotice();
    const sent: Record<string, { scope: RowDivision; before: RowDivision | null }> = {};
    for (const { row, nextScope } of pendingRows) {
      sent[row.transactionId] = { scope: nextScope, before: row.apiScope ? this.divisionOf(row) : null };
    }
    this.scopesInFlight = sent;
    this.cancelledWhileSaving = { carried: 0, later: 0 };

    this.api.refileTransactions(
      pendingRows.map(({ row, nextScope }) => this.refileItem(row, nextScope)),
    ).subscribe({
      next: (response) => {
        const responses = response.items ?? [];
        const responseIds = new Set(responses.map((item) => item.transaction_id));
        const missingResponse = pendingRows.find(({ row }) => !responseIds.has(row.transactionId));
        if (missingResponse) {
          console.error('Refile target mismatch', {
            expected: missingResponse.row.transactionId,
            actual: responses.map((item) => item.transaction_id),
          });
          this.noticeScopeSave(UI_COPY.common.saveFailed, 'error', this.endScopeSave());
          onFailed?.();
          return;
        }
        this.settleSentScopes(sent);
        const cancelled = this.endScopeSave();
        this.refreshDashboardMonths(
          pendingRows.map(({ row }) => row.usageDate.slice(0, 7)),
        );
        onSaved?.();
        this.noticeScopeSave(UI_COPY.common.changesSaved, 'success', cancelled);
      },
      error: (err) => {
        console.error('Failed to save transaction scope changes', err);
        if (isRowMovedRefusal(err)) {
          this.dropRefusedScopes(sent);
          const cancelled = this.endScopeSave();
          this.refreshDashboardMonths(pendingRows.map(({ row }) => row.usageDate.slice(0, 7)));
          this.noticeScopeSave(UI_COPY.common.rowsMovedByOthers, 'error', cancelled);
          onFailed?.(true);
          return;
        }
        this.noticeScopeSave(refusalSentence(err) ?? UI_COPY.common.saveFailed, 'error', this.endScopeSave());
        onFailed?.();
      },
    });
    return true;
  }

  refileItem(row: Pick<ScopeTransactionRow, 'transactionId' | 'apiScope' | 'ownerUserId'>, target: RowDivision): RefileItem {
    const self = this.display.settings().self_user_id;
    return {
      transaction_id: row.transactionId,
      from: { scope: row.apiScope, owner_user_id: row.ownerUserId || self },
      to: target === 'share'
        ? { scope: 'shared', owner_user_id: null }
        : { scope: 'personal', owner_user_id: target === 'mine' ? self : target },
    };
  }

  clearNotice(): void {
    this.notice.set(null);
    this.noticeTone.set(null);
  }

  notifyChangesSaved(): void {
    this.notice.set(UI_COPY.common.changesSaved);
    this.noticeTone.set('success');
  }

  notifyChangesFailed(message: string = UI_COPY.common.saveFailed): void {
    this.notice.set(message);
    this.noticeTone.set('error');
  }

  refresh(): void {
    if (this.scheduleLoading) {
      this.scheduleRereadQueued = true;
    } else {
      this.loadPaymentSchedule();
    }
    if (this.historyLoaded || this.historyLoading) {
      this.loadPaymentHistory({ force: true });
    }
  }

  private loadPaymentSchedule(): void {
    if (this.scheduleLoading) {
      return;
    }
    this.scheduleLoading = true;
    this.updateLoadingState();
    this.error.set(null);
    const currentMonth = this.currentMonthKey();
    const fromMonth = this.offsetMonthKey(currentMonth, -1);
    const toMonth = this.offsetMonthKey(currentMonth, 1);
    const generation = this.settingsGeneration;
    const profileSaves = this.userProfile.savesAsked();
    const profileOrder = this.userProfile.readAsked();
    this.paymentFlowApi.getPaymentSchedule(fromMonth, toMonth).subscribe({
      next: (result) => {
        if (this.anyPaymentStatusWriteOut()) {
          this.scheduleRereadQueued = false;
          this.scheduleLoading = false;
          this.updateLoadingState();
          this.scheduleHeldForStatusWrite = true;
          return;
        }
        if (this.answersAnOlderSetting(generation) || this.scheduleRereadQueued) {
          this.scheduleRereadQueued = false;
          this.scheduleLoading = false;
          this.updateLoadingState();
          this.loadPaymentSchedule();
          return;
        }
        this.paymentScheduleState.set(result);
        this.userProfile.applyScheduleParticipants(result.participants, profileSaves, profileOrder);
        this.updatedAt.set(result.generated_at);
        this.scheduleLoading = false;
        this.updateLoadingState();
      },
      error: (err) => {
        this.scheduleLoading = false;
        this.updateLoadingState();
        if (this.anyPaymentStatusWriteOut()) {
          this.scheduleRereadQueued = false;
          this.scheduleHeldForStatusWrite = true;
          return;
        }
        if (this.answersAnOlderSetting(generation) || this.scheduleRereadQueued) {
          this.scheduleRereadQueued = false;
          this.loadPaymentSchedule();
          return;
        }
        console.error('Failed to load payment schedule', err);
        this.error.set('支払い予定の読み込みに失敗しました。');
      },
    });
  }

  private updateLoadingState(): void {
    this.loading.set(this.scheduleLoading || this.historyLoading || this.analyticsRequestsInFlight > 0);
  }

  private beginAnalyticsRequest(): void {
    this.analyticsRequestsInFlight += 1;
    this.updateLoadingState();
  }

  private endAnalyticsRequest(): void {
    this.analyticsRequestsInFlight = Math.max(0, this.analyticsRequestsInFlight - 1);
    this.updateLoadingState();
  }

  private finishTransactionKey(cacheKey: string): void {
    this.loadingTransactionKeys.update((state) => {
      const next = { ...state };
      delete next[cacheKey];
      return next;
    });
    this.endAnalyticsRequest();
  }

  private toScopeTransactionRow(item: TransactionItem): ScopeTransactionRow {
    return {
      id: item.id,
      transactionId: item.transaction_id ?? `row-${item.id}`,
      scope: this.toDashboardScope(item.scope ?? 'shared'),
      apiScope: item.scope ?? null,
      usageDate: item.usage_date ?? '',
      dateKey: (item.usage_date ?? '').slice(0, 10),
      merchant: item.merchant,
      merchantNormalized: item.merchant_normalized ?? item.merchant,
      category: item.category ?? 'uncategorized',
      apiCategory: item.category ?? null,
      categorySource: item.category_source ?? 'rule',
      sourceRecordId: item.source_record_id ?? item.message_id ?? '',
      signedAmount: item.amount,
      source: cardTextOf(item),
      sourceKey: (item.source ?? '').toUpperCase(),
      cardId: item.card_id ?? null,
      cardLabel: item.card_label ?? null,
      needsReview: item.needs_review ?? false,
      isEdited: item.is_edited ?? false,
      isManual: (item.transaction_id ?? '').startsWith('manual-'),
      advanceGroupId: item.advance_group_id ?? null,
      advancePayerUserId: item.advance_payer_user_id ?? null,
      advanceRegisteredBy: item.advance_registered_by ?? null,
      origin: transactionOriginOf(item),
      ownerUserId: item.personal_user_id ?? null,
      advanceTotal: item.advance_total ?? null,
      advanceMembers: item.advance_members ?? null,
      merchantLearnable: item.merchant_learnable === true,
    };
  }

  private toTrendTransactionRow(item: TransactionItem): TrendTransactionRow {
    return this.toScopeTransactionRow(item);
  }

  private toCategoryOption(item: CategoryCatalogItem): CategoryOption {
    return {
      key: item.key,
      label: CATEGORY_LABELS_JA[item.key] ?? item.label,
      emoji: item.emoji || '•',
      cashflowGroup: item.cashflow_group || 'variable_expense',
    };
  }

  private toApiScope(scope: DashboardScopeKey): ApiScope {
    return scope === 'share' ? 'shared' : 'personal';
  }

  private toDashboardScope(scope: ApiScope): DashboardScopeKey {
    return scope === 'shared' ? 'share' : 'mine';
  }

  private applyMonthRefresh(
    monthKey: string,
    result: {
      shareTransactions: TransactionSummary;
      personalTransactions: TransactionSummary;
    },
  ): void {
    const shareRows = foldAdvanceRows((result.shareTransactions.items ?? []).map((item) => this.toTrendTransactionRow(item)));
    const personalRows = foldAdvanceRows((result.personalTransactions.items ?? []).map((item) => this.toTrendTransactionRow(item)));

    this.dropStagedScopesWithNothingLeftToStandOn(monthKey, ['share', 'mine'], [...shareRows, ...personalRows]);

    this.trendTransactionsCache.update((cache) => {
      const next = { ...cache };
      next[this.trendCacheKey(monthKey, 'share')] = shareRows;
      next[this.trendCacheKey(monthKey, 'mine')] = personalRows;
      delete next[this.trendCacheKey(monthKey, 'all')];
      return next;
    });

    this.updatedAt.set(this.updatedAt() ?? today().toISOString());
  }

  private currentMonthKey(): string {
    return monthKey();
  }

  private offsetMonthKey(key: string, offset: number): string {
    return shiftMonth(key, offset);
  }

  private defaultOverviewMonthKey(): string {
    const reference = today();
    return reference.getDate() <= 10 ? shiftMonth(monthKey(reference), -1) : monthKey(reference);
  }

  private recentMonthKeys(count: number): string[] {
    const current = monthKey();
    return Array.from({ length: count }, (_, index) => shiftMonth(current, index - (count - 1)));
  }

  private monthLabel(monthKey: string): string {
    const [year, month] = monthKey.split('-');
    return `${year}年${month}月`;
  }

  private dateKey(value: Date): string {
    return toDateKey(value);
  }

  private cacheKey(monthKey: string, scope: LedgerScope | 'any', owner = 'me'): string {
    return owner === 'me' ? `${monthKey}:${scope}` : `${monthKey}:${scope}:${owner}`;
  }

  private dropStagedScopesWithNothingLeftToStandOn(
    monthKey: string,
    speaksFor: 'every row' | readonly DashboardScopeKey[],
    rows: readonly TrendTransactionRow[],
  ): void {
    const staged = this.pendingScopeByTransactionId();
    const stagedIds = Object.keys(staged);
    for (const transactionId of [...this.stagedRowFacts.keys()]) {
      if (!(transactionId in staged)) {
        this.stagedRowFacts.delete(transactionId);
      }
    }
    if (stagedIds.length === 0) {
      return;
    }
    const answered = new Map(rows.map((row) => [row.transactionId, row]));
    const dropped: string[] = [];
    for (const transactionId of stagedIds) {
      const row = answered.get(transactionId);
      if (row !== undefined) {
        if (row.apiScope !== null && staged[transactionId] === this.divisionOf(row)) {
          dropped.push(transactionId);
        } else {
          this.stagedRowFacts.set(transactionId, { month: monthKey, side: row.apiScope === null ? null : this.divisionOf(row) });
        }
        continue;
      }
      const facts = this.stagedRowFacts.get(transactionId);
      if (facts === undefined || facts.month !== monthKey) {
        continue;
      }
      if (facts.side !== null && facts.side !== 'share' && facts.side !== 'mine') {
        continue;
      }
      if (speaksFor === 'every row' || (facts.side !== null && (speaksFor as readonly RowDivision[]).includes(facts.side))) {
        dropped.push(transactionId);
      }
    }
    if (dropped.length === 0) {
      return;
    }
    this.pendingScopeByTransactionId.update((state) => {
      const next = { ...state };
      for (const transactionId of dropped) {
        delete next[transactionId];
      }
      return next;
    });
    for (const transactionId of dropped) {
      this.stagedRowFacts.delete(transactionId);
    }
  }

  private monthOfCachedRow(transactionId: string): string | null {
    for (const [cacheKey, rows] of Object.entries(this.trendTransactionsCache())) {
      if (!this.isOwnLedgerKey(cacheKey)) {
        continue;
      }
      if (rows.some((row) => row.transactionId === transactionId)) {
        return cacheKey.split(':')[0];
      }
    }
    return null;
  }

  private dropOtherMembersLists(monthKeys: string[]): void {
    const months = new Set(monthKeys);
    const ofThoseMonths = (cacheKey: string) => !this.isOwnLedgerKey(cacheKey) && months.has(cacheKey.split(':')[0]);
    this.trendTransactionsCache.update((cache) => Object.fromEntries(
      Object.entries(cache).filter(([cacheKey]) => !ofThoseMonths(cacheKey)),
    ));
    this.categoryTotalsCache.update((cache) => Object.fromEntries(
      Object.entries(cache).filter(([cacheKey]) => !ofThoseMonths(cacheKey)),
    ));
  }

  private isOwnLedgerKey(cacheKey: string): boolean {
    return cacheKey.split(':').length === 2;
  }

  private trendCacheKey(monthKey: string, scope: LedgerScope, owner = 'me'): string {
    return this.cacheKey(monthKey, scope, owner);
  }

  private categoryCacheKey(monthKey: string, owner = 'me'): string {
    return this.cacheKey(monthKey, 'any', owner);
  }

  private toApiUsageDate(value: string): string {
    if (!value) {
      return '';
    }
    return value.includes('T') ? value : `${value}T00:00:00`;
  }

  findOwnRow(transactionId: string): TrendTransactionRow | null {
    for (const [cacheKey, rows] of Object.entries(this.trendTransactionsCache())) {
      if (!this.isOwnLedgerKey(cacheKey)) {
        continue;
      }
      const match = rows.find((row) => row.transactionId === transactionId);
      if (match) {
        return match;
      }
    }
    return null;
  }

  private findTransaction(scope: DashboardScopeKey, transactionId: string): ScopeTransactionRow | null {
    for (const [cacheKey, rows] of Object.entries(this.trendTransactionsCache())) {
      if (!this.isOwnLedgerKey(cacheKey)) {
        continue;
      }
      const match = rows.find((row) => row.transactionId === transactionId && row.scope === scope);
      if (match) {
        return match;
      }
    }
    return null;
  }

  private applyTransactionPatch(
    transactionId: string,
    scope: DashboardScopeKey,
    patch: Partial<Pick<ScopeTransactionRow, 'category' | 'apiCategory' | 'categorySource'>>,
  ): void {
    this.invalidatePaymentTransactions();
    this.trendTransactionsCache.update((cache) => {
      const next: Record<string, TrendTransactionRow[]> = {};
      for (const [key, rows] of Object.entries(cache)) {
        next[key] = rows.map((row) => (
          row.transactionId === transactionId && row.scope === scope ? { ...row, ...patch } : row
        ));
      }
      return next;
    });
  }

  private applyTransactionScope(
    transactionId: string,
    originalScope: DashboardScopeKey,
    nextScope: DashboardScopeKey,
  ): void {
    this.trendTransactionsCache.update((cache) => {
      const next: Record<string, TrendTransactionRow[]> = {};
      const movedRowsByMonth = new Map<string, TrendTransactionRow>();

      for (const [key, rows] of Object.entries(cache)) {
        const [monthKey, cacheScope] = key.split(':') as [string, DashboardScopeKey];
        const movedRow = rows.find((row) => row.transactionId === transactionId && row.scope === originalScope);
        if (movedRow && cacheScope === originalScope) {
          movedRowsByMonth.set(monthKey, { ...movedRow, scope: nextScope });
        }
        next[key] = rows.filter((row) => row.transactionId !== transactionId);
      }

      for (const [monthKey, movedRow] of movedRowsByMonth.entries()) {
        const targetKey = this.trendCacheKey(monthKey, nextScope);
        next[targetKey] = [
          movedRow,
          ...(next[targetKey] ?? []).filter((row) => row.transactionId !== transactionId),
        ];
      }
      return next;
    });
  }

}
