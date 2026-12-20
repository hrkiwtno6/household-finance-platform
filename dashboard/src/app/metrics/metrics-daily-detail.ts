import { CommonModule, CurrencyPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, DestroyRef, ElementRef, afterNextRender, computed, effect, inject, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink, RouterOutlet } from '@angular/router';
import { Observable, concatMap, finalize, forkJoin, of, tap } from 'rxjs';
import {
  ApiService,
  ManualTransactionUpdatePayload,
  ReceiptLineItem,
  ReceiptLineItemCorrection,
  ReceiptReading,
  TransactionOverrideBulkItem,
  TransactionUpsertPayload,
  isRowMovedRefusal,
} from '../core/api';
import { DashboardScopeKey, RowDivision, TRANSACTION_ORIGINS, TransactionOrigin, TrendTransactionRow, apiScopeOf } from '../core/dashboard-model';
import { ReceiptReviewPanelComponent } from './receipt-review-panel';
import { CardOptionsService } from '../core/card-options.service';
import { DashboardService } from '../core/dashboard.service';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { UserProfileService } from '../core/user-profile.service';
import { advanceAmountShown } from '../shared/advance-fold';
import { AdvanceLinesComponent, AdvanceMarkComponent } from '../shared/advance-mark';
import { householdMembers } from '../shared/household-members';
import { merchantProblem } from '../shared/merchant-name';
import { ScopeSaveBarComponent } from '../shared/scope-save-bar';
import { ScopeToggleComponent } from '../shared/scope-toggle';
import { magnitudeOf, withSignOf } from '../shared/signed-amount';
import { storedAmountMessage, storedAmountProblem } from '../shared/stored-amount';
import { UI_COPY } from '../shared/ui-copy';
import { formatShortYen, formatYen } from '../shared/yen';
import { LedgerWrites, TrendEditDraft, writtenMonths } from './ledger-writes';
import { ManualEntryDraft } from './manual-entry-draft';
import { amountMessage, amountProblem, merchantMessage } from './manual-entry-rules';
import { MetricsUnsavedWork } from './metrics-unsaved-work';
import { UNCATEGORIZED_KEY } from './metrics-categories';
import { MetricsConditionsService, monthLabel } from './metrics-conditions';
import { filterUnclassified, isUnclassified } from './unclassified';
import {
  WEEKDAY_LABELS,
  dateKey as toDateKey,
  daysInMonth,
  firstDayOf,
  today as currentDate,
  weekdayLabel as toWeekdayLabel,
} from '../shared/calendar';

const STICKY_HEADER_HEIGHT = 72;

const HEATMAP_STEPS = 5;

interface HeatmapCell {
  key: string;
  dayNumber: number | null;
  amount: number;
  intensity: number;
  inCurrentMonth: boolean;
  isToday: boolean;
}

interface HeatmapHoverRow {
  merchant: string;
  amount: number;
  source: string;
  usageDate: string;
}

interface InlineCategoryState {
  transactionId: string;
  category: string;
  scope: DashboardScopeKey;
  learnable: boolean;
  remember: boolean;
}

