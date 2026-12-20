import { NgTemplateOutlet } from '@angular/common';
import { AdvanceLinesComponent } from '../shared/advance-mark';
import { CurrencyPipe } from '@angular/common';
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { Router } from '@angular/router';
import { DashboardService } from '../core/dashboard.service';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { UserProfileService } from '../core/user-profile.service';
import { advanceAmountShown } from '../shared/advance-fold';
import { weekdayLabel } from '../shared/calendar';
import { depositBreakdownParts, scopeSubtotals } from '../shared/scope-amounts';
import { filingIsPossible } from '../shared/scope-control';
import { ScopeFilterComponent, ScopeFilterKey } from '../shared/scope-filter';
import { ScopeSaveBarComponent } from '../shared/scope-save-bar';
import { ScopeToggleComponent } from '../shared/scope-toggle';
import {
  PaymentDepositInstruction,
  PaymentFlowBlock,
  PaymentFlowTransaction,
  PaymentPerson,
} from './dashboard-home-model';
import { formatYen } from '../shared/yen';
import { hasBilledRows } from './payment-status';

@Component({
  selector: 'app-payment-workspace',
  standalone: true,
  imports: [AdvanceLinesComponent, NgTemplateOutlet, CurrencyPipe, ScopeFilterComponent, ScopeSaveBarComponent, ScopeToggleComponent],
  template: `
    <section
      class="payment-workspace"
      data-testid="payment-workspace"
      aria-labelledby="payment-workspace-heading"
      [attr.aria-busy]="loading()"
    >
      @if (compact()) {
        <button type="button" class="workspace-back" (click)="back.emit()">一覧に戻る</button>
      }

      <header class="workspace-header" data-testid="payment-workspace-header">
        <div class="workspace-header__title">
          <h2 id="payment-workspace-heading" class="wrap-name">{{ block().cardName }}</h2>
          <dl class="workspace-facts">
            <div>
              <dt>{{ block().kind === 'rent' ? '振込期日' : '引き落とし日' }}</dt>
              <dd>{{ dateSlash(block().dueDate) }} ({{ weekday(block().dueDate) }})</dd>
            </div>
            <div>
              <dt>請求金額</dt>
              <dd class="figure">{{ hasBilledRows(block()) ? (block().amount | currency:'JPY':'symbol':'1.0-0') : '未確定' }}</dd>
            </div>
            <div>
              <dt>入金先口座</dt>
              <dd class="wrap-name">{{ block().accountName }}</dd>
            </div>
          </dl>
        </div>
        @if (hasBilledRows(block())) {
          <!-- Busy while the write is out, and says so in its own words (#193). -->
          @if (block().manualStatus !== 'paid') {
            <button
              type="button"
              class="status-action"
              [disabled]="statusSaving()"
              [attr.aria-busy]="statusSaving()"
              (click)="markStatus.emit('paid')"
            >{{ statusSaving() ? '保存中…' : (block().kind === 'rent' ? '振込済みにする' : '引き落とし済みにする') }}</button>
          } @else {
            <button
              type="button"
              class="status-action status-action--muted"
              [disabled]="statusSaving()"
              [attr.aria-busy]="statusSaving()"
              (click)="markStatus.emit('unpaid')"
            >{{ statusSaving() ? '保存中…' : '未完了に戻す' }}</button>
          }
        }
      </header>

      <section class="workspace-section" data-testid="deposit-breakdown" aria-labelledby="deposit-breakdown-heading">
        <div class="deposit-head">
          <h3 id="deposit-breakdown-heading">入金内訳</h3>
          <!-- One status for the payment: the schedule carries a single one, so
               a label per person would claim a record that does not exist. -->
          <span
            class="deposit-status"
            data-testid="deposit-status"
            [class.deposit-status--done]="depositState() === 'done'"
            [class.deposit-status--soon]="depositState() === 'soon'"
            [class.deposit-status--overdue]="depositState() === 'overdue'"
          ><span class="deposit-status__mark" aria-hidden="true">{{ depositStateMark() }}</span
          >{{ depositStateLabel() }}</span>
        </div>

        <!-- いくら振り込めばよいかが、まず目に入る額であること (#230 ルール5)。
             専用の色は足さず、大きさ・太さ・桁揃えと Base 色の左線で立たせる。 -->
        <p class="deposit-amount" data-testid="deposit-amount">
          <span class="deposit-amount__label">入金が必要な合計</span>
          <span class="deposit-amount__figure">{{ depositTotal() | currency:'JPY':'symbol':'1.0-0' }}</span>
        </p>

        @if (block().depositInstructions.length > 0) {
          <div class="deposit-table-wrap" data-testid="deposit-table-wrap">
            <table class="deposit-table" [class.deposit-table--rent]="block().kind === 'rent'" data-testid="deposit-table">
              <thead>
                <tr>
                  <th scope="col">ユーザー</th>
                  <th scope="col">金額</th>
                  <th scope="col">内訳</th>
                </tr>
              </thead>
              <tbody>
                @for (row of block().depositInstructions; track row.person) {
                  <tr
                    data-testid="deposit-row"
                    [attr.data-person]="row.person"
                    [attr.data-person-slot]="personSlot(row.person)"
                  >
                    <th scope="row" data-testid="deposit-row-person">
                      <span class="deposit-row__who">
                        <img class="deposit-row__avatar" [src]="personAvatar(row.person)" alt="" />
                        <span class="wrap-name">{{ personLabel(row.person) }}</span>
                      </span>
                    </th>
                    <td class="figure deposit-row__amount" data-testid="deposit-row-amount">
                      {{ row.requiredAmount | currency:'JPY':'symbol':'1.0-0' }}
                    </td>
                    <td class="deposit-row__breakdown" data-testid="deposit-row-breakdown">{{ depositParts(row) }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        } @else {
          <p class="workspace-empty">入金が必要な利用者はいません。</p>
        }

        <!-- Rent is not filed into 共有 / 個人 and has no card rows: its pane ends at who deposits what (#486). -->
        @if (block().kind !== 'rent') {
          <dl class="deposit-subtotals">
            @for (subtotal of subtotals(); track subtotal.key) {
              <div>
                <dt>{{ subtotal.label }}</dt>
                <dd class="figure">{{ subtotal.amount | currency:'JPY':'symbol':'1.0-0' }}</dd>
              </div>
            }
          </dl>
        }
      </section>

      @if (block().kind !== 'rent') {
      <section class="workspace-section usage" data-testid="usage-transactions" aria-labelledby="usage-transactions-heading">
        <h3 id="usage-transactions-heading">{{ usageHeading() }}</h3>
        @if (loading()) {
          <div class="detail-state" aria-live="polite">
            <span class="detail-spinner" aria-hidden="true"></span>
            <strong>明細を読み込んでいます</strong>
            <span>しばらくお待ちください。</span>
          </div>
        } @else if (error()) {
          <div class="detail-state detail-state--error" role="alert">
            <strong>明細を読み込めませんでした</strong>
            <span>{{ error() }}</span>
            <button type="button" (click)="retry.emit()">もう一度試す</button>
          </div>
        } @else if (transactions().length === 0) {
          <div class="detail-state" aria-live="polite">
            <strong>明細はありません</strong>
            <span>この支払いに該当する明細は見つかりませんでした。</span>
          </div>
        } @else {
          <div class="usage-tools">
            <input
              type="search"
              class="usage-search"
              aria-label="利用先で検索"
              placeholder="利用先で検索"
              [value]="query()"
              (input)="query.set($any($event.target).value)"
            />
            <app-scope-filter label="仕分けの絞り込み" [value]="filter()" (valueChange)="chooseFilter($event)" />
            <span class="usage-count">{{ visibleTransactions().length }} / {{ transactions().length }} 件</span>
          </div>

          <ul class="usage-rows">
            @for (tx of visibleTransactions(); track tx.transactionId) {
              <li
                class="transaction-row"
                data-testid="transaction-row"
                [attr.data-transaction-id]="tx.transactionId"
                [attr.data-pending]="isPending(tx) ? 'true' : null"
                [class.transaction-row--pending-scope]="isPending(tx)"
              >
                <div class="transaction-row__main">
                  <span class="transaction-row__date">
                    {{ dateSlash(tx.usedAt.slice(0, 10)) }} ({{ weekday(tx.usedAt.slice(0, 10)) }}) {{ timePart(tx.usedAt) }}
                  </span>
                  <strong class="wrap-name">{{ tx.merchant }}</strong>
                  <small>{{ tx.category }}</small>
                </div>
                <span class="transaction-row__amount figure"><app-advance-lines #breakdown [payer]="tx.sourceRow.advancePayerUserId" [members]="tx.sourceRow.advanceMembers" [list]="true" /> <strong class="advance-parent-amount">{{ amountShown(tx) | currency:'JPY':'symbol':'1.0-0' }}</strong></span>
                <app-scope-toggle class="transaction-row__scope" [row]="tx.sourceRow" [label]="tx.merchant" />
              </li>
              <ng-container [ngTemplateOutlet]="breakdown.rows" />
            } @empty {
              <li class="workspace-empty">条件に合う明細はありません。</li>
            }
          </ul>

          <div class="save-bar">
            <app-scope-save-bar covers="filing" [count]="pendingCount()" [saving]="saving()" label="仕分け変更を保存" (save)="save.emit()" />
          </div>
        }
      </section>
      }
    </section>
  `,
  styles: [`
    :host {
      display: block;
      min-width: 0;
    }

    .payment-workspace {
      display: grid;
      gap: 18px;
      min-width: 0;
    }

    .workspace-back {
      justify-self: start;
      padding: 8px 14px;
      border: 1px solid var(--action-neutral-border);
      border-radius: 999px;
      background: var(--action-neutral-fill);
      color: var(--action-neutral-text);
      font: inherit;
      cursor: pointer;
    }

    .workspace-header {
      display: flex;
      flex-wrap: wrap;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px 18px;
      padding: 16px 18px;
      border: 1px solid var(--border);
      border-radius: 14px;
      background: var(--surface);
    }

    .workspace-header h2 {
      margin: 0 0 10px;
      color: var(--ink-strong);
      font-size: 1.2rem;
    }

    .workspace-facts,
    .deposit-subtotals {
      display: flex;
      flex-wrap: wrap;
      gap: 8px 24px;
      margin: 0;
    }

    .workspace-facts dt,
    .deposit-subtotals dt {
      color: var(--ink-muted);
      font-size: 0.76rem;
    }

    .workspace-facts dd,
    .deposit-subtotals dd {
      margin: 2px 0 0;
      color: var(--text);
      font-weight: var(--font-weight-semibold);
    }

    .figure {
      font-family: var(--font-family-data);
      white-space: nowrap;
    }

    .status-action {
      padding: 8px 14px;
      border: 1px solid var(--action-neutral-border);
      border-radius: 999px;
      background: var(--action-neutral-fill-strong);
      color: var(--action-neutral-text);
      font: inherit;
      font-weight: var(--font-weight-semibold);
      cursor: pointer;
    }

    .status-action--muted {
      background: transparent;
      color: var(--ink-muted);
    }

    .status-action:disabled {
      cursor: progress;
      background: var(--color-surface-container);
    }

    .workspace-section {
      display: grid;
      gap: 10px;
      padding: 16px 18px;
      border: 1px solid var(--border);
      border-radius: 14px;
      background: var(--surface);
    }

    .workspace-section h3 {
      margin: 0;
      color: var(--ink-strong);
      font-size: 1rem;
    }

    .deposit-head {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      justify-content: space-between;
      gap: 8px 14px;
    }

    .deposit-status {
      padding: 2px 10px;
      border-radius: 999px;
      background: var(--attention-surface);
      color: var(--attention-text);
      font-size: 0.78rem;
      font-weight: var(--font-weight-semibold);
      white-space: nowrap;
    }

    .deposit-amount {
      display: grid;
      gap: 4px;
      margin: 0 0 16px;
      padding: 14px 18px;
      border-left: 4px solid var(--color-primary);
      border-radius: 0 14px 14px 0;
      background: var(--color-surface-container);
    }

    .deposit-amount__label {
      color: var(--color-on-surface-variant);
      font-size: 0.78rem;
      font-weight: var(--font-weight-semibold);
    }

    .deposit-amount__figure {
      color: var(--color-on-surface);
      font-family: var(--font-family-data);
      font-size: 2.25rem;
      font-weight: var(--font-weight-bold);
      font-variant-numeric: tabular-nums;
      line-height: 1.1;
    }

    .deposit-status__mark {
      margin-right: 6px;
    }

    .deposit-status--soon {
      color: var(--color-warning);
    }

    .deposit-status--overdue {
      color: var(--color-error);
    }

    .deposit-status--done {
      background: var(--delta-down-surface);
      color: var(--delta-down-text);
    }

    .deposit-table-wrap {
      overflow-x: auto;
    }

    .deposit-table {
      width: 100%;
      min-width: 380px;
      border-collapse: collapse;
      color: var(--text);
    }

    .deposit-table th,
    .deposit-table td {
      padding: 10px 12px 10px 0;
      border-bottom: 1px solid var(--border);
      text-align: left;
      vertical-align: middle;
      white-space: nowrap;
    }

    .deposit-table tbody tr[data-person-slot='0'] {
      background: var(--color-personal-a-container);
      color: var(--color-on-personal-a-container);
    }

    .deposit-table tbody tr[data-person-slot='1'] {
      background: var(--color-personal-b-container);
      color: var(--color-on-personal-b-container);
    }

    .deposit-table thead th {
      color: var(--ink-muted);
      font-size: 0.76rem;
      font-weight: var(--font-weight-semibold);
    }

    .deposit-table tbody th {
      font-weight: var(--font-weight-semibold);
    }

    .deposit-row__who {
      display: flex;
      align-items: center;
      gap: 8px;
    }

    .deposit-row__avatar {
      width: 22px;
      height: 22px;
      flex: 0 0 auto;
      border-radius: 50%;
      object-fit: cover;
    }

    .deposit-row__amount {
      font-size: 1.1rem;
      font-weight: var(--font-weight-semibold);
    }

    .deposit-row__breakdown {
      color: var(--ink-muted);
      font-size: 0.84rem;
    }

    .deposit-table--rent {
      min-width: 0;
    }

    .deposit-table--rent .deposit-row__breakdown {
      white-space: normal;
    }

    .usage-tools {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px 14px;
    }

    .usage-search {
      flex: 1 1 220px;
      min-width: 0;
      padding: 8px 12px;
      border: 1px solid var(--border);
      border-radius: 10px;
      background: var(--surface-2);
      color: var(--text);
      font: inherit;
    }






    .usage-count {
      color: var(--ink-muted);
      font-size: 0.82rem;
    }

    .usage-rows {
      display: grid;
      margin: 0;
      padding: 0;
      list-style: none;
    }

    .transaction-row {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto 9rem;
      align-items: center;
      gap: 12px;
      padding: 10px 8px;
      border-top: 1px solid var(--border);
      color: var(--text);
    }

    .transaction-row__amount { white-space: nowrap; text-align: right; }

    .transaction-row__main {
      display: grid;
      gap: 2px;
      min-width: 0;
    }

    .transaction-row__date,
    .transaction-row__main small {
      color: var(--ink-muted);
      font-size: 0.78rem;
    }





    .save-bar {
      position: sticky;
      bottom: 0;
      z-index: 1;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: flex-end;
      margin: 0 -18px -16px;
      padding: 12px 18px;
      border-top: 1px solid var(--border);
      border-radius: 0 0 14px 14px;
      background: var(--surface-3);
    }





    .usage-search:focus-visible,
    .status-action:focus-visible,
    .workspace-back:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }

    .detail-state {
      display: grid;
      justify-items: start;
      gap: 6px;
      padding: 12px 0;
      color: var(--text);
    }

    .detail-state span {
      color: var(--ink-muted);
    }

    .detail-state--error strong {
      color: var(--danger);
    }

    .detail-state button {
      padding: 6px 12px;
      border: 1px solid var(--action-neutral-border);
      border-radius: 999px;
      background: var(--action-neutral-fill);
      color: var(--action-neutral-text);
      font: inherit;
      cursor: pointer;
    }

    .detail-spinner {
      width: 18px;
      height: 18px;
      border: 2px solid var(--border);
      border-top-color: var(--text);
      border-radius: 50%;
      animation: spin 0.8s linear infinite;
    }

    @keyframes spin {
      to { transform: rotate(360deg); }
    }

    .workspace-empty {
      margin: 0;
      padding: 10px 0;
      color: var(--ink-muted);
    }

    @media (max-width: 959px) {
      .transaction-row {
        grid-template-columns: minmax(0, 1fr) auto;
      }

      .transaction-row__scope {
        grid-column: 1 / -1;
        justify-self: start;
      }
    }
  `],
})
export class PaymentWorkspaceComponent {
  protected amountShown(tx: PaymentFlowTransaction): number {
    return advanceAmountShown(tx.signedAmount, tx.sourceRow.advanceTotal, tx.sourceRow.advanceMembers);
  }

