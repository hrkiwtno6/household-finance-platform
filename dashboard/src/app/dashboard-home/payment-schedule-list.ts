import { CurrencyPipe } from '@angular/common';
import { Component, computed, input, output } from '@angular/core';
import { weekdayLabel } from '../shared/calendar';
import { PaymentFlowBlock } from './dashboard-home-model';
import { groupPayments } from './payment-groups';
import { hasBilledRows } from './payment-status';

function daysBetween(from: string, to: string): number {
  const fromDate = new Date(`${from}T00:00:00`);
  const toDate = new Date(`${to}T00:00:00`);
  return Math.round((toDate.getTime() - fromDate.getTime()) / 86_400_000);
}

@Component({
  selector: 'app-payment-schedule-list',
  standalone: true,
  imports: [CurrencyPipe],
  template: `
    <section class="payment-list" data-testid="payment-list" aria-labelledby="payment-list-heading">
      <h2 id="payment-list-heading">支払い予定一覧</h2>
      @for (group of groups(); track group.key) {
        <h3 class="payment-group-heading" [class.payment-group-heading--overdue]="group.key === 'overdue'">{{ group.label }}</h3>
        <ul class="payment-group">
          @for (block of group.blocks; track block.id) {
            <li>
              <button
                type="button"
                class="payment-row"
                data-testid="payment-row"
                [attr.data-payment-id]="block.id"
                [attr.aria-current]="block.id === selectedId() ? 'true' : null"
                (click)="selectPayment.emit(block.id)"
              >
                <span class="payment-row__date">
                  <time [attr.datetime]="block.dueDate">{{ monthDay(block.dueDate) }}</time>
                  <span class="payment-row__weekday">({{ weekday(block.dueDate) }})</span>
                </span>
                <strong class="payment-row__card wrap-name" data-testid="payment-row-card">{{ block.cardName }}</strong>
                <strong class="payment-row__amount" data-testid="payment-row-amount">
                  {{ hasBilledRows(block) ? (block.amount | currency:'JPY':'symbol':'1.0-0') : '未確定' }}
                </strong>
                <span class="payment-row__account wrap-name">{{ block.accountName }}</span>
                <span class="payment-row__status">
                  <span
                    class="payment-row__pill"
                    [class.payment-row__pill--overdue]="group.key === 'overdue'"
                    [class.payment-row__pill--done]="group.key === 'paid'"
                  >{{ statusLabel(block, group.key) }}</span>
                  @if (countdown(block); as label) {
                    <span class="payment-row__countdown">{{ label }}</span>
                  }
                </span>
              </button>
            </li>
          }
        </ul>
      } @empty {
        <p class="payment-list__empty">表示できる支払い予定はありません。</p>
      }
    </section>
  `,
  styles: [`
    :host {
      display: block;
      min-width: 0;
    }

    .payment-list h2 {
      margin: 0 0 12px;
      color: var(--ink-strong);
      font-size: 1.1rem;
    }

    .payment-group-heading {
      margin: 18px 0 8px;
      color: var(--ink-muted);
      font-size: 0.78rem;
      font-weight: var(--font-weight-semibold);
      letter-spacing: var(--tracking-eyebrow);
    }

    .payment-group-heading--overdue {
      color: var(--danger);
    }

    .payment-group {
      display: grid;
      gap: 6px;
      margin: 0;
      padding: 0;
      list-style: none;
    }

    .payment-row {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      grid-template-areas:
        "date status"
        "card card"
        "account amount";
      gap: 4px 12px;
      width: 100%;
      padding: 12px 14px;
      border: 1px solid var(--border);
      border-radius: 12px;
      background: var(--surface);
      color: var(--text);
      font: inherit;
      text-align: left;
      cursor: pointer;
    }

    .payment-row:active {
      background: rgba(var(--color-primary-rgb), var(--state-pressed-opacity));
    }

    .payment-row:hover {
      border-color: var(--control-hover-border);
      background: var(--control-hover-surface);
    }

    .payment-row:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }

    .payment-row[aria-current="true"] {
      border-color: var(--focus-ring);
      background: var(--surface-3);
      box-shadow: inset 3px 0 0 var(--focus-ring);
    }

    .payment-row__date {
      grid-area: date;
      font-weight: var(--font-weight-semibold);
    }

    .payment-row__weekday {
      margin-left: 4px;
      color: var(--ink-muted);
      font-weight: var(--font-weight-regular);
    }

    .payment-row__card {
      grid-area: card;
      min-width: 0;
    }

    .payment-row__account {
      grid-area: account;
      min-width: 0;
      color: var(--ink-muted);
      font-size: 0.84rem;
    }

    .payment-row__amount {
      grid-area: amount;
      justify-self: end;
      font-family: var(--font-family-data);
      white-space: nowrap;
    }

    .payment-row__status {
      grid-area: status;
      justify-self: end;
      display: inline-flex;
      gap: 6px;
      align-items: center;
    }

    .payment-row__countdown {
      color: var(--attention-text);
      font-size: 0.74rem;
      white-space: nowrap;
    }

    .payment-row__pill {
      padding: 2px 8px;
      border-radius: 999px;
      background: var(--control-hover-surface);
      color: var(--ink-muted);
      font-size: 0.74rem;
      white-space: nowrap;
    }

    .payment-row__pill--overdue {
      background: var(--delta-up-surface);
      color: var(--delta-up-text);
    }

    .payment-row__pill--done {
      background: var(--delta-down-surface);
      color: var(--delta-down-text);
    }

    .payment-list__empty {
      color: var(--ink-muted);
    }
  `],
})
export class PaymentScheduleListComponent {
  protected readonly hasBilledRows = hasBilledRows;
  readonly blocks = input.required<PaymentFlowBlock[]>();
  readonly today = input.required<string>();
  readonly selectedId = input<string | null>(null);
  readonly selectPayment = output<string>();

  protected readonly groups = computed(() => groupPayments(this.blocks(), this.today()));

  protected monthDay(dateKey: string): string {
    const [, month, day] = dateKey.split('-').map(Number);
    return `${month}/${day}`;
  }

  protected weekday(dateKey: string): string {
    return weekdayLabel(dateKey);
  }

  protected statusLabel(block: PaymentFlowBlock, group: string): string {
    if (group === 'paid') return '完了';
    if (group === 'overdue') return '期限超過';
    if (!hasBilledRows(block)) return '未確定';
    return '未完了';
  }

  protected countdown(block: PaymentFlowBlock): string | null {
    if (block.manualStatus === 'paid' || !hasBilledRows(block)) {
      return null;
    }
    const days = daysBetween(this.today(), block.dueDate);
    if (days === 0) return '今日';
    return days > 0 ? `あと${days}日` : `${-days}日超過`;
  }
}