@Component({
  selector: 'app-metrics-daily-detail',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [AdvanceLinesComponent, AdvanceMarkComponent, CommonModule, CurrencyPipe, FormsModule, ReceiptReviewPanelComponent, RouterLink, RouterOutlet, ScopeSaveBarComponent, ScopeToggleComponent],
  providers: [LedgerWrites, ManualEntryDraft],
  template: `
    <section class="detail-card detail-card--ledger" [class.detail-card--entry-open]="entryOpen()">
      <div class="heatmap-box">
        <div class="heatmap-header">
          <div class="heatmap-heading">
            <p class="eyebrow">{{ copy.analytics.eyebrow }}</p>
            <div class="heatmap-title-row">
              <h2>{{ copy.analytics.heatmapTitle }}</h2>
              <span class="heatmap-month-label">{{ heatmapMonthLabel() }}</span>
            </div>
            <p class="heatmap-hint">日付を選択すると、下の利用明細がその日の内容に絞り込まれます。</p>
          </div>
          <dl class="day-summary">
            <div><dt>利用日数</dt><dd>{{ daySummary().activeDays }}日</dd></div>
            <div>
              <dt>最も多い日</dt>
              <dd>
                @if (daySummary().busiestDay) {
                  {{ daySummary().busiestLabel }}（{{ daySummary().busiestAmount | currency:'JPY':'symbol':'1.0-0' }}）
                } @else { — }
              </dd>
            </div>
            <div>
              <dt>週末比率</dt>
              <dd>
                {{ daySummary().weekendRatio }}%
                <span class="day-summary-detail">
                  （{{ daySummary().weekendAmount | currency:'JPY':'symbol':'1.0-0' }} / {{ daySummary().totalAmount | currency:'JPY':'symbol':'1.0-0' }}）
                </span>
              </dd>
            </div>
          </dl>
        </div>
        <div class="weekday-row">
          <span *ngFor="let label of weekLabels">{{ label }}</span>
        </div>
        <div class="heatmap-grid">
          <button
            *ngFor="let cell of heatmapCells()"
            type="button"
            class="heat-cell"
            [class.heat-cell--muted]="!cell.inCurrentMonth"
            [class.heat-cell--today]="cell.isToday"
            [class.heat-cell--selected]="cell.key === selectedDay()"
            [attr.aria-pressed]="cell.key === selectedDay()"
            [style.background]="cellBackground(cell)"
            [attr.aria-label]="cell.dayNumber ? cell.dayNumber + '日 ' + formatCurrency(cell.amount) : copy.common.empty"
            (click)="toggleSelectedDay(cell)"
            (mouseenter)="showHeatmapTooltip(cell.key, $event)"
            (mousemove)="showHeatmapTooltip(cell.key, $event)"
            (mouseleave)="hideHeatmapTooltip()"
          >
            <span class="heat-day">{{ cell.dayNumber ?? '' }}</span>
            <span class="heat-amount">
              @if (cell.amount !== 0) {
                <span class="heat-figure">{{ shortCurrencyParts(cell.amount).figure }}</span>{{ shortCurrencyParts(cell.amount).unit }}
              }
            </span>
          </button>
        </div>
        <div class="heatmap-legend">
          <span>{{ copy.analytics.low }}</span>
          <div class="legend-bar" [class.legend-bar--mine]="heatmapScopeKey() === 'mine'"></div>
          <span>{{ copy.analytics.high }}</span>
        </div>
        @if (hoveredHeatmapDate() && heatmapHoverPosition()) {
          <div
            class="hover-tooltip"
            [style.left.px]="heatmapHoverPosition()!.x"
            [style.top.px]="heatmapHoverPosition()!.y"
          >
            <div class="hover-header">
              <h3>{{ hoveredHeatmapDateLabel() }} {{ copy.ledger.title }}</h3>
              <span class="hover-total">{{ copy.analytics.total }}: {{ formatCurrency(hoveredHeatmapTotal()) }}</span>
            </div>
            <table class="tooltip-table">
              <thead>
                <tr>
                  <th>{{ copy.ledger.columns.merchant }}</th>
                  <th>{{ copy.ledger.columns.card }}</th>
                  <th>{{ copy.ledger.columns.amount }}</th>
                </tr>
              </thead>
              <tbody>
                @for (row of hoveredHeatmapTransactions(); track row.merchant + row.source + row.amount) {
                  <tr>
                    <td class="wrap-name">{{ row.merchant }}</td>
                    <td>{{ row.source }}</td>
                    <td>{{ formatCurrency(row.amount) }}</td>
                  </tr>
                }
                @if (hoveredHeatmapTransactions().length === 0) {
                  <tr>
                    <td colspan="3" class="empty-cell">{{ copy.common.noTransactionsForDay }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        }
      </div>

      <!-- 一覧と、その右の手入力 (#423)。並べるのは幅 1180px から。それより狭い幅では、
           手入力を開いている間この一覧を隠し、手入力だけの画面にする。 -->
      <div class="ledger-split" [class.ledger-split--entry]="entryOpen()">
      <div class="table-box" #ledgerBox aria-label="選択した月の明細">
        <div class="table-head">
          <div>
            <p class="eyebrow">{{ copy.ledger.eyebrow }}</p>
            <h2>{{ ledgerHeading() }}</h2>
            <span>
              @if (selectedDay()) {
                この日の利用明細です。日付をクリアすると、すべての明細を表示します。
              } @else {
                {{ copy.ledger.description }}
              }
            </span>
          </div>
          <div class="table-tools table-tools--header" aria-label="明細操作 ヘッダー">
            @if (selectedDay()) {
              <button type="button" class="day-clear-button" (click)="clearSelectedDay()">日付の絞り込みをクリア ✕</button>
            }
            <!-- 明細を足す入口は 2 つ (#423)。手入力は /metrics/daily/new へ行くリンクで、
                 月や表示対象はそのまま持っていく。CSV は専用の画面（/metrics/daily/import）へ行く
                 リンクで、戻るときのために、いまの条件（月・表示対象など）を持っていく。利用分析の
                 外へ出るので、未保存の仕分けがあれば、枠が離れる前に確かめる（metrics-shell.ts）。 -->
            @if (!readOnly()) {
            <a #entryDoor class="register-transaction-button entry-door" routerLink="new" queryParamsHandling="preserve"
               [attr.aria-current]="entryOpen() ? 'page' : null">手入力で追加</a>
            <a class="register-transaction-button entry-door" routerLink="/metrics/daily/import" [queryParams]="conditions.linkParams()">CSVを取り込む</a>
            <!-- レシート写真から商品ごとに費目を付ける (#342)。
                 押したら一発で端末の写真選択が開く。最初は「カメラロール／カメラを起動」を
                 選ばせる中間メニューを挟んだが、実機ではその先で iOS が
                 「写真ライブラリ／写真を撮る／ファイル選択」のシートを出すので二段だった
                 （2026-09-28 の指摘で外した）。

                 capture は付けない。付けるとカメラに直行し、ライブラリを選べなくなる。

                 アイコンは SVG。絵文字は使わない。アイコン単独にもしない —
                 IT 操作に不慣れな利用者が必須ペルソナで、意味が伝わらないアイコンだけの
                 ボタンは避ける（デザイン方針）。 -->
            <button type="button" class="receipt-upload-button"
                    aria-label="レシートの写真を追加"
                    [disabled]="uploadingReceipt() || registeringReceipt()" (click)="openPhotoPicker()">
              <svg class="receipt-upload-button__icon" viewBox="0 0 24 24" aria-hidden="true"
                   fill="none" stroke="currentColor" stroke-width="1.6"
                   stroke-linecap="round" stroke-linejoin="round">
                <path d="M4 8.5h2.2l1.3-2h9l1.3 2H20a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-8a1 1 0 0 1 1-1Z" />
                <circle cx="12" cy="13.5" r="3.2" />
              </svg>
              <span class="receipt-upload-button__label">
                {{ uploadingReceipt() ? copy.nav.refreshing : 'レシート' }}
              </span>
            </button>
            <!-- 見せない。ボタンから click() して端末のシートを開く。
                 hidden にはしない（Playwright の setInputFiles は届くが、
                 ブラウザによっては hidden な input の click が無視される）。 -->
            <input class="receipt-file-input" type="file" accept="image/*"
                   aria-label="レシートの写真を選ぶ" tabindex="-1"
                   #receiptFileInput (change)="onReceiptChosen($event)" />
            }
          </div>
        </div>

        @if (receiptError()) {
          <div class="receipt-error notice-banner" role="alert">
            <span>{{ receiptError() }}</span>
            @if (rereadableReceiptId()) {
              <button type="button" (click)="rereadReceipt()" [disabled]="uploadingReceipt() || registeringReceipt()">
                もう一度読み取る
              </button>
            }
          </div>
        }

        @if (receiptReading(); as reading) {
          <app-receipt-review-panel
            [reading]="reading"
            [categoryOptions]="categoryOptions()"
            [edits]="receiptCategoryEdits()"
            [registering]="registeringReceipt()"
            [uploading]="uploadingReceipt()"
            [refreshingLabel]="copy.nav.refreshing"
            (categoryChange)="stageReceiptCategory($event.line, $event.category)"
            (register)="registerReceipt()"
            (dismiss)="dismissReceipt()" />
        }

        <div class="table-tools table-tools--filters" aria-label="明細操作 上部">
          <input
            class="search-input"
            type="text"
            [placeholder]="copy.ledger.searchPlaceholder"
            [ngModel]="searchTerm()"
            (ngModelChange)="searchTerm.set($event)"
          />
          <select class="category-filter" aria-label="カテゴリで絞り込み" [ngModel]="categoryFilter()" (ngModelChange)="setCategoryFilter($event)">
            <option value="">すべてのカテゴリ</option>
            <option *ngFor="let category of categoryOptions()" [value]="category.key">{{ category.emoji }} {{ category.label }}</option>
          </select>
          <select class="origin-filter" [attr.aria-label]="copy.ledger.originFilter" [ngModel]="originFilter()" (ngModelChange)="setOriginFilter($event)">
            <option value="">{{ copy.ledger.origins.all }}</option>
            <option *ngFor="let origin of originOptions" [value]="origin">{{ copy.ledger.origins[origin] }}</option>
          </select>
          <label class="unclassified-toggle">
            <input type="checkbox" [ngModel]="unclassifiedOnly()" (ngModelChange)="setUnclassifiedOnly($event)" />
            <span>{{ copy.ledger.unclassifiedOnly }}</span>
          </label>
          <span class="result-count">{{ filteredTransactions().length }} / {{ currentMonthTransactions().length }} {{ copy.ledger.countLabel }}</span>
          <span class="result-total">{{ copy.analytics.total }} {{ filteredTotal() | currency:'JPY':'symbol':'1.0-0' }}</span>
          <app-scope-save-bar
            covers="filing-and-edits"
            [count]="pendingChangeCount()"
            [saving]="savingTrendChanges()"
            [label]="copy.ledger.saveScopeChanges"
            (save)="saveTrendChanges()"
          />
        </div>

        @if (trendMutationMessage()) {
          <p class="trend-mutation-message" [class.trend-mutation-message--error]="trendMutationError()">
            {{ trendMutationMessage() }}
          </p>
        }

        <table class="transactions-table">
          <thead>
            <tr>
              <th class="col-manual" aria-label="編集"></th>
              <th class="col-edit">編集</th>
              <th class="col-scope">{{ copy.ledger.columns.scope }}</th>
              <th class="col-date">
                <button type="button" class="sort-button" (click)="toggleSort()" [attr.aria-label]="'利用日時で並び替え'">
                  {{ copy.ledger.columns.date }} {{ sortDescending() ? '↓' : '↑' }}
                </button>
              </th>
              <th class="col-merchant">{{ copy.ledger.columns.merchant }}</th>
              <th class="col-category">{{ copy.ledger.columns.category }}</th>
              <th class="col-card">{{ copy.ledger.columns.card }}</th>
              <th class="col-amount">{{ copy.ledger.columns.amount }}</th>
            </tr>
          </thead>
          <tbody>
            <ng-container *ngFor="let row of pagedTransactions()">
            <tr
              [class.transaction-row--pending-scope]="hasPendingScopeChange(row)"
              [class.transaction-row--pending-edit]="hasPendingTrendEdit(row)"
              [attr.data-transaction-id]="row.transactionId"
            >
              <td class="col-manual">
                <svg
                  class="manual-icon"
                  *ngIf="row.isEdited"
                  [class.manual-icon--active]="row.isEdited"
                  viewBox="0 0 24 24"
                  aria-hidden="true"
                >
                  <path d="M3 17.25V21h3.75L17.8 9.95l-3.75-3.75L3 17.25Zm2.92 2.33H5v-.92l8.2-8.2.92.92-8.2 8.2ZM20.7 7.05c.39-.39.39-1.02 0-1.41L18.36 3.3a.9959.9959 0 0 0-1.41 0l-1.83 1.83 3.75 3.75 1.83-1.83Z" />
                </svg>
              </td>
              <td class="col-edit">
                @if (!readOnly()) {
                <div class="transaction-row-actions">
                  <button
                    type="button"
                    class="transaction-edit-button"
                    [attr.aria-label]="row.merchant + (isTrendEditing(row.transactionId) ? 'の編集を終了' : 'を編集')"
                    [attr.aria-pressed]="isTrendEditing(row.transactionId)"
                    (click)="toggleTrendEdit(row)"
                  >✎</button>
                  <button
                    *ngIf="row.isManual"
                    type="button"
                    class="transaction-edit-button transaction-delete-button"
                    [attr.aria-label]="row.merchant + 'を削除'"
                    [disabled]="deletingTrendTransactionId() !== null || savingTrendChanges()"
                    (click)="deleteTrendManualTransaction(row)"
                  >
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                      <path d="M9 3h6l1 2h4v2H4V5h4l1-2Zm-3 6h12l-1 12H7L6 9Zm4 2v8h2v-8h-2Zm4 0v8h2v-8h-2Z" />
                    </svg>
                  </button>
                </div>
                }
              </td>
              <td class="col-scope">
                @if (row.advanceGroupId) {
                  <app-advance-mark [payer]="row.advancePayerUserId" [registeredBy]="row.advanceRegisteredBy" [members]="row.advanceMembers" />
                  @if (isTrendEditing(row.transactionId)) {
                    <button
                      type="button"
                      class="advance-action"
                      [attr.aria-label]="row.merchant + 'の立て替えをやめる'"
                      [disabled]="advanceBusy()"
                      (click)="revertTrendAdvance(row)"
                    >立て替えをやめる</button>
                  }
                } @else if (isTrendEditing(row.transactionId) && row.isManual) {
                  <select
                    class="transaction-input advance-payer-select"
                    [attr.aria-label]="row.merchant + 'を立て替えた人'"
                    [ngModel]="advanceConvertPayer(row)"
                    (ngModelChange)="setAdvanceConvertPayer(row, $event)"
                  >
                    @for (member of householdMembers(); track member.userId) {
                      <option [value]="member.userId">{{ member.label }}</option>
                    }
                  </select>
                  <button
                    type="button"
                    class="advance-action"
                    [attr.aria-label]="row.merchant + 'を立て替えにする'"
                    [disabled]="advanceBusy()"
                    (click)="convertTrendToAdvance(row)"
                  >立て替えにする</button>
                } @else {
                  <app-scope-toggle [row]="row" [label]="row.merchant" />
                }
              </td>
              <td class="col-date">
                <span class="date-line">
                  {{ isoDatePart(row.usageDate) }}
                  (<span [style.color]="weekdayColor(isoDatePart(row.usageDate))">{{ weekdayLabel(isoDatePart(row.usageDate)) }}</span>)
                </span>
                <span class="time-line">{{ timePart(row.usageDate) }}</span>
              </td>
              <td class="col-merchant wrap-name">
                <input
                  *ngIf="editsFields(row); else trendMerchantText"
                  class="transaction-input"
                  type="text"
                  [attr.aria-label]="row.merchant + 'の利用先'"
                  [ngModel]="trendDraft(row).merchant"
                  (ngModelChange)="updateTrendEditField(row, 'merchant', $event)"
                />
                <ng-template #trendMerchantText><strong>{{ trendDraft(row).merchant }}</strong></ng-template>
              </td>
              <td class="col-category">
                <select
                  *ngIf="editsFields(row); else trendCategoryText"
                  class="transaction-input"
                  [attr.aria-label]="row.merchant + 'のカテゴリ'"
                  [ngModel]="trendDraft(row).category"
                  (ngModelChange)="updateTrendEditField(row, 'category', $event)"
                >
                  <option *ngIf="row.apiCategory === null" value="">未仕分け</option>
                  <option *ngFor="let category of categoryOptions()" [value]="category.key">{{ category.label }}</option>
                </select>
                <ng-template #trendCategoryText>
                  @if (row.advanceGroupId || readOnly()) {
                    <span class="category-badge">{{ trendDraft(row).category ? categoryLabel(trendDraft(row).category) : '未仕分け' }}</span>
                  } @else {
                    <button class="category-badge category-trigger" type="button" (click)="openInlineCategoryEditor(row.transactionId, row.category, row.scope, row.merchantLearnable)">
                      {{ trendDraft(row).category ? categoryLabel(trendDraft(row).category) : '未仕分け' }}
                    </button>
                  }
                  <span class="category-method">{{ methodLabel(row.categorySource) }}</span>
                </ng-template>
                @if (isUnclassified(row)) {
                  <span class="unclassified-mark" data-testid="unclassified-mark">{{ copy.ledger.unclassifiedMark }}</span>
                }
              </td>
              <td class="col-card">
                <select
                  *ngIf="rowCardEditable(row); else trendCardText"
                  class="transaction-input"
                  [attr.aria-label]="row.merchant + 'のカード'"
                  [ngModel]="trendDraft(row).cardId"
                  (ngModelChange)="updateTrendEditField(row, 'cardId', $event)"
                >
                  @for (card of rowCardChoices(row); track card.card_id) {
                    <option [value]="card.card_id">{{ card.label }}</option>
                  }
                </select>
                <ng-template #trendCardText>{{ cardCellText(row) }}</ng-template>
              </td>
              <td class="col-amount">
                <app-advance-lines #breakdown [payer]="row.advancePayerUserId" [members]="row.advanceMembers" />
                <input
                  *ngIf="editsFields(row); else trendAmountText"
                  class="transaction-input transaction-input--amount"
                  type="number"
                  min="1"
                  [attr.aria-label]="row.merchant + 'の金額'"
                  [ngModel]="trendDraft(row).amount"
                  (ngModelChange)="updateTrendEditField(row, 'amount', $event)"
                />
                <ng-template #trendAmountText><span class="advance-parent-amount">{{ shownAmount(row) | currency:'JPY':'symbol':'1.0-0' }}</span></ng-template>
              </td>
            </tr>
            <ng-container [ngTemplateOutlet]="breakdown.rows" />
            </ng-container>
            <tr *ngIf="filteredTransactions().length === 0">
              <td colspan="8" class="empty-cell">
                {{ ledgerLoading() ? copy.common.loadingTransactions : copy.common.noTransactions }}
              </td>
            </tr>
          </tbody>
        </table>

        <div class="table-actions" aria-label="明細操作 下部">
          <span class="result-count">{{ filteredTransactions().length }} / {{ currentMonthTransactions().length }} {{ copy.ledger.countLabel }}</span>
          <app-scope-save-bar
            covers="filing-and-edits"
            [count]="pendingChangeCount()"
            [saving]="savingTrendChanges()"
            [label]="copy.ledger.saveScopeChanges"
            (save)="saveTrendChanges()"
          />
        </div>

        <nav class="table-paging" aria-label="明細のページ送り">
          <span class="paging-status">{{ pageIndex() + 1 }} / {{ pageCount() }} ページ</span>
          <button type="button" class="paging-button" [disabled]="pageIndex() === 0" (click)="goToPage(pageIndex() - 1)" aria-label="前のページ">‹</button>
          <span class="paging-current">{{ pageIndex() + 1 }}</span>
          <button type="button" class="paging-button" [disabled]="pageIndex() + 1 >= pageCount()" (click)="goToPage(pageIndex() + 1)" aria-label="次のページ">›</button>
          <label class="paging-size">
            1ページあたり
            <select [ngModel]="pageSize()" (ngModelChange)="setPageSize($event)" aria-label="1ページあたりの件数">
              <option [ngValue]="20">20件</option>
              <option [ngValue]="50">50件</option>
              <option [ngValue]="100">100件</option>
            </select>
          </label>
        </nav>
      </div>
      <div class="ledger-entry" #entryHost>
        <router-outlet (activate)="onEntryOpened()" (deactivate)="onEntryClosed()" />
      </div>
      </div>
    </section>

    @if (inlineCategoryState(); as inlineState) {
      <div class="category-modal-backdrop" data-dialog-layer (click)="closeInlineCategoryEditor()">
        <div class="category-modal" (click)="$event.stopPropagation()">
          <div class="category-modal-header">
            <div>
              <p class="eyebrow">{{ copy.review.eyebrow }}</p>
              <h2>{{ copy.review.category }}</h2>
            </div>
            <button class="category-modal-close" type="button" (click)="closeInlineCategoryEditor()">×</button>
          </div>
          <select
            class="category-select"
            [ngModel]="inlineState.category"
            (ngModelChange)="updateInlineCategoryField($event)"
          >
            <option *ngFor="let category of categoryOptions()" [ngValue]="category.key">
              {{ category.emoji }} {{ category.label }}
            </option>
          </select>
          @if (rememberOffered(inlineState)) {
            <label class="remember-merchant">
              <input type="checkbox" [ngModel]="inlineState.remember" (ngModelChange)="updateInlineRemember($event)" />
              <span>{{ copy.review.rememberForMerchant }}</span>
            </label>
          }
          <div class="modal-actions">
            <button class="modal-button modal-button--primary" type="button" (click)="saveInlineCategory()">{{ copy.review.actions.save }}</button>
            <button class="modal-button" type="button" (click)="closeInlineCategoryEditor()">{{ copy.common.cancel }}</button>
          </div>
        </div>
      </div>
    }
  `,
  styles: [`
    app-advance-lines { margin-right: 0.5rem; }
    :host { display: block; }

    .load-error {
      margin: 0 0 16px;
      padding: 12px 16px;
      border-radius: 18px;
      border: 1px solid var(--color-error);
      background: var(--color-surface-container);
      color: var(--color-error);
      font-weight: var(--font-weight-semibold);
    }

    .back-link {
      display: inline-flex;
      margin-bottom: 16px;
      color: var(--color-on-surface-variant);
      text-decoration: none;
      font-weight: var(--font-weight-semibold);
    }

    .detail-card {
      border-radius: 28px;
      border: 1px solid var(--color-outline);
      box-shadow: 0 24px 60px var(--color-shadow);
      background: var(--color-surface);
      padding: 24px;
      display: grid;
      gap: 24px;
    }

    .section-head,
    .summary-row,
    .table-head {
      display: flex;
      justify-content: space-between;
      gap: 20px;
    }

    .eyebrow,
    .lead,
    .rule-title,
    .table-head span,
    thead {
      color: var(--ink-muted);
    }

    .eyebrow {
      margin: 0 0 8px;
      text-transform: uppercase;
      letter-spacing: var(--tracking-eyebrow);
      font-size: 0.72rem;
      font-weight: var(--font-weight-semibold);
    }

    h1,
    h2,
    p {
      margin: 0;
    }

    h1 {
      font-size: clamp(2rem, 4vw, 3.1rem);
      line-height: 1;
      letter-spacing: -0.04em;
      font-family: var(--font-family-display);
      font-weight: var(--font-weight-bold);
    }

    h2 {
      font-family: var(--font-family-display);
      font-weight: var(--font-weight-semibold);
    }

    .lead {
      margin-top: 12px;
      line-height: 1.7;
    }

    .mode-chip,
    .status-pill {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      padding: 8px 12px;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: var(--font-weight-semibold);
      letter-spacing: 0.06em;
      white-space: nowrap;
    }

    .mode-chip {
      color: var(--color-on-primary-container);
      background: var(--color-primary-container);
    }

    .status-pill {
      color: var(--color-warning);
      background: var(--color-surface-container);
      align-self: flex-start;
    }

    .status-pill--confirmed {
      color: var(--color-on-primary-container);
      background: var(--color-primary-container);
    }

    .summary-row {
      align-items: stretch;
    }

    .stat-box,
    .heatmap-box,
    .table-box {
      border-radius: 22px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
    }

    .stat-box {
      flex: 1 1 0;
      padding: 20px;
      display: grid;
      gap: 12px;
    }

    .stat-box--hero strong {
      font-size: clamp(2rem, 5vw, 3.4rem);
      letter-spacing: -0.05em;
      line-height: 0.95;
      font-family: var(--font-family-data);
      font-weight: var(--font-weight-bold);
      font-variant-numeric: tabular-nums lining-nums;
    }

    .transfer-row {
      display: flex;
      justify-content: space-between;
      gap: 16px;
      padding-top: 8px;
      border-top: 1px solid var(--color-outline-variant);
    }

    .transfer-row strong,
    .hover-total,
    td:last-child {
      font-family: var(--font-family-data);
      font-variant-numeric: tabular-nums lining-nums;
    }

    .heatmap-box {
      position: relative;
      max-width: 1100px;
      width: 100%;
      margin: 0 auto;
      padding: 20px;
      display: grid;
      gap: 14px;
    }

    .heatmap-header {
      display: flex;
      align-items: end;
      justify-content: space-between;
      gap: 16px;
      flex-wrap: wrap;
    }

    .day-summary {
      display: flex;
      flex-wrap: wrap;
      gap: 20px;
      margin: 0;
    }
    .day-summary > div { display: grid; gap: 2px; }
    .day-summary dt {
      margin: 0;
      font-size: 0.72rem;
      color: var(--ink-muted);
      letter-spacing: var(--tracking-eyebrow);
    }
    .day-summary dd {
      margin: 0;
      font-size: 0.95rem;
      font-variant-numeric: tabular-nums;
    }
    .day-summary-detail { color: var(--ink-muted); font-size: 0.78rem; }
    .heatmap-hint { margin: 0; font-size: 0.78rem; color: var(--ink-muted); }

    .heatmap-heading {
      display: grid;
      gap: 6px;
    }

    .heatmap-legend {
      display: inline-flex;
      align-items: center;
      gap: 10px;
      color: var(--ink-muted);
      font-size: 0.88rem;
    }

    .legend-bar {
      width: 112px;
      height: 12px;
      border-radius: 999px;
      background:
        linear-gradient(
          90deg,
          rgba(var(--color-primary-rgb), 0.18) 0% 20%,
          rgba(var(--color-primary-rgb), 0.36) 20% 40%,
          rgba(var(--color-primary-rgb), 0.54) 40% 60%,
          rgba(var(--color-primary-rgb), 0.72) 60% 80%,
          rgba(var(--color-primary-rgb), 0.9) 80% 100%
        ),
        var(--color-surface);
      border: 1px solid var(--color-outline-variant);
    }

    .legend-bar--mine {
      background:
        linear-gradient(
          90deg,
          rgba(var(--color-primary-rgb), 0.18) 0% 20%,
          rgba(var(--color-primary-rgb), 0.36) 20% 40%,
          rgba(var(--color-primary-rgb), 0.54) 40% 60%,
          rgba(var(--color-primary-rgb), 0.72) 60% 80%,
          rgba(var(--color-primary-rgb), 0.9) 80% 100%
        ),
        var(--color-surface);
    }

    .weekday-row,
    .heatmap-grid {
      display: grid;
      grid-template-columns: repeat(7, minmax(0, 1fr));
      gap: 8px;
    }

    .weekday-row span {
      text-align: center;
      font-size: 0.78rem;
      color: var(--ink-muted);
      font-weight: var(--font-weight-semibold);
    }

    .heat-cell {
      min-height: 86px;
      border: 1px solid var(--color-outline-variant);
      border-radius: 16px;
      padding: 10px 8px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      align-items: flex-start;
      text-align: left;
      color: var(--color-on-surface);
      background: var(--color-surface);
    }

    .heat-cell--muted {
      opacity: 0.42;
    }

    .heat-cell--today {
      box-shadow: inset 0 0 0 2px var(--color-outline);
    }

    .hover-tooltip {
      position: absolute;
      z-index: 6;
      transform: translate(-50%, -100%);
      margin-top: -10px;
      width: 320px;
      max-width: calc(100% - 16px);
      padding: 12px 14px;
      border-radius: 18px;
      border: 1px solid var(--color-outline);
      background: var(--color-surface);
      box-shadow: 0 18px 40px var(--color-shadow);
      pointer-events: none;
    }

    .hover-tooltip::after {
      content: '';
      position: absolute;
      left: 50%;
      bottom: -8px;
      transform: translateX(-50%);
      border-width: 8px 8px 0 8px;
      border-style: solid;
      border-color: var(--color-surface) transparent transparent transparent;
    }

    .hover-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      margin-bottom: 10px;
    }

    .hover-header h3,
    .hover-total {
      margin: 0;
      font-size: 0.86rem;
    }

    .hover-total {
      color: var(--color-on-surface);
      font-weight: var(--font-weight-semibold);
    }

    .tooltip-table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.78rem;
    }

    .tooltip-table th,
    .tooltip-table td {
      padding: 6px 8px;
      border-bottom: 1px solid var(--color-outline-variant);
      text-align: left;
      white-space: nowrap;
    }

    .heat-day {
      font-size: 0.84rem;
      font-weight: var(--font-weight-semibold);
    }

    .heat-amount {
      font-size: 0.76rem;
      font-family: var(--font-family-data);
      font-weight: var(--font-weight-semibold);
      font-variant-numeric: tabular-nums lining-nums;
    }

    .heat-figure {
      white-space: nowrap;
    }

    .table-box {
      padding: 18px;
      overflow: auto;
    }

    .table-head {
      margin-bottom: 16px;
      align-items: flex-end;
    }

    .table-tools {
      display: grid;
      gap: 8px;
      justify-items: end;
    }

    .table-tools--header {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: flex-end;
      gap: 8px;
    }

    .table-tools--header .register-transaction-button {
      flex: 0 0 auto;
      min-width: 0;
      width: auto;
    }

    .entry-door {
      box-sizing: border-box;
      text-decoration: none;
    }

    @media (max-width: 640px) {
      .table-tools--header {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        width: 100%;
      }

      .table-tools--header .day-clear-button,
      .table-tools--header .receipt-upload-button {
        grid-column: 1 / -1;
        justify-content: center;
      }
    }

    .ledger-split {
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 20px;
      align-items: start;
      min-width: 0;
    }

    .ledger-entry {
      min-width: 0;
      scroll-margin-top: 96px;
    }

    .ledger-split:not(.ledger-split--entry) .ledger-entry {
      display: none;
    }

    @media (min-width: 1180px) {
      .ledger-split--entry {
        grid-template-columns: minmax(0, 1fr) clamp(420px, 40%, 480px);
        align-items: stretch;
      }

      .ledger-split--entry .col-manual,
      .ledger-split--entry .col-edit,
      .ledger-split--entry .col-category,
      .ledger-split--entry .col-card {
        display: none;
      }

      .detail-card--ledger .ledger-split--entry .col-merchant {
        width: auto;
        min-width: 0;
      }

      .ledger-split--entry .table-head {
        flex-direction: column;
        align-items: stretch;
      }

      .ledger-split--entry .table-tools--header {
        justify-content: flex-start;
      }
    }

    @media (max-width: 1179px) {
      .detail-card--entry-open .heatmap-box,
      .detail-card--entry-open .table-box {
        display: none;
      }

      .detail-card.detail-card--entry-open {
        border: 0;
        padding: 0;
        box-shadow: none;
        background: transparent;
      }
    }

    .table-tools--header .receipt-upload-button {
      flex: 0 0 auto;
    }

    .table-tools--filters {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 12px;
      justify-content: flex-start;
      margin: 12px 0;
      padding: 12px 0;
      border-top: 1px solid var(--border);
      border-bottom: 1px solid var(--border);
    }
    .table-tools--filters .search-input { flex: 1 1 220px; min-width: 220px; max-width: 420px; }
    .table-tools--filters app-scope-save-bar { margin-left: auto; }
    .category-filter,
    .origin-filter {
      min-height: 36px;
      padding: 0 10px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      cursor: pointer;
    }
    .category-filter:active,
    .origin-filter:active,
    .day-clear-button:active,
    .sort-button:active,
    .paging-button:active:not(:disabled),
    .paging-size select:active {
      background: rgba(var(--color-primary-rgb), var(--state-pressed-opacity));
    }

    .category-filter:hover,
    .origin-filter:hover { border-color: var(--control-hover-border); background: var(--control-hover-surface); }
    .result-total { font-size: 0.76rem; color: var(--ink-muted); }
    .day-clear-button {
      min-height: 34px;
      padding: 0 12px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      cursor: pointer;
    }
    .day-clear-button:hover { border-color: var(--control-hover-border); background: var(--control-hover-surface); }
    .sort-button {
      border: none;
      background: none;
      color: inherit;
      font: inherit;
      cursor: pointer;
      padding: 2px 6px;
      border-radius: 6px;
    }
    .sort-button:hover {
      background: var(--control-hover-surface);
      box-shadow: inset 0 0 0 1px var(--control-hover-border);
    }
    .table-paging {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
      margin-top: 12px;
      font-size: 0.8rem;
      color: var(--ink-muted);
    }
    .paging-button {
      min-width: 32px;
      min-height: 32px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      cursor: pointer;
    }
    .paging-button:hover:not(:disabled) { border-color: var(--control-hover-border); background: var(--control-hover-surface); }
    .paging-button:disabled { opacity: 0.4; cursor: default; }
    .paging-current {
      min-width: 32px;
      min-height: 32px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      border-radius: 8px;
      border: 1px solid var(--accent);
      color: var(--accent);
    }
    .paging-size select {
      margin-left: 6px;
      min-height: 32px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      cursor: pointer;
    }
    .paging-size select:hover { border-color: var(--control-hover-border); background: var(--control-hover-surface); }
    .day-clear-button:focus-visible,
    .paging-button:focus-visible,
    .sort-button:focus-visible,
    .category-filter:focus-visible,
    .origin-filter:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }

    .result-count {
      font-size: 0.76rem;
      color: var(--ink-muted);
    }

    .unclassified-toggle,
    .remember-merchant {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      min-height: 36px;
      max-width: 100%;
      color: var(--text);
      font-size: 0.82rem;
      cursor: pointer;
    }
    .unclassified-toggle input,
    .remember-merchant input { width: 18px; height: 18px; margin: 0; flex: 0 0 auto; accent-color: var(--color-primary); }
    .remember-merchant span { overflow-wrap: anywhere; }

    .unclassified-mark {
      display: inline-block;
      margin-top: 4px;
      padding: 1px 8px;
      border-radius: 999px;
      border: 1px solid var(--attention-text);
      color: var(--attention-text);
      font-size: 0.7rem;
      font-weight: var(--font-weight-semibold);
      white-space: nowrap;
    }

    table {
      width: 100%;
      border-collapse: collapse;
    }

    .transactions-table {
      min-width: 980px;
      table-layout: auto;
    }

    th,
    td {
      text-align: left;
      padding: 14px 10px;
      border-bottom: 1px solid var(--color-outline-variant);
      white-space: nowrap;
      vertical-align: top;
    }

    .col-date {
      min-width: 9.75rem;
    }

    .col-merchant {
      min-width: 14rem;
      white-space: normal;
    }

    .advance-action {
      display: block;
      width: 100%;
      margin-top: 0.2rem;
      padding: 0.1rem 0.4rem;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: var(--surface-2);
      color: var(--ink-strong);
      font-size: 0.72rem;
      cursor: pointer;
    }
    .advance-action:disabled { opacity: 0.5; cursor: default; }
    .advance-payer-select {
      display: block;
      width: 100%;
      max-width: 100%;
      font-size: 0.72rem;
    }
    .detail-card--ledger .col-scope { overflow: visible; }
    .col-scope {
      min-width: 10rem;
    }

    .col-category {
      min-width: 10rem;
    }

    .category-method {
      display: block;
      font-size: 0.7rem;
      color: var(--ink-muted);
      margin-top: 4px;
      padding-left: 4px;
    }

    .col-card {
      min-width: 6.5rem;
    }

    .col-amount {
      min-width: 8.5rem;
      text-align: right;
      font-family: var(--font-family-data);
      font-variant-numeric: tabular-nums lining-nums;
    }

    .empty-cell {
      text-align: center;
      color: var(--ink-muted);
    }

    .category-trigger {
      border: none;
      cursor: pointer;
      transition: background-color 120ms ease, color 120ms ease, box-shadow 120ms ease;
    }

    .category-trigger:hover,
    .category-trigger:focus-visible {
      background: var(--color-primary);
      color: var(--color-on-primary);
      box-shadow: inset 0 0 0 1px var(--color-primary);
    }

    .detail-card--ledger {
      gap: 20px;
    }

    .trend-panel {
      display: grid;
      gap: 16px;
    }

    .date-line,
    .time-line {
      display: block;
      line-height: 1.2;
    }

    .time-line {
      margin-top: 2px;
      color: var(--ink-muted);
      font-family: var(--font-family-data);
      font-variant-numeric: tabular-nums lining-nums;
      white-space: nowrap;
    }

    .detail-card--ledger .table-box {
      padding: 14px 14px 12px;
      overflow-x: auto;
    }

    .detail-card--ledger .transactions-table {
      min-width: 0;
      table-layout: fixed;
    }

    .detail-card--ledger th,
    .detail-card--ledger td {
      padding: 11px 8px;
    }

    .detail-card--ledger .col-manual,
    .detail-card--ledger .col-edit,
    .detail-card--ledger .col-action {
      width: 3.5rem;
      min-width: 3.5rem;
    }

    .detail-card--ledger .col-manual {
      text-align: center;
    }

    .detail-card--ledger .col-date {
      width: 8.6rem;
      min-width: 8.6rem;
    }

    .detail-card--ledger .col-merchant {
      width: 12rem;
      min-width: 12rem;
    }

    .detail-card--ledger .col-scope {
      width: 8.5rem;
      min-width: 8.5rem;
    }

    .detail-card--ledger .col-category {
      width: 8.8rem;
      min-width: 8.8rem;
    }

    .detail-card--ledger .col-card {
      width: 4.8rem;
      min-width: 4.8rem;
    }

    .detail-card--ledger .col-amount {
      width: 12rem;
      min-width: 12rem;
    }

    .detail-card--ledger .transaction-edit-button {
      width: auto;
      height: auto;
      border: 0;
      border-radius: 0;
      background: transparent;
      padding: 0;
      color: var(--ink-muted);
      font-size: 1rem;
      line-height: 1;
      box-shadow: none;
    }

    .detail-card--ledger .transaction-edit-button:hover,
    .detail-card--ledger .transaction-edit-button:focus-visible,
    .detail-card--ledger .transaction-edit-button[aria-pressed='true'] {
      background: transparent;
      color: var(--color-primary);
      box-shadow: none;
    }

    .detail-card--ledger .transaction-row-actions {
      display: flex;
      align-items: center;
      gap: 0.6rem;
    }

    .detail-card--ledger .transaction-delete-button svg {
      width: 1rem;
      height: 1rem;
      fill: currentColor;
    }

    .detail-card--ledger .transaction-delete-button:hover,
    .detail-card--ledger .transaction-delete-button:focus-visible {
      color: var(--color-error);
    }

    .detail-card--ledger .transaction-delete-button:disabled {
      opacity: 0.4;
      cursor: not-allowed;
    }

    .detail-card--ledger .manual-icon {
      width: 1.05rem;
      height: 1.05rem;
      color: var(--ink-muted);
      fill: currentColor;
      flex: 0 0 auto;
    }

    .detail-card--ledger .manual-icon--active {
      color: var(--color-primary);
    }

    .receipt-upload-button {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      min-height: 44px;
      padding: 0 14px;
      border: 1px solid var(--color-outline);
      border-radius: 10px;
      background: var(--color-surface);
      color: var(--text);
      font-size: 0.9rem;
      font-weight: var(--font-weight-semibold);
      cursor: pointer;
    }

    .receipt-upload-button:hover:not(:disabled) {
      background: var(--control-hover-surface);
      border-color: var(--control-hover-border);
    }

    .receipt-upload-button:disabled {
      cursor: progress;
      opacity: 0.6;
    }

    .receipt-upload-button__icon {
      width: 20px;
      height: 20px;
      flex: none;
    }

    .receipt-file-input {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip: rect(0 0 0 0);
      white-space: nowrap;
      border: 0;
    }

    .receipt-error {
      display: flex;
      align-items: center;
      gap: 0.75rem;
      margin: 0.75rem 0;
    }

    .detail-card--ledger .transaction-input {
      width: 100%;
      min-width: 0;
      box-sizing: border-box;
    }

    .detail-card--ledger .transaction-input--amount {
      text-align: right;
    }

    .detail-card--ledger .register-transaction-button {
      white-space: nowrap;
    }

    .trend-summary {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 20px;
    }

    .trend-summary-month {
      color: var(--ink-muted);
      font-size: 0.88rem;
    }

    .category-modal-backdrop {
      position: fixed;
      inset: 0;
      background: var(--color-scrim);
      display: grid;
      place-items: center;
      padding: 16px;
      z-index: 30;
    }

    .category-modal {
      width: min(100%, 420px);
      border-radius: 24px;
      border: 1px solid var(--color-outline);
      background: var(--color-surface);
      box-shadow: 0 24px 60px var(--color-shadow);
      padding: 20px;
      display: grid;
      gap: 14px;
    }

    .category-modal-header {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
    }

    .category-modal-close {
      border: none;
      background: transparent;
      color: var(--ink-muted);
      font-size: 1.3rem;
      line-height: 1;
      cursor: pointer;
      padding: 0;
    }

    .modal-actions {
      display: flex;
      gap: 10px;
      justify-content: flex-end;
      flex-wrap: wrap;
    }

    @media (max-width: 820px) {
      .section-head,
      .summary-row,
      .table-head,
      .trend-summary {
        flex-direction: column;
        grid-template-columns: minmax(0, 1fr);
      }

      .heatmap-header {
        align-items: flex-start;
      }

      .table-tools {
        justify-items: stretch;
      }
    }

    @media (max-width: 640px) {
      .detail-shell {
        padding-inline: 14px;
      }

      .detail-card {
        border-radius: 22px;
        padding: 18px;
      }

      .heat-cell {
        min-height: 72px;
        padding: 8px 6px;
      }

      .heat-amount {
        font-size: 0.68rem;
      }
    }
  `],
})
export class MetricsDailyDetailComponent {
  protected readonly copy = UI_COPY;
  private readonly api = inject(ApiService);
  protected readonly dashboard = inject(DashboardService);
  protected readonly profile = inject(UserProfileService);
  protected readonly conditions = inject(MetricsConditionsService);
  protected readonly display = inject(GroupDisplaySettingsService);
  private readonly manualEntry = inject(ManualEntryDraft);
  private readonly ledger = inject(LedgerWrites);
  private readonly cards = inject(CardOptionsService);
  private readonly unsavedWork = inject(MetricsUnsavedWork, { optional: true });
  protected readonly weekLabels = WEEKDAY_LABELS;
  protected readonly searchTerm = signal('');
  protected readonly originFilter = signal<TransactionOrigin | ''>('');
  protected readonly originOptions: readonly TransactionOrigin[] = TRANSACTION_ORIGINS;
  protected readonly unclassifiedOnly = signal(false);
  protected readonly isUnclassified = isUnclassified;
  protected readonly hoveredHeatmapDate = signal<string | null>(null);
  protected readonly heatmapHoverPosition = signal<{ x: number; y: number } | null>(null);
  protected readonly inlineCategoryState = signal<InlineCategoryState | null>(null);
  protected readonly readOnly = computed(() => this.conditions.viewedMemberId() !== null);