  protected readonly hasBilledRows = hasBilledRows;
  private readonly dashboard = inject(DashboardService);
  private readonly display = inject(GroupDisplaySettingsService);
  private readonly profile = inject(UserProfileService);
  private readonly router = inject(Router);

  constructor() {
    this.profile.ensureLoaded();
  }

  readonly block = input.required<PaymentFlowBlock>();
  readonly transactions = input.required<PaymentFlowTransaction[]>();
  readonly loading = input(false);
  readonly error = input<string | null>(null);
  readonly compact = input(false);
  readonly statusSaving = input(false);

  readonly save = output<void>();
  readonly retry = output<void>();
  readonly back = output<void>();
  readonly markStatus = output<'paid' | 'unpaid'>();

  protected readonly usageHeading = computed(() => (
    filingIsPossible(this.display.writableScopes()) ? '利用明細を確認・仕分け' : '利用明細を確認'
  ));
  protected readonly depositTotal = computed(
    () => this.block().depositInstructions.reduce((total, row) => total + row.requiredAmount, 0),
  );

  protected readonly depositState = computed<'done' | 'overdue' | 'soon' | 'open'>(() => {
    if (this.block().manualStatus === 'paid') {
      return 'done';
    }
    const status = this.block().status;
    return status === 'overdue' ? 'overdue' : status === 'soon' ? 'soon' : 'open';
  });

