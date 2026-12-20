import { CommonModule, CurrencyPipe } from '@angular/common';
import { AfterViewInit, Component, DestroyRef, ElementRef, HostListener, OnDestroy, computed, effect, inject, signal, untracked, viewChild } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router } from '@angular/router';
import { AuthService } from '../core/auth.service';
import { ScopeTransactionRow } from '../core/dashboard-model';
import { DashboardService } from '../core/dashboard.service';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { PaymentScheduleResponse } from '../core/payment-flow-api.service';
import { UserProfileService } from '../core/user-profile.service';
import { dateKey as toDateKey, weekdayLabel as toWeekdayLabel } from '../shared/calendar';
import { depositBreakdownParts, depositScopeAmounts } from '../shared/scope-amounts';
import { PaymentFlowBlock, PaymentFlowTransaction, PaymentPerson } from './dashboard-home-model';
import { PaneSeparatorComponent } from './pane-separator';
import { nextPayment } from './payment-groups';
import { PaymentScheduleListComponent } from './payment-schedule-list';
import { PaymentWorkspaceComponent } from './payment-workspace';
import { formatYen } from '../shared/yen';
import { hasBilledRows } from './payment-status';

type PaymentHistorySortKey = 'dueDate' | 'cardName' | 'status' | 'amount' | 'accountName' | 'depositSummary';
type SortDirection = 'asc' | 'desc';
const PAYMENT_HISTORY_PAGE_SIZE = 10;

const SPLIT_MEDIA_QUERY = '(min-width: 1060px)';

const LEFT_MIN = 280;
const LEFT_MAX = 520;
const RIGHT_MIN = 640;
const SEPARATOR_WIDTH = 12;
const INITIAL_LEFT_RATIO = 0.32;
const LEFT_WIDTH_KEY = 'dashboard.top.leftPaneWidth';

interface LoadedTransactions {
  paymentId: string;
  rows: PaymentFlowTransaction[];
}

interface SelectionRequest {
  paymentId: string | null;
  fromUrl: boolean;
}

type HeldAction =
  | ({ kind: 'select' } & SelectionRequest)
  | { kind: 'leave'; resolve: (leave: boolean) => void };