  protected readonly entryOpen = signal(false);
  private readonly entryDoor = viewChild<ElementRef<HTMLElement>>('entryDoor');
  private readonly ledgerBox = viewChild<ElementRef<HTMLElement>>('ledgerBox');
  private readonly entryHost = viewChild<ElementRef<HTMLElement>>('entryHost');
  private readonly doorAwaitsFocus = signal(false);
  private readonly ledgerHidden = signal(false);
  private readonly entryShown = signal(false);
  protected readonly sortDescending = signal(true);
  protected readonly pageSize = signal(20);
  protected readonly pageIndex = signal(0);

  protected readonly selectedTrendKey = computed(() => this.conditions.month());
  protected readonly selectedTrendScope = signal<DashboardScopeKey>('share');
  protected readonly selectedDay = computed(() => this.conditions.day());
  protected readonly categoryFilter = computed(() => this.conditions.category() ?? '');

  protected readonly categoryOptions = computed(() => this.dashboard.getCategoryOptions());

  protected readonly selectedTrendTransactions = computed(() =>
    this.dashboard.getLedgerTransactions(this.conditions.month(), this.conditions.displayScope(), this.conditions.ledgerOwner()),
  );

  protected readonly currentMonthTransactions = computed(() =>
    this.selectedTrendTransactions().filter((row) => row.dateKey.startsWith(this.conditions.month())),
  );