  protected readonly depositStateLabel = computed(() => ({
    done: '入金済み',
    overdue: '期限超過',
    soon: '期限接近',
    open: '未入金',
  }[this.depositState()]));

  protected readonly depositStateMark = computed(() => ({
    done: '✓',
    overdue: '!',
    soon: '!',
    open: '・',
  }[this.depositState()]));

  protected readonly subtotals = computed(() => scopeSubtotals(this.block(), this.display.visibleScopes()));

  protected readonly chosenFilter = signal<ScopeFilterKey>('all');
  protected readonly filter = computed<ScopeFilterKey>(() => (
    this.display.showShared() ? this.chosenFilter() : 'mine'
  ));
  protected chooseFilter(value: ScopeFilterKey): void {
    if (value === 'all' || value === 'share' || value === 'mine') {
      this.chosenFilter.set(value);
      return;
    }
    void this.router.navigate(['/detail/personal', value]);
  }

  protected readonly query = signal('');
  protected readonly saving = this.dashboard.savingScopeChanges;

  protected readonly visibleTransactions = computed(() => {
    const filter = this.filter();
    const query = this.query().trim().toLowerCase();
    return this.transactions().filter((tx) => (
      (filter === 'all' || (tx.sourceRow.scope === filter && this.isOwnRowOf(tx, filter)))
      && (query === '' || tx.merchant.toLowerCase().includes(query))
    ));
  });