@Component({
  selector: 'app-dashboard-home',
  standalone: true,
  imports: [CommonModule, CurrencyPipe, PaneSeparatorComponent, PaymentScheduleListComponent, PaymentWorkspaceComponent],
  template: `
    <main class="prototype-shell">
      <section class="overview-hero">
        <div>
          <h1>支払い予定</h1>
          <p class="lead">誰が、どの口座へ、いくら入れるべきかを支払い日順に整理します。</p>
        </div>
      </section>

      <section class="flow-shell" aria-label="支払い予定">
        <div
          class="master-detail"
          [class.master-detail--split]="isWide()"
          [style.grid-template-columns]="splitColumns()"
          #masterDetail
        >
          @if (showList()) {
            <app-payment-schedule-list
              class="master-detail__list"
              [blocks]="blocks()"
              [today]="today"
              [selectedId]="selectedId()"
              (selectPayment)="requestSelection($event)"
            />
          }
          @if (isWide() && selectedBlock()) {
            <app-pane-separator
              class="master-detail__separator"
              [value]="leftPaneWidth()"
              [min]="LEFT_MIN"
              [max]="leftPaneMax()"
              (valueChange)="setLeftPaneWidth($event)"
              (reset)="resetLeftPaneWidth()"
            />
          }
          @if (selectedBlock(); as block) {
            @for (current of [block]; track current.id) {
              <app-payment-workspace
                class="master-detail__workspace"
                [block]="current"
                [transactions]="selectedTransactions()"
                [loading]="detailLoading()"
                [error]="detailError()"
                [compact]="!isWide()"
                [statusSaving]="dashboard.isSavingPaymentStatus(current.id)"
                (save)="saveScopeChanges()"
                (retry)="retryDetail()"
                (back)="requestSelection(null)"
                (markStatus)="markPaymentStatus(current, $event)"
              />
            }
          } @else if (isWide()) {
            <p class="master-detail__placeholder">左の一覧から支払いを選んでください。</p>
          }
        </div>

        <section class="payment-history" aria-label="支払い履歴・予定">
          <div class="payment-history-head">
            <div>
              <p class="eyebrow">支払い履歴・予定</p>
              <h3>支払い履歴・予定</h3>
            </div>
            <span>確定済み・予定分をカード別に表示</span>
          </div>

          <div class="payment-history-table-wrap">
            <table class="payment-history-table">
              <thead>
                <tr>
                  <th>
                    <button class="sort-header" type="button" (click)="toggleHistorySort('dueDate')">
                      引き落とし日 <span>{{ sortIndicator('dueDate') }}</span>
                    </button>
                  </th>
                  <th>
                    <button class="sort-header" type="button" (click)="toggleHistorySort('cardName')">
                      カード <span>{{ sortIndicator('cardName') }}</span>
                    </button>
                  </th>
                  <th>
                    <button class="sort-header" type="button" (click)="toggleHistorySort('status')">
                      状態 <span>{{ sortIndicator('status') }}</span>
                    </button>
                  </th>
                  <th>
                    <button class="sort-header" type="button" (click)="toggleHistorySort('amount')">
                      請求額 <span>{{ sortIndicator('amount') }}</span>
                    </button>
                  </th>
                  <th>
                    <button class="sort-header" type="button" (click)="toggleHistorySort('accountName')">
                      引き落とし口座 <span>{{ sortIndicator('accountName') }}</span>
                    </button>
                  </th>
                  <th>
                    <button class="sort-header" type="button" (click)="toggleHistorySort('depositSummary')">
                      入金内訳 <span>{{ sortIndicator('depositSummary') }}</span>
                    </button>
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr
                  *ngFor="let block of paymentHistoryRows()"
                  [class.payment-history-row--completed]="block.status === 'completed'"
                >
                  <td>
                    {{ dateSlash(block.dueDate) }}
                    <span [style.color]="weekdayColor(block.dueDate)">{{ weekdayLabel(block.dueDate) }}</span>
                  </td>
                  <td class="wrap-name">{{ block.cardName }}</td>
                  <td>
                    <span class="status-pill" [class.status-pill--done]="block.status === 'completed'">
                      {{ statusLabel(block) }}
                    </span>
                  </td>
                  <td>{{ hasBilledRows(block) ? (block.amount | currency:'JPY':'symbol':'1.0-0') : '未確定' }}</td>
                  <td class="wrap-name">{{ block.accountName }}</td>
                  <td>
                    <ng-container *ngIf="block.depositInstructions.length > 0; else noHistoryDeposit">
                      <div
                        *ngFor="let row of block.depositInstructions"
                        style="display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px 14px;margin-bottom:8px;color:var(--text);"
                      >
                        <span>
                          <strong class="deposit-payee">
                            <span
                              class="person-chip person-chip--compact"
                              [class.person-chip--partner]="personSlot(row.person) === 1"
                            >
                              <img class="person-chip__avatar" [src]="personAvatar(row.person)" [alt]="personLabel(row.person)" />
                              <span>{{ personLabel(row.person) }}</span>
                            </span>
                            <span class="deposit-payee__account">{{ block.accountName }}</span>
                          </strong><br>
                          <ng-container *ngFor="let part of depositAmounts(row); let last = last">{{ part.label }} {{ part.amount | currency:'JPY':'symbol':'1.0-0' }}<ng-container *ngIf="!last"><br></ng-container></ng-container>
                        </span>
                        <strong style="align-self:end;font-family:var(--font-family-data);white-space:nowrap;">入金額 {{ row.requiredAmount | currency:'JPY':'symbol':'1.0-0' }}</strong>
                      </div>
                    </ng-container>
                    <ng-template #noHistoryDeposit>入金なし</ng-template>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <div class="payment-history-pagination" *ngIf="paymentHistoryAllRows().length > paymentHistoryPageSize">
            <span>{{ paymentHistoryRangeLabel() }}</span>
            <div>
              <button type="button" (click)="moveHistoryPage(-1)" [disabled]="!canMoveHistoryPage(-1)">前へ</button>
              <button type="button" (click)="moveHistoryPage(1)" [disabled]="!canMoveHistoryPage(1)">次へ</button>
            </div>
          </div>
        </section>
      </section>

      @if (held(); as current) {
        <div class="confirm-backdrop" data-dialog-layer>
          <div class="confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="confirm-heading" aria-describedby="confirm-body">
            <h2 id="confirm-heading">未保存の仕分けがあります</h2>
            <p id="confirm-body">
              {{ current.kind === 'leave' ? 'この画面を離れる前に' : '別の支払いへ移る前に' }}、この支払いの仕分け変更をどうしますか？
            </p>
            <div class="confirm-actions">
              <button type="button" class="confirm-primary" (click)="saveHeld()">保存</button>
              <button type="button" (click)="discardHeld()">破棄</button>
              <button #confirmCancel type="button" (click)="cancelHeld()">キャンセル</button>
            </div>
          </div>
        </div>
      }
    </main>
  `,
  styles: [`
    :host {
      display: block;
    }

    .prototype-shell {
      padding: 32px 20px 56px;
      color: var(--ink-strong);
    }

    .overview-hero,
    .flow-shell {
      max-width: 1360px;
      margin: 0 auto;
    }

    .overview-hero {
      margin-bottom: 24px;
    }

    .eyebrow {
      margin: 0 0 8px;
      color: var(--ink-muted);
      font-size: 0.72rem;
      font-weight: var(--font-weight-semibold);
      letter-spacing: var(--tracking-eyebrow);
    }

    h1,
    h2,
    h3 {
      margin: 0;
      color: var(--ink-strong);
      font-family: var(--font-family-display);
      letter-spacing: 0;
    }

    h1 {
      max-width: 12em;
      font-size: clamp(2rem, 4vw, 3.2rem);
      line-height: 1.05;
    }

    h2 {
      font-size: 1.28rem;
    }

    h3 {
      font-size: 0.96rem;
    }

    .lead {
      margin: 12px 0 0;
      max-width: 66ch;
      color: var(--ink-muted);
      line-height: 1.7;
    }

    .flow-shell {
      border-radius: 22px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
      box-shadow: 0 18px 50px var(--color-shadow);
      backdrop-filter: blur(16px);
      padding: 24px;
    }

    .master-detail {
      display: grid;
      gap: 20px;
    }

    .master-detail--split {
      align-items: start;
      gap: 0;
    }

    .master-detail__separator {
      justify-self: center;
    }

    .master-detail__placeholder {
      margin: 0;
      padding: 24px;
      color: var(--ink-muted);
    }

    .status-pill {
      border-radius: 999px;
      padding: 4px 8px;
      background: var(--color-surface-container);
      color: var(--text);
      font-size: 0.72rem;
      font-weight: var(--font-weight-semibold);
      white-space: nowrap;
    }

    .status-pill--done {
      background: var(--color-surface-container);
      color: var(--color-success);
    }

    .status-pill--soon,
    .status-pill--countdown {
      background: var(--color-surface-container);
      color: var(--color-warning);
    }

    .status-pill--overdue {
      background: var(--color-surface-container);
      color: var(--color-error);
    }

    .status-pill--muted {
      background: var(--color-surface-container);
      color: var(--ink-muted);
    }

    .person-chip {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 5px 11px;
      border-radius: 999px;
      background: transparent;
      color: var(--color-personal-a);
      font-weight: var(--font-weight-semibold);
      white-space: nowrap;
    }

    .person-chip--partner {
      background: transparent;
      color: var(--color-personal-b);
    }

    .person-chip--compact {
      padding: 4px 9px;
      gap: 7px;
      font-size: 0.78rem;
    }

    .person-chip__avatar {
      width: 22px;
      height: 22px;
      flex: 0 0 auto;
      object-fit: cover;
      border-radius: 6px;
      background: transparent;
    }

    .person-chip--compact .person-chip__avatar {
      width: 18px;
      height: 18px;
      border-radius: 5px;
    }


    .payment-history {
      display: grid;
      gap: 14px;
      margin-top: 28px;
      border-top: 1px solid var(--color-outline-variant);
      padding-top: 22px;
    }

    .payment-history-head {
      display: flex;
      justify-content: space-between;
      gap: 12px;
      align-items: end;
    }

    .payment-history-head > span {
      color: var(--ink-muted);
      font-size: 0.78rem;
      font-weight: var(--font-weight-semibold);
    }

    .payment-history-table-wrap {
      overflow-x: auto;
    }

    .payment-history-table {
      width: 100%;
      min-width: 860px;
      border-collapse: collapse;
      font-size: 0.86rem;
    }

    .payment-history-table th,
    .payment-history-table td {
      border-top: 1px solid var(--color-outline-variant);
      padding: 11px 10px;
      text-align: left;
      vertical-align: top;
    }

    .payment-history-table th {
      color: var(--ink-muted);
      font-size: 0.72rem;
      font-weight: var(--font-weight-semibold);
      letter-spacing: 0.04em;
    }

    .sort-header {
      display: inline-flex;
      gap: 5px;
      align-items: center;
      border: 0;
      background: transparent;
      color: inherit;
      cursor: pointer;
      padding: 0;
      font: inherit;
      letter-spacing: inherit;
      text-align: left;
      white-space: nowrap;
    }

    .sort-header span {
      min-width: 1em;
      color: var(--text);
      font-size: 0.7rem;
    }

    .sort-header:hover {
      color: var(--color-primary);
      text-decoration: underline;
    }

    .payment-history-table td:nth-child(1),
    .payment-history-table td:nth-child(4) {
      font-family: var(--font-family-data);
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }


    .deposit-payee {
      display: inline-flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 2px 8px;
      word-break: keep-all;
    }

    .payment-history-row--completed {
      color: var(--ink-muted);
      background: var(--color-surface-container);
    }

    .payment-history-pagination {
      display: flex;
      justify-content: space-between;
      gap: 12px;
      align-items: center;
      color: var(--ink-muted);
      font-size: 0.82rem;
      font-weight: var(--font-weight-semibold);
    }

    .payment-history-pagination div {
      display: inline-flex;
      gap: 8px;
    }

    .payment-history-pagination button {
      border: 1px solid var(--color-outline-variant);
      border-radius: 999px;
      background: var(--color-surface);
      color: var(--text);
      cursor: pointer;
      padding: 7px 12px;
      font-weight: var(--font-weight-semibold);
    }

    .payment-history-pagination button:disabled {
      cursor: default;
      opacity: 0.42;
    }



    .payment-history {
      margin-top: 28px;
    }

    .confirm-backdrop {
      position: fixed;
      inset: 0;
      z-index: 50;
      display: grid;
      place-items: center;
      padding: 16px;
      background: var(--color-scrim);
    }

    .confirm-dialog {
      display: grid;
      gap: 14px;
      width: min(440px, 100%);
      padding: 22px;
      border: 1px solid var(--border);
      border-radius: 16px;
      background: var(--surface-3);
      color: var(--text);
    }

    .confirm-dialog p {
      margin: 0;
      color: var(--ink-muted);
      line-height: 1.6;
    }

    .confirm-actions {
      display: flex;
      flex-wrap: wrap;
      justify-content: flex-end;
      gap: 8px;
    }

    .confirm-actions button {
      padding: 8px 16px;
      border: 1px solid var(--action-neutral-border);
      border-radius: 999px;
      background: var(--action-neutral-fill);
      color: var(--action-neutral-text);
      font: inherit;
      font-weight: var(--font-weight-semibold);
      cursor: pointer;
    }

    .confirm-actions .confirm-primary {
      background: var(--action-neutral-fill-strong);
      border-color: var(--focus-ring);
    }

    .confirm-actions button:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }

    @media (max-width: 720px) {
      .prototype-shell,
      .flow-shell {
        padding-inline: 14px;
      }

      .flow-shell {
        padding-block: 20px;
      }
    }
  `],
})
export class DashboardHomeComponent implements AfterViewInit, OnDestroy {
  protected readonly hasBilledRows = hasBilledRows;
  protected readonly auth = inject(AuthService);
  protected readonly dashboard = inject(DashboardService);
  protected readonly profile = inject(UserProfileService);
  private readonly display = inject(GroupDisplaySettingsService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);