  protected readonly heatmapSourceRows = computed(() => {
    const category = this.categoryFilter();
    const origin = this.originFilter();
    const term = this.searchTerm().trim().toLowerCase();
    const unclassifiedOnly = this.unclassifiedOnly();
    const rows = this.currentMonthTransactions()
      .filter((row) => !category || (row.apiCategory ?? UNCATEGORIZED_KEY) === category)
      .filter((row) => !origin || row.origin === origin)
      .filter((row) => !term || this.haystack(row).includes(term));
    return filterUnclassified(rows, unclassifiedOnly);
  });

  protected readonly filteredTransactions = computed(() => {
    const day = this.selectedDay();
    const rows = this.heatmapSourceRows().filter((row) => !day || row.dateKey === day);
    const direction = this.sortDescending() ? -1 : 1;
    return [...rows].sort((a, b) => direction * a.usageDate.localeCompare(b.usageDate));
  });

  protected readonly filteredTotal = computed(() =>
    this.filteredTransactions().reduce((sum, row) => sum + row.signedAmount, 0),
  );

  protected readonly pageCount = computed(() =>
    Math.max(1, Math.ceil(this.filteredTransactions().length / this.pageSize())),
  );

  protected readonly pagedTransactions = computed(() => {
    const size = this.pageSize();
    const start = Math.min(this.pageIndex(), this.pageCount() - 1) * size;
    return this.filteredTransactions().slice(start, start + size);
  });

