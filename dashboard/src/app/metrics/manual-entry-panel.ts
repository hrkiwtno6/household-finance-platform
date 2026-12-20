import { ChangeDetectionStrategy, Component, ElementRef, afterNextRender, computed, inject, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { CardOptionsService } from '../core/card-options.service';
import { DashboardService } from '../core/dashboard.service';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { UserProfileService } from '../core/user-profile.service';
import { householdMembers } from '../shared/household-members';
import { MAX_MERCHANT_LENGTH } from '../shared/merchant-name';
import { ScopeChoiceComponent } from '../shared/scope-choice';
import { filingIsPossible } from '../shared/scope-control';
import { SegmentedChoiceComponent, SegmentedOption } from '../shared/segmented-choice';
import { UI_COPY } from '../shared/ui-copy';
import { UiButtonComponent } from '../shared/ui-button';
import { ManualEntryDraft } from './manual-entry-draft';
import { MAX_TRANSACTION_AMOUNT, entrySummary } from './manual-entry-rules';

type EntryMethod = 'normal' | 'advance';

@Component({
  selector: 'app-manual-entry-panel',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [FormsModule, RouterLink, ScopeChoiceComponent, SegmentedChoiceComponent, UiButtonComponent],
  template: `
    <section #root class="manual-entry trend-create-panel" aria-labelledby="manual-entry-title" tabindex="-1">
      <header class="manual-entry__head">
        <h3 id="manual-entry-title">手入力で追加</h3>
        <!-- 閉じても入力は残る（捨てるのは下の「キャンセル」）。幅で名前が変わる:
             並んでいるときは閉じるもの、専用画面のときは戻るもの。 -->
        <a appUiButton class="manual-entry__close" routerLink=".." queryParamsHandling="preserve">
          <span class="manual-entry__close-screen"><span aria-hidden="true">← </span>利用明細に戻る</span>
          <span class="manual-entry__close-panel">閉じる</span>
        </a>
      </header>

      <div class="manual-entry__body">
        <div class="manual-entry__field">
          <span class="manual-entry__label">登録方法</span>
          <app-segmented-choice
            label="登録方法"
            [options]="methods"
            [value]="entry().advance ? 'advance' : 'normal'"
            (choose)="draft.setAdvance($event === 'advance')"
          />
        </div>

        @if (entry().advance) {
          <label class="manual-entry__field">
            <span class="manual-entry__label">立て替えた人</span>
            <select class="transaction-input" aria-label="立て替えた人" [ngModel]="entry().payerUserId" (ngModelChange)="draft.setPayer($event)">
              @for (member of members(); track member.userId) {
                <option [value]="member.userId">{{ member.label }}</option>
              }
            </select>
            <small>個人明細として登録し、共有の利用額には加算しません。</small>
          </label>
        } @else if (canChooseScope()) {
          <!-- 置ける先が 1 つの世帯には、見出しごと出さない。選ぶものの無い欄になる。 -->
          <div class="manual-entry__field">
            <span class="manual-entry__label">利用区分</span>
            <app-scope-choice
              class="trend-create-scope"
              layout="field"
              label="新規明細の利用区分"
              [value]="entry().scope"
              (choose)="draft.chooseScope($event)"
            />
          </div>
        }

        <label class="manual-entry__field">
          <span class="manual-entry__label">利用日時</span>
          <span class="manual-entry__date">
            <input
              class="transaction-input"
              type="datetime-local"
              aria-label="新規明細の利用日時"
              [ngModel]="entry().usageDate"
              (ngModelChange)="draft.setUsageDate($event)"
            />
            <button type="button" appUiButton (click)="draft.setCurrentTime()">現在時刻</button>
          </span>
        </label>

        <label class="manual-entry__field">
          <span class="manual-entry__label">
            利用先
            @if (draft.merchantError(); as message) {
              <span id="manual-entry-merchant-error" class="trend-create-error">{{ message }}</span>
            }
          </span>
          <input
            class="transaction-input"
            [class.transaction-input--invalid]="!!draft.merchantError()"
            type="text"
            [attr.maxlength]="merchantInputLimit"
            aria-label="新規明細の利用先"
            [attr.aria-invalid]="draft.merchantError() ? 'true' : null"
            [attr.aria-describedby]="draft.merchantError() ? 'manual-entry-merchant-error manual-entry-merchant-help' : 'manual-entry-merchant-help'"
            [ngModel]="entry().merchant"
            (ngModelChange)="draft.setField('merchant', $event)"
            (blur)="draft.touch('merchant')"
          />
          <small id="manual-entry-merchant-help">1〜{{ maxMerchantLength }}文字・制御文字は入力不可</small>
        </label>

        <label class="manual-entry__field">
          <span class="manual-entry__label">
            金額
            @if (draft.amountError(); as message) {
              <span id="manual-entry-amount-error" class="trend-create-error">{{ message }}</span>
            }
          </span>
          <input
            class="transaction-input transaction-input--amount"
            [class.transaction-input--invalid]="!!draft.amountError()"
            type="number"
            inputmode="numeric"
            min="1"
            [max]="maxAmount"
            step="1"
            aria-label="新規明細の金額"
            [attr.aria-invalid]="draft.amountError() ? 'true' : null"
            [attr.aria-describedby]="draft.amountError() ? 'manual-entry-amount-error manual-entry-amount-help' : 'manual-entry-amount-help'"
            [ngModel]="entry().amount"
            (ngModelChange)="draft.setAmount($event)"
            (blur)="draft.touch('amount')"
          />
          <small id="manual-entry-amount-help">1〜{{ maxAmountLabel }}の整数</small>
        </label>

        <div class="manual-entry__pair">
          <label class="manual-entry__field">
            <span class="manual-entry__label">カテゴリ</span>
            <select class="transaction-input" aria-label="新規明細のカテゴリ" [ngModel]="entry().category" (ngModelChange)="draft.setField('category', $event)">
              @for (category of categories(); track category.key) {
                <option [value]="category.key">{{ category.label }}</option>
              }
            </select>
          </label>
          <!-- 世帯の持つカードだけ（#512）。選ぶものが無ければ選択にしない。 -->
          @if (cards.options(); as offered) {
            @if (offered.length > 1) {
              <label class="manual-entry__field">
                <span class="manual-entry__label">カード</span>
                <select class="transaction-input" aria-label="新規明細のカード" [ngModel]="entry().cardId" (ngModelChange)="draft.setField('cardId', $event)">
                  @for (card of offered; track card.card_id) {
                    <option [value]="card.card_id">{{ card.label }}</option>
                  }
                </select>
              </label>
            } @else {
              <div class="manual-entry__field">
                <span class="manual-entry__label">カード</span>
                <p class="manual-entry__card">{{ offered.length === 1 ? offered[0].label : '登録できるカードがありません。' }}</p>
              </div>
            }
          } @else {
            <div class="manual-entry__field">
              <span class="manual-entry__label">カード</span>
              @if (cards.failed()) {
                <p class="manual-entry__card manual-entry__card--error" role="alert">カードの一覧を読み込めませんでした。</p>
              } @else {
                <p class="manual-entry__card">読み込み中…</p>
              }
            </div>
          }
        </div>
      </div>

      <footer class="manual-entry__footer">
        <!-- 置いたままにして中身だけ変える。あとから差し込んだ領域は読み上げられないことがある。 -->
        <p
          class="manual-entry__message"
          [class.manual-entry__message--error]="draft.outcome()?.failed"
          [attr.role]="draft.outcome()?.failed ? 'alert' : 'status'"
        >{{ draft.outcome()?.text }}</p>
        <p class="manual-entry__summary">{{ summary() }}</p>
        <div class="manual-entry__actions">
          <button type="button" appUiButton (click)="cancel()">キャンセル</button>
          <button type="button" appUiButton="primary" class="manual-entry__submit" [disabled]="draft.sending() || !draft.cardsReady()" (click)="draft.register()">
            {{ draft.sending() ? '登録中…' : '登録する' }}
          </button>
        </div>
      </footer>
    </section>
  `,
  styles: [`
    :host {
      display: block;
      min-width: 0;
    }

    .manual-entry {
      box-sizing: border-box;
      display: flex;
      flex-direction: column;
      min-width: 0;
      border-radius: 22px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
    }

    .manual-entry:focus {
      outline: none;
    }

    .manual-entry:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }

    .manual-entry__head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 14px 18px 0;
    }

    .manual-entry__head h3 {
      margin: 0;
      font-size: 1.05rem;
      line-height: 1.2;
      color: var(--text);
    }

    .manual-entry__close {
      flex: 0 0 auto;
    }

    .manual-entry__close-screen {
      display: none;
    }

    .manual-entry__body {
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 14px;
      min-width: 0;
      padding: 14px 18px 16px;
    }

    .manual-entry__field {
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 6px;
      min-width: 0;
    }

    .manual-entry__label {
      min-height: 1.25rem;
      color: var(--ink-muted);
      font-size: 0.78rem;
      font-weight: var(--font-weight-semibold);
    }

    .manual-entry__field small {
      color: var(--ink-muted);
      font-size: 0.72rem;
    }

    .manual-entry .transaction-input {
      min-width: 0;
      min-height: 44px;
    }

    .manual-entry__date {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 8px;
    }

    .manual-entry__card {
      display: flex;
      align-items: center;
      min-height: 44px;
      margin: 0;
      color: var(--text);
      font-size: 0.9rem;
    }

    .manual-entry__card--error {
      color: var(--color-error);
      font-weight: var(--font-weight-semibold);
    }

    .manual-entry__pair {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 12px;
    }

    .trend-create-error {
      margin-left: 8px;
      color: var(--color-error);
      font-weight: var(--font-weight-semibold);
    }

    .transaction-input--invalid {
      border-color: var(--color-error);
      box-shadow: inset 0 0 0 1px var(--color-error);
    }

    .manual-entry__footer {
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 10px;
      padding: 12px 18px 16px;
      border-top: 1px solid var(--color-outline-variant);
      border-radius: 0 0 22px 22px;
      background: var(--color-surface);
    }

    .manual-entry__message {
      margin: 0;
      color: var(--text);
      font-size: 0.86rem;
      font-weight: var(--font-weight-semibold);
    }

    .manual-entry__message:empty {
      display: none;
    }

    .manual-entry__message--error {
      color: var(--color-error);
    }

    .manual-entry__summary {
      margin: 0;
      color: var(--ink-muted);
      font-size: 0.82rem;
    }

    .manual-entry__actions {
      display: grid;
      grid-template-columns: auto minmax(0, 1fr);
      gap: 10px;
    }

    @media (min-width: 1180px) {
      :host {
        position: sticky;
        top: 88px;
      }

      .manual-entry {
        max-height: calc(100vh - 104px);
      }

      .manual-entry__body {
        overflow-y: auto;
      }
    }

    @media (max-width: 1179px) {
      :host {
        max-width: 560px;
        margin-inline: auto;
      }

      .manual-entry__head {
        flex-direction: column-reverse;
        align-items: flex-start;
      }

      .manual-entry__close-screen {
        display: inline;
      }

      .manual-entry__close-panel {
        display: none;
      }
    }

    @media (max-width: 640px) {
      .trend-create-error {
        display: block;
        margin: 3px 0 0;
      }

      .manual-entry__date {
        grid-template-columns: minmax(0, 1fr);
      }
    }
  `],
})
export class ManualEntryPanelComponent {
  protected readonly draft = inject(ManualEntryDraft);
  protected readonly cards = inject(CardOptionsService);
  private readonly dashboard = inject(DashboardService);
  private readonly display = inject(GroupDisplaySettingsService);
  private readonly profile = inject(UserProfileService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  private readonly root = viewChild.required<ElementRef<HTMLElement>>('root');

  protected readonly entry = this.draft.entry;
  protected readonly maxAmount = MAX_TRANSACTION_AMOUNT;
  protected readonly maxAmountLabel = MAX_TRANSACTION_AMOUNT.toLocaleString('ja-JP');
  protected readonly maxMerchantLength = MAX_MERCHANT_LENGTH;
  protected readonly merchantInputLimit = MAX_MERCHANT_LENGTH * 2 + 1;
  protected readonly methods: readonly SegmentedOption<EntryMethod>[] = [
    { key: 'normal', label: '通常の明細' },
    { key: 'advance', label: '立て替え明細' },
  ];

  protected readonly categories = computed(() => this.dashboard.getCategoryOptions());
  protected readonly members = computed(() => householdMembers(this.display, this.profile));
  protected readonly canChooseScope = computed(() => filingIsPossible(this.display.writableScopes()));
  protected readonly summary = computed(() => {
    const entry = this.entry();
    const label = entry.scope === 'share'
      ? UI_COPY.nav.shared
      : this.profile.displayName(this.display.selfUserId());
    return entrySummary(entry, label);
  });

  constructor() {
    this.profile.ensureLoaded();
    this.dashboard.ensureCategories();
    this.display.load();
    this.cards.ensureLoaded();
    afterNextRender(() => {
      this.root().nativeElement.focus({ preventScroll: true });
    });
  }

  protected cancel(): void {
    this.draft.discard();
    void this.router.navigate(['..'], { relativeTo: this.route, queryParamsHandling: 'preserve' });
  }
}