  protected readonly today = toDateKey();
  protected readonly isWide = signal(this.matchesSplitWidth());
  private readonly requestedId = signal<string | null>(this.route.snapshot.queryParamMap.get('payment'));
  protected readonly held = signal<HeldAction | null>(null);
  private queuedSelection: SelectionRequest | null = null;
  private leaveTurnedAway = false;
  private destroyed = false;
  private readonly confirmCancel = viewChild<ElementRef<HTMLButtonElement>>('confirmCancel');
  private focusBeforeDialog: HTMLElement | null = null;

  protected readonly blocks = computed<PaymentFlowBlock[]>(() => {
    const schedule = this.dashboard.getPaymentSchedule();
    return schedule ? this.toPaymentFlowBlocks(schedule.months) : [];
  });
  protected readonly selectedId = computed<string | null>(() => {
    const requested = this.requestedId();
    const blocks = this.blocks();
    if (requested !== null && (blocks.length === 0 || blocks.some((block) => block.id === requested))) {
      return requested;
    }
    return this.isWide() ? nextPayment(blocks, this.today)?.id ?? null : null;
  });
  protected readonly selectedBlock = computed(() => this.blocks().find((block) => block.id === this.selectedId()) ?? null);
  private readonly selectedBlockId = computed(() => this.selectedBlock()?.id ?? null);
  protected readonly showList = computed(() => this.isWide() || this.selectedId() === null);