  protected readonly heatmapCells = computed<HeatmapCell[]>(() =>
    this.buildHeatmapCells(
      this.conditions.month(),
      this.heatmapSourceRows().map((row) => ({ dateKey: row.dateKey, amount: row.signedAmount })),
    ),
  );

  protected readonly heatmapScopeKey = computed<DashboardScopeKey>(() =>
    this.conditions.displayScope() === 'mine' ? 'mine' : 'share',
  );

  protected readonly heatmapMonthLabel = computed(() => monthLabel(this.conditions.month()));

  protected readonly daySummary = computed(() => {
    const byDay = new Map<string, number>();
    let weekendAmount = 0;
    let totalAmount = 0;
    for (const row of this.heatmapSourceRows()) {
      byDay.set(row.dateKey, (byDay.get(row.dateKey) ?? 0) + row.signedAmount);
      totalAmount += row.signedAmount;
      const weekday = new Date(`${row.dateKey}T00:00:00`).getDay();
      if (weekday === 0 || weekday === 6) {
        weekendAmount += row.signedAmount;
      }
    }
    let busiestDay: string | null = null;
    let busiestAmount = 0;
    for (const [day, amount] of byDay) {
      if (amount > busiestAmount) {
        busiestDay = day;
        busiestAmount = amount;
      }
    }
    return {
      activeDays: byDay.size,
      busiestDay,
      busiestLabel: busiestDay ? busiestDay.replaceAll('-', '/') : '',
      busiestAmount,
      weekendAmount,
      totalAmount,
      weekendRatio: totalAmount <= 0 ? 0 : Math.min(100, Math.max(0, Math.round((weekendAmount / totalAmount) * 100))),
    };
  });