  private isOwnRowOf(tx: PaymentFlowTransaction, filter: ScopeFilterKey): boolean {
    if (filter !== 'mine') {
      return true;
    }
    if (tx.sourceRow.advanceMembers) {
      return true;
    }
    const owner = tx.sourceRow.ownerUserId;
    return !owner || owner === this.display.selfUserId();
  }

  protected readonly pendingCount = computed(() => (
    this.dashboard.pendingScopeChangeCount(this.transactions().map((tx) => tx.sourceRow))
  ));

  protected isPending(tx: PaymentFlowTransaction): boolean {
    return this.dashboard.hasPendingScopeChange(tx.sourceRow);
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

  protected depositParts(row: PaymentDepositInstruction): string {
    if (this.block().kind === 'rent') {
      const share = this.block().rentShares.find((candidate) => candidate.person === row.person);
      return share ? `家賃 ${share.ratioBp / 100}%` : '家賃';
    }
    return depositBreakdownParts(row, this.display.visibleScopes(), formatYen).join(' + ');
  }

  protected dateSlash(dateKey: string): string {
    return dateKey.replaceAll('-', '/');
  }

  protected weekday(dateKey: string): string {
    return weekdayLabel(dateKey);
  }

  protected timePart(value: string): string {
    return value.includes('T') ? value.slice(11, 16) : '';
  }
}