  protected readonly LEFT_MIN = LEFT_MIN;
  private readonly masterDetail = viewChild<ElementRef<HTMLElement>>('masterDetail');
  private readonly containerWidth = signal(0);
  private readonly chosenLeftWidth = signal<number | null>(readStoredLeftWidth());

  protected readonly leftPaneMax = computed(() => {
    const container = this.containerWidth();
    if (container <= 0) {
      return LEFT_MAX;
    }
    return Math.max(LEFT_MIN, Math.min(LEFT_MAX, container - RIGHT_MIN - SEPARATOR_WIDTH));
  });

  protected readonly leftPaneWidth = computed(() => {
    const container = this.containerWidth();
    const chosen = this.chosenLeftWidth() ?? Math.round((container || 0) * INITIAL_LEFT_RATIO);
    return Math.round(Math.min(this.leftPaneMax(), Math.max(LEFT_MIN, chosen)));
  });

  protected readonly splitColumns = computed(() => (
    this.isWide() && this.selectedBlock()
      ? `${this.leftPaneWidth()}px ${SEPARATOR_WIDTH}px minmax(0, 1fr)`
      : ''
  ));

  private readonly loadedTransactions = signal<LoadedTransactions | null>(null);
  protected readonly selectedTransactions = computed<PaymentFlowTransaction[]>(() => {
    const loaded = this.loadedTransactions();
    return loaded && loaded.paymentId === this.selectedBlockId() ? loaded.rows : [];
  });
  protected readonly detailLoading = signal(false);
  protected readonly detailError = signal<string | null>(null);
  private readonly hasPendingChanges = computed(() => (
    this.dashboard.pendingScopeChangeCount(this.selectedTransactions().map((tx) => tx.sourceRow)) > 0
  ));