  protected readonly ledgerHeading = computed(() => {
    const day = this.selectedDay();
    return day ? `${day.replaceAll('-', '/')}の利用明細` : this.copy.ledger.title;
  });

  protected readonly hoveredHeatmapTransactions = computed<HeatmapHoverRow[]>(() => {
    const dateKey = this.hoveredHeatmapDate();
    if (!dateKey) {
      return [];
    }
    return this.heatmapSourceRows()
      .filter((row) => row.dateKey === dateKey)
      .map((row) => ({
        merchant: row.merchant,
        amount: row.signedAmount,
        source: row.source,
        usageDate: row.usageDate,
      }));
  });

  protected readonly hoveredHeatmapTotal = computed(() => {
    return this.hoveredHeatmapTransactions().reduce((sum, row) => sum + row.amount, 0);
  });

  protected readonly hoveredHeatmapDateLabel = computed(() => {
    const dateKey = this.hoveredHeatmapDate();
    if (!dateKey) {
      return '';
    }
    return dateKey.replaceAll('-', '/');
  });

  protected readonly selectedTrendPendingScopeCount = computed(() => this.dashboard.pendingScopeChangeCount(this.selectedTrendTransactions()));
  protected readonly advanceConvertPayers = signal<Record<string, string>>({});
  protected readonly advanceBusy = signal(false);

  private readonly receiptFileInput = viewChild<ElementRef<HTMLInputElement>>('receiptFileInput');
  protected readonly uploadingReceipt = signal(false);
  protected readonly registeringReceipt = signal(false);
  protected readonly receiptReading = signal<ReceiptReading | null>(null);
  protected readonly receiptError = signal('');
  protected readonly rereadableReceiptId = signal('');
  protected readonly receiptCategoryEdits = signal<Record<number, string>>({});
  protected readonly savingTrendChanges = signal(false);
  protected readonly trendMutationMessage = signal('');
  protected readonly trendMutationError = signal(false);
  protected readonly deletingTrendTransactionId = signal<string | null>(null);
  protected readonly pendingChangeCount = computed(() => (
    this.currentMonthTransactions().filter((row) => this.hasPendingScopeChange(row) || this.hasPendingTrendEdit(row)).length
  ));
  protected readonly selectedTrendPendingChangeCount = this.pendingChangeCount;
  protected readonly currentPendingScopeCount = this.pendingChangeCount;

  constructor() {
    this.profile.ensureLoaded();
    this.dashboard.ensureCategories();
    this.display.load();

    const unsavedWork = this.unsavedWork;
    if (unsavedWork) {
      const source = {
        editedRowIds: computed(() => Object.keys(this.ledger.trendEditDrafts()).filter((transactionId) => {
          const row = this.dashboard.findOwnRow(transactionId);
          return row !== null && this.hasPendingTrendEdit(row);
        })),
        typedEntry: this.manualEntry.typed,
        receipt: computed(() => this.uploadingReceipt() || this.receiptReading() !== null),
        writing: computed(() => (
          this.savingTrendChanges()
          || this.deletingTrendTransactionId() !== null
          || this.advanceBusy()
          || this.registeringReceipt()
          || this.manualEntry.sending()
          || this.dashboard.savingCategory()
        )),
      };
      unsavedWork.attach(source);
      inject(DestroyRef).onDestroy(() => unsavedWork.detach(source));
    }

    effect(() => {
      if (!this.display.showShared() && this.selectedTrendScope() === 'share') {
        this.selectedTrendScope.set('mine');
      }
    }, { allowSignalWrites: true });

    effect(() => {
      const monthKey = this.conditions.month();
      const scope = this.conditions.displayScope();
      if (!this.conditions.ledgerOwnerKnown()) {
        return;
      }
      this.dashboard.ensureLedgerTransactions(monthKey, scope, this.conditions.ledgerOwner());
    }, { allowSignalWrites: true });

    effect(() => {
      const pages = this.pageCount();
      if (this.pageIndex() > pages - 1) {
        this.pageIndex.set(0);
      }
    }, { allowSignalWrites: true });

    const destroyRef = inject(DestroyRef);
    afterNextRender(() => {
      const box = this.ledgerBox()?.nativeElement;
      const host = this.entryHost()?.nativeElement;
      if (!box || !host) return;
      this.ledgerHidden.set(box.offsetParent === null);
      const observer = new ResizeObserver(() => this.settleAfterSwitch());
      observer.observe(box);
      observer.observe(host);
      destroyRef.onDestroy(() => observer.disconnect());
    });
  }

  protected readonly ledgerLoading = computed(() => (
    this.dashboard.isLedgerMonthLoading(this.conditions.month(), this.conditions.displayScope(), this.conditions.ledgerOwner())
  ));

  protected toggleSelectedDay(cell: HeatmapCell): void {
    if (!cell.inCurrentMonth || !cell.key) {
      return;
    }
    this.conditions.patch({ day: this.selectedDay() === cell.key ? null : cell.key });
    this.pageIndex.set(0);
  }

  protected clearSelectedDay(): void {
    this.conditions.patch({ day: null });
    this.pageIndex.set(0);
  }

  protected setCategoryFilter(category: string): void {
    this.conditions.patch({ category: category || null });
    this.pageIndex.set(0);
  }

  protected setOriginFilter(origin: TransactionOrigin | ''): void {
    this.originFilter.set(origin);
    this.pageIndex.set(0);
  }

  protected setUnclassifiedOnly(on: boolean): void {
    this.unclassifiedOnly.set(on);
    this.pageIndex.set(0);
  }

  protected onEntryOpened(): void {
    this.entryOpen.set(true);
    this.doorAwaitsFocus.set(false);
  }

  protected onEntryClosed(): void {
    this.entryOpen.set(false);
    this.doorAwaitsFocus.set(true);
    this.settleAfterSwitch();
  }

  private settleAfterSwitch(): void {
    const box = this.ledgerBox()?.nativeElement;
    const host = this.entryHost()?.nativeElement;
    if (!box?.isConnected || !host) {
      return;
    }
    const hidden = box.offsetParent === null;
    const shown = host.offsetParent !== null;
    const switched = hidden !== this.ledgerHidden();
    const opened = shown && !this.entryShown();
    this.ledgerHidden.set(hidden);
    this.entryShown.set(shown);
    if (shown && (opened || switched)) {
      this.bringEntryIntoView(opened || hidden);
    }
    if (!hidden && this.doorAwaitsFocus()) {
      this.doorAwaitsFocus.set(false);
      this.entryDoor()?.nativeElement.focus();
    }
  }

  private bringEntryIntoView(head: boolean): void {
    const host = this.entryHost()?.nativeElement;
    const form = host?.lastElementChild;
    if (!host || !form) {
      return;
    }
    const rect = form.getBoundingClientRect();
    const readable = head
      ? rect.top >= STICKY_HEADER_HEIGHT && rect.top <= window.innerHeight / 2
      : rect.top < window.innerHeight && rect.bottom > STICKY_HEADER_HEIGHT;
    if (!readable) {
      host.scrollIntoView({ block: 'start', behavior: 'instant' });
    }
  }

  protected toggleSort(): void {
    this.sortDescending.update((descending) => !descending);
  }

  protected goToPage(index: number): void {
    this.pageIndex.set(Math.max(0, Math.min(index, this.pageCount() - 1)));
  }

  protected setPageSize(size: number): void {
    this.pageSize.set(Number(size) || 20);
    this.pageIndex.set(0);
  }

  private haystack(row: TrendTransactionRow): string {
    return [
      row.transactionId,
      row.merchant,
      row.merchantNormalized,
      row.category,
      row.categorySource,
      row.source,
      row.sourceRecordId,
      row.usageDate,
      row.dateKey,
      row.needsReview ? 'review' : '',
    ].join(' ').toLowerCase();
  }


  private buildHeatmapCells(
    monthKey: string,
    rows: Array<{ dateKey: string; amount: number }>,
  ): HeatmapCell[] {
    const firstDay = firstDayOf(monthKey);
    const month = firstDay.getMonth();
    const days = daysInMonth(monthKey);
    const today = currentDate();
    const lastDay = new Date(firstDay);
    lastDay.setDate(days);
    const leading = firstDay.getDay();
    const trailing = 6 - lastDay.getDay();
    const totalsByDate = new Map<string, number>();

    for (const row of rows) {
      const key = row.dateKey;
      totalsByDate.set(key, (totalsByDate.get(key) ?? 0) + row.amount);
    }

    const cells: HeatmapCell[] = [];
    const start = new Date(firstDay);
    start.setDate(1 - leading);
    const end = new Date(firstDay);
    end.setDate(days + trailing);
    const thresholds = this.heatmapThresholds(Array.from(totalsByDate.values()));

    for (const cursor = new Date(start); cursor <= end; cursor.setDate(cursor.getDate() + 1)) {
      const key = this.dateKey(cursor);
      const amount = totalsByDate.get(key) ?? 0;
      cells.push({
        key,
        dayNumber: cursor.getDate(),
        amount,
        intensity: this.heatmapIntensity(amount, thresholds),
        inCurrentMonth: cursor.getMonth() === month,
        isToday: this.dateKey(cursor) === this.dateKey(today),
      });
    }

    return cells;
  }

  private heatmapThresholds(dailyTotals: number[]): number[] {
    const spendingDays = dailyTotals.filter((amount) => amount > 0).sort((a, b) => a - b);
    if (spendingDays.length === 0) {
      return [];
    }
    return [0.2, 0.4, 0.6, 0.8].map((quantile) => {
      const position = Math.ceil(quantile * spendingDays.length) - 1;
      return spendingDays[Math.min(Math.max(position, 0), spendingDays.length - 1)];
    });
  }

  private heatmapIntensity(amount: number, thresholds: number[]): number {
    if (amount <= 0) {
      return 0;
    }
    const step = thresholds.filter((threshold) => amount > threshold).length;
    return step / (HEATMAP_STEPS - 1);
  }

  protected cellBackground(cell: HeatmapCell): string {
    if (cell.amount <= 0) {
      return cell.inCurrentMonth
        ? 'var(--color-surface)'
        : 'var(--color-surface-container)';
    }
    const alpha = (0.18 + cell.intensity * 0.72).toFixed(2);
    return `rgba(var(--color-primary-rgb), ${alpha})`;
  }

  protected shortCurrencyParts(amount: number): { figure: string; unit: string } {
    const label = formatShortYen(amount);
    return { figure: label.slice(0, -1), unit: label.slice(-1) };
  }

