import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, input, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ReceiptLineItem, ReceiptReading } from '../core/api';

@Component({
  selector: 'app-receipt-review-panel',
  standalone: true,
  imports: [CommonModule, FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="receipt-review-panel" aria-label="レシートの内容を確認">
      <div class="receipt-review-panel__head">
        <div>
          <p class="receipt-review-panel__eyebrow">レシートの読み取り結果</p>
          <h3>{{ reading().merchant || '店名を読み取れませんでした' }}</h3>
          <p class="receipt-review-panel__total">{{ reading().amount | number }}円</p>
        </div>
        <!-- 登録中は押せない。登録は「いま見えている内容を正解にする」操作で、応答が返るまで、
             見えている内容を変えさせない (#446)。 -->
        <button type="button" class="receipt-review-panel__close" (click)="dismiss.emit()"
                [disabled]="registering() || uploading()" aria-label="レシートの確認をやめる">✕</button>
      </div>
      <p class="receipt-review-panel__lead">
        商品ごとに費目を直せます。1枚の中で費目が混ざってかまいません。
        確信度の低い行には印を付けています。
      </p>
      <ul class="receipt-line-items">
        @for (line of reading().line_items; track line.line_number) {
          <li class="receipt-line-item" [attr.data-receipt-line]="line.line_number"
              [attr.data-needs-attention]="needsAttention(line)">
            <span class="receipt-line-item__name">{{ line.name || '（商品名を読み取れませんでした）' }}</span>
            <span class="receipt-line-item__amount">{{ line.amount | number }}円</span>
            <select class="transaction-input receipt-line-item__category"
                    [attr.aria-label]="line.name + 'の費目'"
                    [disabled]="registering() || uploading()"
                    [ngModel]="stagedCategory(line)"
                    (ngModelChange)="categoryChange.emit({ line, category: $event })">
              @for (category of categoryOptions(); track category.key) {
                <option [value]="category.key">{{ category.label }}</option>
              }
            </select>
          </li>
        }
      </ul>
      <div class="receipt-review-panel__submit">
        <p>
          {{ editedCount() }}件の費目を直しました。
          登録するとこの内容が正解データになります。
        </p>
        <button type="button" class="register-transaction-button"
                [disabled]="registering() || uploading()" (click)="register.emit()">
          {{ registering() ? refreshingLabel() : 'この内容で登録' }}
        </button>
      </div>
    </section>
  `,
  styles: [`
    .receipt-review-panel {
      margin: 0.75rem 0 1.25rem;
      padding: 1rem 1.25rem;
      background: var(--color-surface);
      border: 1px solid var(--color-outline-variant);
      border-radius: 12px;
    }

    .receipt-review-panel__head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 1rem;
    }

    .receipt-review-panel__eyebrow,
    .receipt-review-panel__lead,
    .receipt-review-panel__submit p {
      margin: 0;
      color: var(--ink-muted);
      font-size: 0.8rem;
    }

    .receipt-review-panel__lead {
      margin: 0.5rem 0 0.75rem;
    }

    .receipt-review-panel__total {
      margin: 0.2rem 0 0;
      font-weight: var(--font-weight-semibold);
    }

    .receipt-review-panel__close {
      background: none;
      border: none;
      cursor: pointer;
    }

    .receipt-review-panel__close:disabled,
    .receipt-line-item__category:disabled {
      opacity: 0.45;
      cursor: not-allowed;
    }

    .receipt-line-items {
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      gap: 0.4rem;
    }

    .receipt-line-item {
      display: grid;
      grid-template-columns: 1fr auto minmax(9rem, auto);
      align-items: center;
      gap: 0.75rem;
      padding: 0.45rem 0.6rem;
      border-radius: 8px;
      background: var(--surface-2);
    }

    .receipt-line-item[data-needs-attention='true'] {
      border-left: 3px solid var(--color-warning);
    }

    .receipt-line-item__amount {
      font-variant-numeric: tabular-nums;
      color: var(--ink-muted);
    }

    .receipt-review-panel__submit {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
      margin-top: 1rem;
    }

    .receipt-review-panel__submit .register-transaction-button {
      white-space: nowrap;
      flex: none;
    }

    @media (max-width: 640px) {
      .receipt-line-item {
        grid-template-columns: 1fr auto;
      }

      .receipt-line-item__category {
        grid-column: 1 / -1;
      }

      .receipt-review-panel__submit {
        flex-direction: column;
        align-items: stretch;
        gap: 0.75rem;
      }

      .receipt-review-panel__submit .register-transaction-button {
        width: 100%;
      }
    }
  `],
})
export class ReceiptReviewPanelComponent {
  readonly reading = input.required<ReceiptReading>();
  readonly categoryOptions = input.required<ReadonlyArray<{ key: string; label: string }>>();
  readonly edits = input.required<Record<number, string>>();
  readonly registering = input(false);
  readonly uploading = input(false);
  readonly refreshingLabel = input('更新中');

  readonly categoryChange = output<{ line: ReceiptLineItem; category: string }>();
  readonly register = output<void>();
  readonly dismiss = output<void>();

  protected stagedCategory(line: ReceiptLineItem): string {
    return this.edits()[line.line_number] ?? (line.category ?? 'uncategorized');
  }

  protected editedCount(): number {
    return Object.keys(this.edits()).length;
  }

  protected needsAttention(line: ReceiptLineItem): boolean {
    return (line.ai_confidence ?? 0) < 0.75;
  }
}