  protected readonly historySortKey = signal<PaymentHistorySortKey>('dueDate');
  protected readonly historySortDirection = signal<SortDirection>('desc');
  protected readonly paymentHistoryPage = signal(0);
  protected readonly paymentHistoryPageSize = PAYMENT_HISTORY_PAGE_SIZE;
  protected readonly paymentHistoryAllRows = computed<PaymentFlowBlock[]>(() => this.sortedHistoryRows());
  protected readonly paymentHistoryRows = computed<PaymentFlowBlock[]>(() => this.paginatedHistoryRows());

  private detailRequestIdentity = 0;
  private paneResizeObserver?: ResizeObserver;
  private readonly splitMedia = typeof window !== 'undefined' && window.matchMedia ? window.matchMedia(SPLIT_MEDIA_QUERY) : null;
  private readonly onSplitChange = (event: MediaQueryListEvent) => this.isWide.set(event.matches);

  constructor() {
    this.profile.ensureLoaded();
    effect(() => {
      const user = this.auth.currentUser();
      if (!user) {
        return;
      }
      untracked(() => {
        this.dashboard.initialize();
        this.dashboard.loadPaymentHistory();
      });
    });

    effect(() => {
      const paymentId = this.selectedBlockId();
      untracked(() => this.loadTransactions(paymentId));
    });

    effect(() => {
      const shown = this.selectedId();
      if (shown !== null && shown !== this.requestedId() && this.blocks().length > 0) {
        untracked(() => this.requestedId.set(shown));
      }
    });

    effect(() => {
      const cancel = this.confirmCancel();
      if (cancel) {
        untracked(() => cancel.nativeElement.focus());
      }
    });

    this.splitMedia?.addEventListener('change', this.onSplitChange);

    this.route.queryParamMap.pipe(takeUntilDestroyed(inject(DestroyRef))).subscribe((params) => {
      const paymentId = params.get('payment');
      if (paymentId !== this.requestedId()) {
        this.requestSelection(paymentId, true);
      }
    });
  }

  ngAfterViewInit(): void {
    const element = this.masterDetail()?.nativeElement;
    if (element && typeof ResizeObserver !== 'undefined') {
      this.paneResizeObserver = new ResizeObserver(() => this.containerWidth.set(element.clientWidth));
      this.paneResizeObserver.observe(element);
      this.containerWidth.set(element.clientWidth);
    }
  }

  protected setLeftPaneWidth(width: number): void {
    this.chosenLeftWidth.set(width);
    writeStoredLeftWidth(width);
  }

  protected resetLeftPaneWidth(): void {
    this.chosenLeftWidth.set(null);
    writeStoredLeftWidth(null);
  }

  ngOnDestroy(): void {
    this.destroyed = true;
    this.paneResizeObserver?.disconnect();
    this.splitMedia?.removeEventListener('change', this.onSplitChange);
    if (!this.dashboard.savingScopeChanges()) {
      this.dashboard.discardPendingScopeChanges();
    }
  }

  protected requestSelection(paymentId: string | null, fromUrl = false): void {
    if (paymentId === this.selectedId()) {
      this.applySelection(paymentId, fromUrl);
      return;
    }
    if (this.dashboard.savingScopeChanges()) {
      this.queuedSelection = { paymentId, fromUrl };
      return;
    }
    if (this.hasPendingChanges()) {
      this.openHeld({ kind: 'select', paymentId, fromUrl });
      return;
    }
    this.applySelection(paymentId, fromUrl);
  }