  protected formatCurrency(amount: number): string {
    return formatYen(amount);
  }

  protected categoryLabel(category: string): string {
    return this.dashboard.formatCategoryLabel(category);
  }

  protected statusLabel(value: '確定' | '未確定'): string {
    return value === '確定' ? this.copy.status.confirmed : this.copy.status.pending;
  }

  protected monthlyUsageLabel(monthLabel: string): string {
    return `${monthLabel}の利用額`;
  }

  protected personLabel(value: string): string {
    return this.profile.displayName(value === 'her' ? 'partner' : 'me');
  }

  protected methodLabel(value: string): string {
    if (value === 'rule') return this.copy.review.methodValues.rule;
    if (value === 'ai') return this.copy.review.methodValues.ai;
    if (value === 'manual') return this.copy.review.methodValues.manual;
    return value;
  }

  protected isoDatePart(value: string): string {
    return value.slice(0, 10);
  }

  protected timePart(value: string): string {
    return value.includes('T') ? value.slice(11, 16) : '';
  }

  protected weekdayLabel(dateKey: string): string {
    return toWeekdayLabel(dateKey);
  }

  protected weekdayColor(dateKey: string): string | null {
    const weekday = this.weekdayLabel(dateKey);
    if (weekday === '土') return 'var(--color-weekday-saturday)';
    if (weekday === '日') return 'var(--color-weekday-sunday)';
    return null;
  }

  protected displayedScope(row: TrendTransactionRow): RowDivision {
    return this.dashboard.getDisplayedScope(row);
  }

  protected hasPendingScopeChange(row: TrendTransactionRow): boolean {
    return this.dashboard.hasPendingScopeChange(row);
  }

  protected showHeatmapTooltip(cellKey: string, event: MouseEvent): void {
    this.hoveredHeatmapDate.set(cellKey);
    const target = event.currentTarget as HTMLElement | null;
    const container = target?.closest('.heatmap-box') as HTMLElement | null;
    if (!target || !container) {
      return;
    }
    const containerRect = container.getBoundingClientRect();
    const targetRect = target.getBoundingClientRect();
    const tooltipWidth = 320;
    const margin = 12;
    const centerX = targetRect.left - containerRect.left + targetRect.width / 2;
    const x = Math.min(
      Math.max(centerX, margin + tooltipWidth / 2),
      containerRect.width - margin - tooltipWidth / 2,
    );
    const y = targetRect.top - containerRect.top;
    this.heatmapHoverPosition.set({ x, y });
  }

  protected hideHeatmapTooltip(): void {
    this.hoveredHeatmapDate.set(null);
    this.heatmapHoverPosition.set(null);
  }

  private isValidMonthKey(value: string): boolean {
    return /^\d{4}-\d{2}$/.test(value);
  }

  protected openInlineCategoryEditor(transactionId: string, category: string, scope: DashboardScopeKey, merchantLearnable: boolean): void {
    this.inlineCategoryState.set({ transactionId, category, scope, learnable: merchantLearnable, remember: false });
  }

  protected rememberOffered(state: InlineCategoryState): boolean {
    return state.learnable && this.dashboard.isLearnableCategory(state.category);
  }

  protected closeInlineCategoryEditor(): void {
    this.inlineCategoryState.set(null);
  }

  protected updateInlineCategoryField(category: string): void {
    const current = this.inlineCategoryState();
    if (!current) return;
    const next = { ...current, category };
    this.inlineCategoryState.set({ ...next, remember: next.remember && this.rememberOffered(next) });
  }

  protected updateInlineRemember(remember: boolean): void {
    const current = this.inlineCategoryState();
    if (!current) return;
    this.inlineCategoryState.set({ ...current, remember: remember && this.rememberOffered(current) });
  }

  protected saveInlineCategory(): void {
    const current = this.inlineCategoryState();
    if (!current) return;
    const sentFrom = this.ledger.trendEditDrafts()[current.transactionId]?.category
      ?? this.dashboard.findOwnRow(current.transactionId)?.apiCategory
      ?? '';
    this.dashboard.updateTransactionCategory(current.scope, current.transactionId, current.category, () => {
      this.ledger.rebaseCategory(current.transactionId, sentFrom, current.category);
    }, this.rememberOffered(current) && current.remember);
    this.inlineCategoryState.set(null);
  }

  protected trendDraft(row: TrendTransactionRow): TrendEditDraft {
    return this.ledger.trendEditDrafts()[row.transactionId] ?? this.toTrendEditDraft(row);
  }


  protected isTrendEditing(transactionId: string): boolean {
    return !!this.ledger.trendEditingRows()[transactionId];
  }

  protected editsFields(row: TrendTransactionRow): boolean {
    return this.isTrendEditing(row.transactionId) && !row.advanceGroupId;
  }

  protected shownAmount(row: TrendTransactionRow): number {
    if (row.advanceTotal != null && row.advanceMembers != null) {
      return advanceAmountShown(row.signedAmount, row.advanceTotal, row.advanceMembers);
    }
    return withSignOf(row.signedAmount, this.trendDraft(row).amount ?? magnitudeOf(row.signedAmount));
  }

  protected toggleTrendEdit(row: TrendTransactionRow): void {
    if (!this.isTrendEditing(row.transactionId) && this.cardMovable(row)) {
      this.cards.ensureLoaded();
    }
    this.ledger.toggleEditing(row.transactionId);
  }

  private cardMovable(row: TrendTransactionRow): boolean {
    return row.isManual && !row.advanceGroupId && row.cardId !== null;
  }

  protected rowCardChoices(row: TrendTransactionRow): ReadonlyArray<{ card_id: string; label: string }> {
    const offered = (this.cards.options() ?? []).map(({ card_id, label }) => ({ card_id, label }));
    if (row.cardId === null || offered.some((card) => card.card_id === row.cardId)) {
      return offered;
    }
    return [...offered, { card_id: row.cardId, label: row.cardLabel ?? row.source }];
  }

  protected rowCardEditable(row: TrendTransactionRow): boolean {
    return this.editsFields(row) && this.cardMovable(row) && this.rowCardChoices(row).length > 1;
  }

  protected cardCellText(row: TrendTransactionRow): string {
    const chosen = this.trendDraft(row).cardId;
    if (chosen === row.cardId) {
      return row.source;
    }
    return this.cards.options()?.find((card) => card.card_id === chosen)?.label ?? row.source;
  }

  protected updateTrendEditField(
    row: TrendTransactionRow,
    field: keyof TrendEditDraft,
    value: string | number | null,
  ): void {
    const current = this.trendDraft(row);
    const normalized = field === 'amount' ? (value === null || value === '' ? null : Number(value)) : value;
    this.ledger.edit(row.transactionId, { ...current, [field]: normalized });
  }

  protected hasPendingTrendEdit(row: TrendTransactionRow): boolean {
    const draft = this.ledger.trendEditDrafts()[row.transactionId];
    if (!draft) return false;
    const original = this.toTrendEditDraft(row);
    return draft.merchant !== original.merchant
      || draft.cardId !== original.cardId
      || draft.category !== original.category
      || draft.amount !== original.amount;
  }

  protected advanceConvertPayer(row: TrendTransactionRow): string {
    return this.advanceConvertPayers()[row.transactionId] ?? this.display.selfUserId();
  }

  protected setAdvanceConvertPayer(row: TrendTransactionRow, userId: string): void {
    this.advanceConvertPayers.update((current) => ({ ...current, [row.transactionId]: userId }));
  }

  protected convertTrendToAdvance(row: TrendTransactionRow): void {
    if (this.advanceBusy() || !row.isManual || row.advanceGroupId) return;
    this.advanceBusy.set(true);
    this.clearTrendMutationMessage();
    const months = writtenMonths([row.usageDate]);
    this.api.convertToAdvance(row.transactionId, this.advanceConvertPayer(row)).pipe(
      finalize(() => this.advanceBusy.set(false)),
    ).subscribe({
      next: () => {
        this.trendMutationMessage.set('立て替えにしました。');
        this.ledger.land(months, [row.transactionId]);
      },
      error: (error) => this.setTrendMutationError(error, '立て替えにできませんでした。'),
    });
  }

  protected revertTrendAdvance(row: TrendTransactionRow): void {
    if (this.advanceBusy() || !row.advanceGroupId) return;
    this.advanceBusy.set(true);
    this.clearTrendMutationMessage();
    const months = writtenMonths([row.usageDate]);
    this.api.revertAdvance(row.advanceGroupId).pipe(
      finalize(() => this.advanceBusy.set(false)),
    ).subscribe({
      next: (answer) => {
        this.trendMutationMessage.set('立て替えをやめました。');
        this.ledger.land(months, [row.transactionId, answer.source_transaction_id]);
      },
      error: (error) => this.setTrendMutationError(error, '立て替えをやめられませんでした。'),
    });
  }

  protected householdMembers(): { userId: string; label: string }[] {
    return householdMembers(this.display, this.profile);
  }

  protected openPhotoPicker(): void {
    if (this.uploadingReceipt() || this.registeringReceipt()) return;
    this.receiptFileInput()?.nativeElement.click();
  }

  protected stageReceiptCategory(line: ReceiptLineItem, category: string): void {
    if (this.uploadingReceipt() || this.registeringReceipt()) return;
    this.receiptCategoryEdits.update((edits) => {
      const next = { ...edits };
      if (category === (line.category ?? 'uncategorized')) {
        delete next[line.line_number];
      } else {
        next[line.line_number] = category;
      }
      return next;
    });
  }

  protected stagedReceiptCorrections(): ReceiptLineItemCorrection[] {
    return Object.entries(this.receiptCategoryEdits())
      .map(([lineNumber, category]) => ({ line_number: Number(lineNumber), category }))
      .sort((left, right) => left.line_number - right.line_number);
  }

  protected onReceiptChosen(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (this.uploadingReceipt() || this.registeringReceipt()) return;
    if (!file) return;
    this.receiptError.set('');
    this.rereadableReceiptId.set('');
    this.uploadingReceipt.set(true);
    this.api.uploadReceipt(file).pipe(
      finalize(() => this.uploadingReceipt.set(false)),
    ).subscribe({
      next: (reading) => {
        this.ledger.reread(writtenMonths([reading.usage_date]));
        this.showReceiptReading(reading);
      },
      error: (error) => this.setReceiptError(error),
    });
  }