  confirmLeave(): boolean | Promise<boolean> {
    if (this.dashboard.savingScopeChanges()) {
      if (!this.leaveTurnedAway) {
        this.leaveTurnedAway = true;
        return false;
      }
      return true;
    }
    if (!this.hasPendingChanges()) {
      return true;
    }
    return new Promise<boolean>((resolve) => this.openHeld({ kind: 'leave', resolve }));
  }

  @HostListener('window:beforeunload', ['$event'])
  protected beforeUnload(event: BeforeUnloadEvent): void {
    if (this.hasPendingChanges()) {
      event.preventDefault();
    }
  }

  @HostListener('document:keydown.escape')
  protected onEscape(): void {
    if (this.held()) {
      this.cancelHeld();
    }
  }

  protected saveHeld(): void {
    const held = this.closeHeld();
    if (!held) return;
    if (held.kind === 'leave') {
      this.saveScopeChanges(
        () => {
          this.takeQueuedSelection();
          if (this.dashboard.stagedScopeTransactionIds().length > 0) {
            this.openHeld({ kind: 'leave', resolve: held.resolve });
            return;
          }
          held.resolve(true);
        },
        () => held.resolve(false),
      );
      return;
    }
    this.saveScopeChanges(
      () => {
        if (!this.destroyed) this.applySelection(held.paymentId, held.fromUrl);
      },
      () => {
        if (!this.destroyed) this.restoreUrl(held);
      },
    );
  }

  protected discardHeld(): void {
    const held = this.closeHeld();
    if (!held) return;
    this.dashboard.discardPendingScopeChanges();
    if (held.kind === 'leave') {
      held.resolve(true);
      return;
    }
    this.applySelection(held.paymentId, held.fromUrl);
  }

  protected cancelHeld(): void {
    const held = this.closeHeld();
    if (!held) return;
    if (held.kind === 'leave') {
      held.resolve(false);
      return;
    }
    this.restoreUrl(held);
  }

  protected saveScopeChanges(onSaved?: () => void, onFailed?: () => void): void {
    const paymentId = this.selectedBlockId();
    const started = this.dashboard.savePendingScopeChanges(
      this.selectedTransactions().map((tx) => tx.sourceRow),
      () => {
        const unsettled = this.dashboard.stagedScopeTransactionIds().length > 0;
        this.leaveTurnedAway = false;
        this.dashboard.refresh();
        onSaved?.();
        if (this.destroyed) return;
        const queued = this.takeQueuedSelection();
        if (queued) {
          if (unsettled) {
            this.openHeld({ kind: 'select', paymentId: queued.paymentId, fromUrl: queued.fromUrl });
          } else {
            this.applySelection(queued.paymentId, queued.fromUrl);
          }
        }
        if (paymentId !== null && this.selectedBlockId() === paymentId) {
          this.loadTransactions(paymentId, { quiet: true });
        }
      },
      (rowsMoved) => {
        this.leaveTurnedAway = false;
        onFailed?.();
        if (this.destroyed) return;
        const queued = this.takeQueuedSelection();
        if (queued) {
          this.restoreUrl(queued);
        }
        if (rowsMoved && paymentId !== null && this.selectedBlockId() === paymentId) {
          this.loadTransactions(paymentId, { quiet: true });
        }
      },
    );
    if (!started) {
      onFailed?.();
    }
  }

  protected retryDetail(): void {
    if (!this.detailLoading()) {
      this.loadTransactions(this.selectedBlockId());
    }
  }

  protected markPaymentStatus(block: PaymentFlowBlock, status: 'paid' | 'unpaid'): void {
    this.dashboard.updatePaymentStatus(block.id, status);
  }

  private applySelection(paymentId: string | null, fromUrl: boolean): void {
    this.requestedId.set(paymentId);
    if (!fromUrl && this.route.snapshot.queryParamMap.get('payment') !== paymentId) {
      this.navigateTo(paymentId, this.isWide() || paymentId === null);
    }
  }

  private restoreUrl(request: SelectionRequest): void {
    if (request.fromUrl) {
      this.navigateTo(this.requestedId(), true);
    }
  }

  private openHeld(action: HeldAction): void {
    this.focusBeforeDialog = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    this.held.set(action);
  }

  private closeHeld(): HeldAction | null {
    const held = this.held();
    this.held.set(null);
    const previous = this.focusBeforeDialog;
    this.focusBeforeDialog = null;
    if (previous?.isConnected) {
      previous.focus();
    }
    return held;
  }