  protected rereadReceipt(): void {
    const receiptId = this.rereadableReceiptId();
    if (!receiptId || this.uploadingReceipt() || this.registeringReceipt()) return;
    this.receiptError.set('');
    this.uploadingReceipt.set(true);
    this.api.rereadReceipt(receiptId).pipe(
      finalize(() => this.uploadingReceipt.set(false)),
    ).subscribe({
      next: (reading) => {
        this.ledger.reread(writtenMonths([reading.usage_date]));
        this.showReceiptReading(reading);
      },
      error: (error) => this.setReceiptError(error),
    });
  }

  protected dismissReceipt(): void {
    if (this.uploadingReceipt() || this.registeringReceipt()) return;
    this.receiptReading.set(null);
    this.receiptCategoryEdits.set({});
    this.receiptError.set('');
    this.rereadableReceiptId.set('');
  }

  protected registerReceipt(): void {
    const reading = this.receiptReading();
    if (!reading || this.registeringReceipt() || this.uploadingReceipt()) return;
    const corrections = this.stagedReceiptCorrections();
    const months = writtenMonths([reading.usage_date]);
    this.registeringReceipt.set(true);
    const confirm = () => this.api.registerReceipt(reading.receipt_id).pipe(
      finalize(() => this.registeringReceipt.set(false)),
    ).subscribe({
      next: () => {
        this.registeringReceipt.set(false);
        if (this.receiptReading()?.receipt_id === reading.receipt_id) {
          this.dismissReceipt();
        }
        this.trendMutationMessage.set('レシートを登録しました。');
        this.ledger.land(months);
      },
      error: (error) => {
        this.setReceiptError(error);
        if (corrections.length > 0) this.ledger.reread(months);
      },
    });
    if (corrections.length === 0) {
      confirm();
      return;
    }
    this.api.correctReceiptLineItems(reading.receipt_id, corrections).subscribe({
      next: () => confirm(),
      error: (error) => {
        this.registeringReceipt.set(false);
        this.setReceiptError(error);
      },
    });
  }

  private showReceiptReading(reading: ReceiptReading): void {
    if (this.receiptReading() !== null && Object.keys(this.receiptCategoryEdits()).length > 0) {
      this.receiptError.set('直している確認があるため、新しいレシートは表示できません。確認をやめてから、もう一度選んでください。');
      return;
    }
    this.receiptReading.set(reading);
    this.receiptCategoryEdits.set({});
    this.rereadableReceiptId.set('');
  }

  private setReceiptError(error: unknown): void {
    const body = (error as { error?: { detail?: unknown } } | null)?.error?.detail;
    if (body && typeof body === 'object') {
      const detail = body as { message?: string; receipt_id?: string };
      this.receiptError.set(detail.message || 'レシートを読み取れなかった');
      this.rereadableReceiptId.set(detail.receipt_id || '');
      return;
    }
    this.receiptError.set(typeof body === 'string' ? body : 'レシートを処理できませんでした');
  }

  protected saveTrendChanges(): void {
    if (this.selectedTrendPendingChangeCount() === 0 || this.savingTrendChanges()) return;
    const changedRows = this.selectedTrendTransactions().filter(
      (row) => this.hasPendingScopeChange(row) || this.hasPendingTrendEdit(row),
    );
    const editedRows = changedRows.filter((row) => this.hasPendingTrendEdit(row));
    const edits: Array<{ row: TrendTransactionRow; draft: TrendEditDraft; amount: number }> = [];
    const refusals: string[] = [];
    for (const row of editedRows) {
      const checked = this.checkedTrendDraft(row);
      if ('refusal' in checked) {
        refusals.push(checked.refusal);
        continue;
      }
      edits.push({ row, ...checked });
    }
    if (refusals.length > 0) {
      const refusal = refusals.join(' / ');
      this.trendMutationError.set(true);
      this.trendMutationMessage.set(refusal);
      this.dashboard.notifyChangesFailed(refusal);
      return;
    }
    const movedRows = changedRows.filter((row) => this.dashboard.hasPendingScopeChange(row));
    const overrideItems: TransactionOverrideBulkItem[] = [];
    const manualRequests = edits.flatMap(({ row, draft, amount }) => {
      if (row.isManual) {
        const payload: ManualTransactionUpdatePayload = {
          ...(draft.cardId && draft.cardId !== row.cardId ? { card_id: draft.cardId } : {}),
          amount,
          merchant: draft.merchant.trim(),
          ...(draft.category ? { category: draft.category } : {}),
        };
        return [this.api.updateManualTransaction(row.transactionId, payload)];
      }
      const payload: TransactionUpsertPayload = {
        usage_date: row.usageDate,
        amount: withSignOf(row.signedAmount, amount),
        merchant: draft.merchant.trim(),
        ...(draft.category ? { category: draft.category } : {}),
      };
      overrideItems.push({ transaction_id: row.transactionId, ...payload });
      return [];
    });
    const contentRequests = [
      ...(overrideItems.length > 0 ? [this.api.updateTransactionOverridesBulk(overrideItems)] : []),
      ...manualRequests,
    ];
    const refileItems = movedRows.map((row) => this.dashboard.refileItem(row, this.displayedScope(row)));
    const sentRows = new Set(editedRows.map((row) => row.transactionId));
    const sentDrafts = this.ledger.trendEditDrafts();
    const months = writtenMonths(changedRows.map((row) => row.usageDate));
    let contentSaved = false;
    let moveSent = false;
    const save$ = (contentRequests.length > 0 ? forkJoin(contentRequests) : of([])).pipe(
      tap(() => {
        contentSaved = contentRequests.length > 0;
        this.ledger.settleSent(sentRows, sentDrafts);
      }),
      concatMap(() => {
        moveSent = refileItems.length > 0;
        return moveSent ? this.api.refileTransactions(refileItems) : of(null);
      }),
    );
    const sentScopes = Object.fromEntries(movedRows
      .map((row) => [row.transactionId, { scope: this.displayedScope(row), before: row.apiScope === null ? null : this.dashboard.divisionOf(row) }]));

    this.savingTrendChanges.set(true);
    this.clearTrendMutationMessage();
    save$.pipe(
      finalize(() => this.savingTrendChanges.set(false)),
    ).subscribe({
      next: () => {
        this.dashboard.settleSentScopes(sentScopes);
        this.trendMutationMessage.set('明細の変更を保存しました。');
        this.ledger.land(months);
      },
      error: (error) => {
        if (moveSent && isRowMovedRefusal(error)) {
          this.dashboard.dropRefusedScopes(sentScopes);
          this.trendMutationError.set(true);
          this.trendMutationMessage.set(UI_COPY.common.rowsMovedByOthers);
          this.dashboard.notifyChangesFailed(UI_COPY.common.rowsMovedByOthers);
          this.ledger.reread(months);
          return;
        }
        this.setTrendMutationError(error);
        if (contentSaved) {
          this.ledger.reread(months);
        }
      },
    });
  }

  protected saveScopeChanges(rows: Array<{ id: number; transactionId: string; scope: DashboardScopeKey; usageDate: string; signedAmount: number; merchant: string; category: string }>): void {
    this.dashboard.savePendingScopeChanges(rows);
  }

  private toTrendEditDraft(row: TrendTransactionRow): TrendEditDraft {
    return {
      merchant: row.merchant,
      cardId: row.cardId,
      category: row.apiCategory ?? '',
      amount: magnitudeOf(row.signedAmount),
    };
  }

  private toApiScope(scope: DashboardScopeKey): 'shared' | 'personal' {
    return apiScopeOf(scope);
  }

  private clearTrendMutationMessage(): void {
    this.trendMutationMessage.set('');
    this.trendMutationError.set(false);
  }

  private setTrendMutationError(error: any, fallback = '明細の変更を保存できませんでした。'): void {
    this.trendMutationError.set(true);
    const detail = error?.error?.detail;
    this.trendMutationMessage.set(typeof detail === 'string' && detail.trim() !== '' ? detail : fallback);
    this.dashboard.notifyChangesFailed();
  }

  private checkedTrendDraft(row: TrendTransactionRow): { draft: TrendEditDraft; amount: number } | { refusal: string } {
    const draft = this.trendDraft(row);
    const name = this.refusedRowName(row);
    const reasons: string[] = [];
    const merchant = merchantMessage(merchantProblem(draft.merchant));
    if (merchant) {
      reasons.push(`${name}の利用先: ${merchant}`);
    }
    const amount = draft.amount;
    const amountReason = amount === null
      ? storedAmountMessage('empty')
      : row.isManual ? amountMessage(amountProblem(amount)) : storedAmountMessage(storedAmountProblem(amount));
    if (amountReason) {
      reasons.push(`${name}の金額: ${amountReason}`);
    }
    if (reasons.length > 0 || amount === null) {
      return { refusal: reasons.join(' / ') };
    }
    return { draft, amount };
  }

  private refusedRowName(row: TrendTransactionRow): string {
    const merchant = row.merchant.trim();
    if (merchant) {
      return merchant;
    }
    const [, month, day] = row.dateKey.split('-');
    return month && day ? `利用先のない明細（${Number(month)}/${Number(day)}）` : '利用先のない明細';
  }

  protected deleteTrendManualTransaction(row: TrendTransactionRow): void {
    if (!row.isManual || this.deletingTrendTransactionId() !== null) return;
    const isAdvance = !!row.advanceGroupId;
    const what = isAdvance
      ? `立て替え「${row.merchant}」を取り消します。世帯人数ぶんの明細がまとめて消えます。よろしいですか？`
      : `手動明細「${row.merchant}」を削除します。よろしいですか？`;
    if (!window.confirm(what)) return;
    this.deletingTrendTransactionId.set(row.transactionId);
    this.clearTrendMutationMessage();
    const months = writtenMonths([row.usageDate]);
    const request: Observable<unknown> = isAdvance
      ? this.api.cancelAdvance(row.advanceGroupId!)
      : this.api.deleteManualTransaction(row.transactionId);
    request.pipe(
      finalize(() => this.deletingTrendTransactionId.set(null)),
    ).subscribe({
      next: () => {
        this.trendMutationMessage.set(isAdvance ? '立て替えを取り消しました。' : '手動明細を削除しました。');
        this.ledger.land(months, [row.transactionId]);
      },
      error: (error) => this.setTrendMutationError(
        error, isAdvance ? '立て替えを取り消せませんでした。' : '手動明細を削除できませんでした。',
      ),
    });
  }

  private dateKey(value: Date): string {
    return toDateKey(value);
  }
}