  private takeQueuedSelection(): SelectionRequest | null {
    const queued = this.queuedSelection;
    this.queuedSelection = null;
    return queued;
  }

  private navigateTo(paymentId: string | null, replaceUrl: boolean): void {
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams: { payment: paymentId },
      queryParamsHandling: 'merge',
      replaceUrl,
    });
  }

  private loadTransactions(paymentId: string | null, options: { quiet?: boolean } = {}): void {
    const requestIdentity = ++this.detailRequestIdentity;
    this.detailError.set(null);
    const block = this.blocks().find((candidate) => candidate.id === paymentId);
    if (!block) {
      this.detailLoading.set(false);
      return;
    }
    if (block.kind === 'rent' || block.transactionCount === 0) {
      this.loadedTransactions.set({ paymentId: block.id, rows: [] });
      this.detailLoading.set(false);
      return;
    }
    if (!options.quiet) {
      this.detailLoading.set(true);
    }
    this.dashboard.loadPaymentTransactions(
      block.id,
      (rows) => {
        if (requestIdentity !== this.detailRequestIdentity || this.selectedBlockId() !== block.id) {
          return;
        }
        this.loadedTransactions.set({ paymentId: block.id, rows: rows.map((row) => this.toPaymentFlowTransaction(row)) });
        this.detailLoading.set(false);
      },
      () => {
        if (requestIdentity !== this.detailRequestIdentity || this.selectedBlockId() !== block.id) {
          return;
        }
        this.detailLoading.set(false);
        this.detailError.set('通信状態を確認して、もう一度お試しください。');
      },
    );
  }

  private matchesSplitWidth(): boolean {
    return typeof window !== 'undefined' && !!window.matchMedia && window.matchMedia(SPLIT_MEDIA_QUERY).matches;
  }

  protected personLabel(person: PaymentPerson): string {
    return this.profile.displayName(person);
  }

  protected personAvatar(person: PaymentPerson): string {
    return this.profile.avatarFor(person);
  }

  protected personSlot(person: PaymentPerson): number {
    return this.profile.slotOf(person);
  }

  protected statusLabel(block: PaymentFlowBlock): string {
    if (block.status === 'completed') return '引き落とし済み';
    if (block.status === 'overdue') return '期限超過';
    if (block.status === 'soon') return 'まもなく';
    if (block.status === 'unconfirmed') return '未確定';
    return '未完了';
  }

  protected depositSummary(block: PaymentFlowBlock): string {
    if (block.depositInstructions.length === 0) {
      return '入金なし';
    }
    return block.depositInstructions
      .map((row) => `${this.personLabel(row.person)} ${this.depositBreakdown(row)} = ${formatYen(row.requiredAmount)}`)
      .join(' / ');
  }

  protected depositAmounts(row: PaymentFlowBlock['depositInstructions'][number]) {
    return depositScopeAmounts(row, this.display.visibleScopes());
  }

  private depositBreakdown(row: PaymentFlowBlock['depositInstructions'][number]): string {
    const parts = depositBreakdownParts(row, this.display.visibleScopes(), formatYen);
    return parts.length > 0 ? parts.join(' + ') : '入金なし';
  }


  protected sortIndicator(key: PaymentHistorySortKey): string {
    if (this.historySortKey() !== key) {
      return '';
    }
    return this.historySortDirection() === 'asc' ? '↑' : '↓';
  }

  protected toggleHistorySort(key: PaymentHistorySortKey): void {
    if (this.historySortKey() === key) {
      this.historySortDirection.update((direction) => direction === 'asc' ? 'desc' : 'asc');
      this.paymentHistoryPage.set(0);
      return;
    }
    this.historySortKey.set(key);
    this.historySortDirection.set(key === 'dueDate' ? 'desc' : 'asc');
    this.paymentHistoryPage.set(0);
  }

  protected canMoveHistoryPage(direction: -1 | 1): boolean {
    const nextPage = this.safeHistoryPage() + direction;
    return nextPage >= 0 && nextPage < this.paymentHistoryTotalPages();
  }

  protected moveHistoryPage(direction: -1 | 1): void {
    if (!this.canMoveHistoryPage(direction)) {
      return;
    }
    this.paymentHistoryPage.set(this.safeHistoryPage() + direction);
  }

  protected paymentHistoryRangeLabel(): string {
    const total = this.paymentHistoryAllRows().length;
    if (total === 0) {
      return '0件';
    }
    const start = this.safeHistoryPage() * PAYMENT_HISTORY_PAGE_SIZE + 1;
    const end = Math.min(start + PAYMENT_HISTORY_PAGE_SIZE - 1, total);
    return `${start}-${end} / ${total}件`;
  }

  private toPaymentFlowBlocks(months: PaymentScheduleResponse['months']): PaymentFlowBlock[] {
    return months.flatMap((month) => month.payments.map((payment) => {
      return {
        id: payment.payment_id,
        kind: payment.kind ?? 'card',
        rentShares: (payment.rent?.shares ?? []).map((share) => ({
          person: share.user_id,
          ratioBp: share.ratio_bp,
          amount: share.amount,
        })),
        cardId: payment.card_id,
        cardName: payment.card_name,
        accountName: payment.account_name,
        dueDate: payment.withdrawal_date,
        status: payment.schedule_status,
        manualStatus: payment.status,
        amount: payment.required_total,
        sharedTotal: payment.shared_total,
        personalTotal: payment.personal_total,
        depositInstructions: payment.deposit_instructions.map((row) => ({
          person: row.person,
          sharedAmount: row.shared_amount,
          personalAmount: row.personal_amount,
          advanceAmount: row.advance_amount ?? 0,
          requiredAmount: row.required_amount,
        })),
        transactionCount: payment.transaction_count,
      };
    }));
  }

  private toPaymentFlowTransaction(row: ScopeTransactionRow): PaymentFlowTransaction {
    return {
      transactionId: row.transactionId,
      usedAt: row.usageDate,
      merchant: row.merchant,
      signedAmount: row.signedAmount,
      category: this.dashboard.formatCategoryLabel(row.category),
      sourceRow: row,
    };
  }

  private buildPaymentHistoryBlocks(): PaymentFlowBlock[] {
    const history = this.dashboard.getPaymentHistory();
    return history ? this.toPaymentFlowBlocks(history.months) : [];
  }

  private sortedHistoryRows(): PaymentFlowBlock[] {
    const key = this.historySortKey();
    const direction = this.historySortDirection();
    return [...this.buildPaymentHistoryBlocks()].sort((a, b) => {
      const comparison = this.compareHistoryRows(a, b, key);
      if (comparison !== 0) {
        return direction === 'asc' ? comparison : -comparison;
      }
      return b.dueDate.localeCompare(a.dueDate) || a.cardName.localeCompare(b.cardName, 'ja');
    });
  }

  private paginatedHistoryRows(): PaymentFlowBlock[] {
    const start = this.safeHistoryPage() * PAYMENT_HISTORY_PAGE_SIZE;
    return this.paymentHistoryAllRows().slice(start, start + PAYMENT_HISTORY_PAGE_SIZE);
  }

  private paymentHistoryTotalPages(): number {
    return Math.max(1, Math.ceil(this.paymentHistoryAllRows().length / PAYMENT_HISTORY_PAGE_SIZE));
  }

  private safeHistoryPage(): number {
    return Math.min(this.paymentHistoryPage(), this.paymentHistoryTotalPages() - 1);
  }

  private compareHistoryRows(a: PaymentFlowBlock, b: PaymentFlowBlock, key: PaymentHistorySortKey): number {
    if (key === 'dueDate') return a.dueDate.localeCompare(b.dueDate);
    if (key === 'cardName') return a.cardName.localeCompare(b.cardName, 'ja');
    if (key === 'status') return this.statusLabel(a).localeCompare(this.statusLabel(b), 'ja');
    if (key === 'amount') return a.amount - b.amount;
    if (key === 'accountName') return a.accountName.localeCompare(b.accountName, 'ja');
    return this.depositSummary(a).localeCompare(this.depositSummary(b), 'ja');
  }

  protected dateSlash(dateKey: string): string {
    return dateKey.replaceAll('-', '/');
  }

  protected weekdayLabel(key: string): string {
    return toWeekdayLabel(key);
  }

  protected weekdayColor(dateKey: string): string | null {
    const weekday = this.weekdayLabel(dateKey);
    if (weekday === '土') return 'var(--color-weekday-saturday)';
    if (weekday === '日') return 'var(--color-weekday-sunday)';
    return null;
  }
}

function readStoredLeftWidth(): number | null {
  try {
    const stored = Number(window.localStorage.getItem(LEFT_WIDTH_KEY));
    return Number.isFinite(stored) && stored > 0 ? stored : null;
  } catch {
    return null;
  }
}

function writeStoredLeftWidth(width: number | null): void {
  try {
    if (width === null) {
      window.localStorage.removeItem(LEFT_WIDTH_KEY);
    } else {
      window.localStorage.setItem(LEFT_WIDTH_KEY, String(width));
    }
  } catch {
  }
}
