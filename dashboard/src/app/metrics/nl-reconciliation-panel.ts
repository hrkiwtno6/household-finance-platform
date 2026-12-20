import {
  Component,
  DestroyRef,
  ElementRef,
  HostListener,
  computed,
  effect,
  inject,
  linkedSignal,
  output,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { timeout } from 'rxjs';
import type { Subscription } from 'rxjs';

import { ApiService } from '../core/api';
import type {
  NlFormatCheckResult,
  NlReconciliationGroup,
  NlReconciliationResult,
  PlanApplication,
  PlanChange,
  PlanView,
} from '../core/api';
import type { DashboardScopeKey } from '../core/dashboard-model';
import { DashboardService } from '../core/dashboard.service';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { filingIsPossible } from '../shared/scope-control';
import { ScopeSaveBarComponent } from '../shared/scope-save-bar';
import { ScopeSelectComponent } from '../shared/scope-select';
import { UiButtonComponent } from '../shared/ui-button';
import { MAX_MERCHANT_LENGTH, merchantProblem, normalizedMerchant } from '../shared/merchant-name';
import { isSecondPress } from '../shared/second-press';
import type { MerchantProblem } from '../shared/merchant-name';
import {
  MIXED_MONTHS_SHOWN,
  NEAR_CANDIDATES_SHOWN,
  READ_FAILED,
  additionsMayResend,
  afterShown,
  clampPage,
  dayDiffLabel,
  describeAdditionsAdded,
  describeAdditionsFailure,
  describeStatementFailure,
  existingDateTime,
  fileTooLarge,
  formatCheckRows,
  isRenderablePlan,
  nearDecisionLabel,
  pageCount,
  pageOf,
  paging,
  reasonLabel,
  rowMarks,
  scopeLabel,
  signedYen,
  toReconciliationView,
} from './nl-reconciliation-view';
import type {
  AdditionsFailure,
  ReconciliationGroupView,
  ReconciliationKind,
  ReconciliationNear,
  StatementFailure,
} from './nl-reconciliation-view';
import {
  consentChange,
  consentReady,
  consentState,
  decisionsOffered,
  deleteRowsSeen,
  describeChangeFailure,
  nearDecisionChange,
  pairingChange,
  pairingReady,
  pairingSlots,
  resetChange,
} from './nl-reconciliation-decisions';
import type { NearDecision } from './nl-reconciliation-decisions';
import {
  APPLY_UNKNOWN,
  affectedUsageMonths,
  applyBlock,
  applyHint,
  describeApplyFailure,
  isApplyResult,
  planApplication,
  resultExceptions,
  resultSummary,
  retryDelaySeconds,
} from './nl-reconciliation-apply';
import { scopeBreakdown, scopeEditable, scopeEditableCount, scopeShown } from './nl-reconciliation-draft';
import type { ScopeDraft } from './nl-reconciliation-draft';
import {
  EDITS_PER_REQUEST,
  deleteToggleStaged,
  editCount,
  editsChange,
  merchantEditable,
  merchantRewrites,
  rebaseEdits,
  rowEditState,
  stageEditScope,
  stageIncluded,
  stageMerchant,
  stageNewEditScopes,
  toggleOffered,
} from './nl-reconciliation-edits';
import type { PlanEdits } from './nl-reconciliation-edits';
import { droppedFile, fileSizeLabel, importStep } from './nl-reconciliation-intake';
import { NlReconciliationMerchantInputComponent } from './nl-reconciliation-merchant-input';
import { NlReconciliationPickerComponent } from './nl-reconciliation-picker';
import { NlReconciliationStepsComponent } from './nl-reconciliation-steps';

export interface NlReconciliationApplied {
  paymentMonth: string;
  usageMonths: string[];
}

const APPLY_DELETES_SHOWN = 50;
const APPLY_MERCHANTS_SHOWN = 50;
const APPLY_RETRIES = 3;
const APPLY_SETTLE_WAIT_MS = 4000;
const APPLY_TIMEOUT_MS = 30_000;
const RESULT_TIMEOUT_MS = 20_000;
const ADDITIONS_TIMEOUT_MS = 30_000;
const ADDITIONS_UNSUPPORTED = 'このブラウザでは行を追加できません。';
const LEDGER_NOT_REREAD = '明細を読み直せませんでした。画面を読み込み直してください。';
const APPLIED_AFTER_CLOSE = '月次の請求明細を登録しました。';
const PLAN_NOT_USABLE = 'this reconciliation plan can no longer be used';

interface EditState {
  planId: string | null;
  edits: PlanEdits | null;
  lost: number;
  open: Readonly<Record<string, string>>;
  problems: Readonly<Record<string, MerchantProblem>>;
}

const NO_EDITS: EditState = { planId: null, edits: null, lost: 0, open: {}, problems: {} };

const MERCHANT_PROBLEMS: Record<MerchantProblem, string> = {
  blank: '店名を入力してください',
  'too-long': `${MAX_MERCHANT_LENGTH}文字以内で入力してください`,
  control: '改行やタブなどの制御文字は使えません',
  malformed: '使えない文字が含まれています',
};

const TOGGLE_LABELS: Partial<Record<ReconciliationKind, { cancel: string; restore: string }>> = {
  update: { cancel: '更新しない', restore: '更新する' },
  delete: { cancel: '削除しない', restore: '削除する' },
  unchanged: { cancel: '取消に戻す', restore: '取消をやめる' },
};

const TOGGLE_PENDING: Partial<Record<ReconciliationKind, { cancelled: string; restored: string }>> = {
  update: { cancelled: '更新しません（未保存）', restored: '更新します（未保存）' },
  delete: { cancelled: '削除しません（未保存）', restored: '削除します（未保存）' },
  unchanged: { cancelled: '取消に戻します（未保存）', restored: '取消をやめます（未保存）' },
};

function rowsWithEdits(edits: PlanEdits | null): string[] {
  return edits ? [...Object.keys(edits.scopes), ...Object.keys(edits.merchants), ...Object.keys(edits.included)] : [];
}

function operationOf(plan: PlanView, operationId: string) {
  for (const group of plan.groups) {
    for (const operation of group.operations) {
      if (operation.operation_id === operationId) {
        return operation;
      }
    }
  }
  return null;
}

function withoutMissing<T>(record: Readonly<Record<string, T>>, kept: Readonly<Record<string, unknown>>): Record<string, T> {
  return Object.fromEntries(Object.entries(record).filter(([key]) => Object.hasOwn(kept, key)));
}

function rebasedState(plan: PlanView | null, previous: EditState | null): EditState {
  if (!plan) {
    return NO_EDITS;
  }
  if (!previous || previous.planId !== plan.plan_id) {
    return { ...NO_EDITS, planId: plan.plan_id };
  }
  const rebased = rebaseEdits(plan, previous.edits, decisionsOffered(plan));
  const open: Record<string, string> = {};
  let closed = 0;
  for (const [operationId, text] of Object.entries(previous.open)) {
    const operation = decisionsOffered(plan) ? operationOf(plan, operationId) : null;
    if (operation && rowEditState(operation, rebased.edits).merchantEditable) {
      open[operationId] = text;
    } else if (!rowsWithEdits(previous.edits).includes(operationId)) {
      closed += 1;
    }
  }
  return {
    planId: plan.plan_id,
    edits: rebased.edits,
    lost: rebased.lost + closed,
    open,
    problems: withoutMissing(previous.problems, open),
  };
}

function scopeSide(
  operationId: string,
  planScope: string | null,
  draft: ScopeDraft | null,
): { side: DashboardScopeKey | null; pending: boolean } {
  const shown = scopeShown(operationId, planScope, draft);
  return {
    side: shown.scope === 'shared' ? 'share' : shown.scope === 'personal' ? 'mine' : null,
    pending: shown.pending,
  };
}

interface SentApplication {
  planId: string;
  months: NlReconciliationApplied;
  announced: boolean;
  unknown: boolean;
  finished: boolean;
  absences: number;
}

interface Rendering {
  planId: string;
  version: number;
  fingerprint: string;
}

function renderingOf(plan: PlanView): Rendering {
  return { planId: plan.plan_id, version: plan.preview_version, fingerprint: plan.effect_fingerprint };
}

function sameRendering(left: Rendering, right: Rendering): boolean {
  return left.planId === right.planId && left.version === right.version && left.fingerprint === right.fingerprint;
}

function canMakeKey(): boolean {
  return typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function';
}

type RowSectionKey = ReconciliationKind;
type GroupSectionKey = 'needs-choice' | 'held';
type SectionKey = RowSectionKey | GroupSectionKey | 'held-lines' | 'skipped-lines';

const ROW_SECTIONS: readonly { key: RowSectionKey; label: string; open: boolean }[] = [
  { key: 'create', label: '新規', open: true },
  { key: 'update', label: '更新', open: true },
  { key: 'delete', label: '削除', open: true },
  { key: 'unchanged', label: '変更なし', open: false },
];

const FIRST_PAGES: Record<SectionKey, number> = {
  create: 0,
  update: 0,
  delete: 0,
  unchanged: 0,
  'needs-choice': 0,
  held: 0,
  'held-lines': 0,
  'skipped-lines': 0,
};

@Component({
  selector: 'app-nl-reconciliation-panel',
  standalone: true,
  imports: [
    NlReconciliationMerchantInputComponent, NlReconciliationPickerComponent, NlReconciliationStepsComponent,
    ScopeSaveBarComponent, ScopeSelectComponent, UiButtonComponent,
  ],
  styleUrl: './nl-reconciliation-panel.css',
  template: `
    <section class="nl-reconciliation" data-testid="nl-reconciliation-panel">
      <div class="nl-reconciliation__head">
        <p class="nl-reconciliation__eyebrow">利用分析</p>
        <h3>月次の請求明細の突合</h3>
      </div>

      <!--
        取り込み方（#541）。受け取り口は 1 つで、選んだファイルをどちらへ送るかだけが変わる。切り替えると、いま見せている
        ものと飛んでいるものを捨てる（同じファイルを選び直しても、新しい登録・新しい鍵になる）。応答待ちと、未保存の変更が
        あるあいだは切り替えられない。
      -->
      <fieldset class="nl-reconciliation__mode" data-testid="nl-reconciliation-mode" [disabled]="modeLocked()">
        <legend>取り込み方</legend>
        <label>
          <input
            type="radio"
            name="nl-reconciliation-mode"
            value="compare"
            [checked]="mode() === 'compare'"
            (change)="chooseMode('compare')"
          />
          確定版を突き合わせる
        </label>
        <label>
          <input
            type="radio"
            name="nl-reconciliation-mode"
            value="add"
            [checked]="mode() === 'add'"
            (change)="chooseMode('add')"
          />
          行を追加する
        </label>
      </fieldset>
      @if (mode() === 'compare' && leaveCount() > 0) {
        <p class="nl-reconciliation__note" data-testid="nl-reconciliation-mode-locked">
          保存していない変更があるあいだは、取り込み方を切り替えられません。
        </p>
      }
      @if (mode() === 'add') {
        <p class="nl-reconciliation__note" data-testid="nl-reconciliation-add-note">
          タブ区切りのファイルの各行を、新しい明細として追加します。既存の明細と同じ行が 1 行でもあれば、どの行も追加しません。
          追加した行は、この画面から取り消せません。
        </p>
      } @else {
        <app-nl-reconciliation-steps [step]="step()" />
      }

      <!--
        ファイルの受け取り口（「ファイルを選択」とドロップ, #423 段階 ②）。どちらも File を渡すだけで、番（登録の応答待ち・
        未保存の 1 度目の知らせ・4MB）と中身の読み出しは chooseFile が持つ。フォーマットは NL だけなので、選ぶ欄は置かず、
        文で言う。このファイルに他のカード名を書かないこと自体が検査されている。
      -->
      <app-nl-reconciliation-picker
        [disabled]="applyBusy()"
        [primary]="mode() === 'add' || step() === 'choose'"
        [mode]="mode()"
        [fileName]="chosen()?.name ?? null"
        [fileSize]="chosen()?.size ?? null"
        [dropProblem]="dropProblem()"
        (picked)="chooseFile($event)"
        (dropped)="dropFiles($event)"
      />
      @if (leaveNotice() === 'file') {
        <!-- 未保存の変更や、開いたままの入力欄があるまま、別のファイルが選ばれた。1 度目は切り替えず、ここで言う。 -->
        <p class="nl-reconciliation__error" role="alert" data-testid="nl-reconciliation-scope-leave">
          変更 {{ leaveCount() }} 件が保存されていません。もう一度操作すると、保存せずに進みます。
        </p>
      }

      @if (failure(); as failed) {
        <div class="nl-reconciliation__failure">
          <p class="nl-reconciliation__error" role="alert" data-testid="nl-reconciliation-error">
            {{ failed.message }}
          </p>
          @if (failed.fingerprint) {
            <details data-testid="nl-reconciliation-card-fingerprint">
              <summary>カードの識別子</summary>
              <code>{{ failed.fingerprint }}</code>
            </details>
          }
          @if (failed.months.length > 0) {
            <ul class="nl-reconciliation__months" data-testid="nl-reconciliation-mixed-months">
              @for (month of shownMonths(); track month.month) {
                <li>{{ month.month }}: {{ month.rows }} 行</li>
              }
            </ul>
            @if (moreMonths() > 0) {
              <p class="nl-reconciliation__note" data-testid="nl-reconciliation-mixed-months-more">
                ほか {{ moreMonths() }} か月
              </p>
            }
          }
        </div>
      }

      <!-- 行の追加（#541）の経過と結果。文は固定で、ファイルの値（日付・金額・店名）を出さない。 -->
      @if (adding()) {
        <p class="nl-reconciliation__note" role="status" data-testid="nl-reconciliation-adding">行を追加しています…</p>
      }
      @if (additionsAdded(); as added) {
        <p class="nl-reconciliation__added" role="status" data-testid="nl-reconciliation-added">{{ added }}</p>
      }
      @if (additionsFailure(); as refused) {
        <div class="nl-reconciliation__failure">
          <!-- 文が先頭。重複した行の一覧と「ほか N 行」は、同じ知らせの中に続ける。 -->
          <div class="nl-reconciliation__error" role="alert" data-testid="nl-reconciliation-error">
            <p>{{ refused.message }}</p>
            @if (refused.lines.length > 0) {
              <ul class="nl-reconciliation__months" data-testid="nl-reconciliation-duplicate-lines">
                @for (line of refused.lines; track $index) {
                  <li>{{ line }}</li>
                }
              </ul>
            }
            @if (refused.more) {
              <p>{{ refused.more }}</p>
            }
          </div>
          @if (additionsResend()) {
            <div class="nl-reconciliation__actions">
              <button type="button" appUiButton="primary" data-testid="nl-reconciliation-resend" (click)="resendAdditions()">
                もう一度送る
              </button>
            </div>
          }
        </div>
      }

      @if (format(); as checked) {
        <dialog class="nl-reconciliation__stage" data-testid="nl-reconciliation-format-result" open>
          <h4>形式チェックの結果</h4>
          <dl class="nl-reconciliation__checks">
            <!-- サーバの対と、サーバが言っていないときだけ足す行（formatCheckRows）。同じ行を 2 つ並べない。 -->
            @for (row of formatRows(checked); track $index) {
              <dt>{{ row.label }}</dt>
              <dd>{{ row.value }}</dd>
            }
          </dl>
          <p class="nl-reconciliation__note">
            「確認」を押すと、既存の明細と比べます。この時点では何も登録されません。
          </p>
          <div class="nl-reconciliation__actions">
            <button
              type="button"
              appUiButton="primary"
              data-testid="nl-reconciliation-confirm"
              [disabled]="working()"
              (click)="confirm()"
            >
              {{ comparing() ? '比較しています…' : '確認' }}
            </button>
            <button type="button" appUiButton data-testid="nl-reconciliation-format-cancel" (click)="close()">
              最初からやり直す
            </button>
          </div>
        </dialog>
      }

      @if (changeFailure(); as message) {
        <!-- 決定の保存が断られたとき。計画を消したあとも読めるように、結果の外に置く。 -->
        <div class="nl-reconciliation__failure">
          <p class="nl-reconciliation__error" role="alert" data-testid="nl-reconciliation-change-error">{{ message }}</p>
          @if (planDead()) {
            <div class="nl-reconciliation__actions">
              <button type="button" appUiButton="primary" data-testid="nl-reconciliation-recompare" [disabled]="working()" (click)="recompare()">
                比較し直す
              </button>
            </div>
          }
        </div>
      }

      @if (plan(); as shown) {
        <div class="nl-reconciliation__stage" data-testid="nl-reconciliation-result">
          <h4>既存の明細との比較</h4>
          <!--
            何と比べたのかを言う。比べる相手は自分の明細だけではなく、見えない明細も
            数に入っている。前の版が「登録先: あなたの名義」と言っていたのと同じ役目で、
            何を見せられているのかを知らないまま読ませない。
          -->
          <p class="nl-reconciliation__note" data-testid="nl-reconciliation-population-note">
            あなたのグループの明細と比べています。あなたに表示されない明細は、件数だけを数えています。
          </p>
          <!--
            理由の有無に関わらず、いつも言う。サーバが「適用できる」と返しても、この画面には
            登録の部品がまだ無い。言わないと、比較は出たのに登録する場所が無い画面になる。
            計画の期限は言わない: 別の比較を始めればその場で消えるので、「何時まで」は約束に
            ならない。ここで決めた内容を持つようになる段（B-1b）で、上限として言う。
          -->
          <p class="nl-reconciliation__notice" data-testid="nl-reconciliation-notice">
            ここに出ているのは比較の結果です。「登録する」を押すまで、明細は変わりません。
          </p>
          <p class="nl-reconciliation__statement" data-testid="nl-reconciliation-statement">
            {{ shown.statement.card_label }} ／ 支払月 {{ shown.statement.payment_month }} ／ 対象
            {{ shown.target.window_from }}〜{{ shown.target.window_to }}
          </p>
          <!-- 見るべき 4 つ（#423 段階 ②）。値はサーバの集計で、画面は足し引きしない。内訳は下の一覧。 -->
          <ul class="nl-reconciliation__headline" data-testid="nl-reconciliation-headline">
            <li data-testid="nl-reconciliation-headline-create">新規 <span>{{ shown.summary.create }}</span> 件</li>
            <li data-testid="nl-reconciliation-headline-update">更新 <span>{{ shown.summary.update }}</span> 件</li>
            <li data-testid="nl-reconciliation-headline-delete">削除 <span>{{ shown.summary.delete }}</span> 件</li>
            <li data-testid="nl-reconciliation-headline-needs-choice">要確認 <span>{{ shown.summary.needs_choice_groups }}</span> 組</li>
          </ul>

          <dl class="nl-reconciliation__summary">
            <div>
              <dt>CSV</dt>
              <dd>
                <span data-testid="nl-reconciliation-csv-count">{{ shown.summary.csv_count }}</span> 件 ／
                <span data-testid="nl-reconciliation-csv-total">{{ yen(shown.summary.csv_signed_total) }}</span> 円
              </dd>
            </div>
            <div>
              <dt>既存の明細</dt>
              <dd><span data-testid="nl-reconciliation-existing-count">{{ shown.summary.existing_count }}</span> 件</dd>
            </div>
            <div>
              <dt>新規</dt>
              <dd><span data-testid="nl-reconciliation-count-create">{{ shown.summary.create }}</span> 件</dd>
            </div>
            <div>
              <dt>更新</dt>
              <dd><span data-testid="nl-reconciliation-count-update">{{ shown.summary.update }}</span> 件</dd>
            </div>
            <div>
              <dt>削除</dt>
              <dd><span data-testid="nl-reconciliation-count-delete">{{ shown.summary.delete }}</span> 件</dd>
            </div>
            <div>
              <dt>変更なし</dt>
              <dd><span data-testid="nl-reconciliation-count-unchanged">{{ shown.summary.unchanged }}</span> 件</dd>
            </div>
            <!-- 取消した更新・削除。見出しの件数（反映する件数）には入っていない。 -->
            <div>
              <dt>取消</dt>
              <dd><span data-testid="nl-reconciliation-count-cancelled">{{ shown.summary.cancelled }}</span> 件</dd>
            </div>
            <div>
              <dt>削除から外した明細</dt>
              <dd><span data-testid="nl-reconciliation-count-withheld">{{ shown.summary.withheld }}</span> 件</dd>
            </div>
            <div>
              <dt>登録しない行</dt>
              <dd><span data-testid="nl-reconciliation-count-skipped">{{ shown.summary.skipped }}</span> 行</dd>
            </div>
            <!-- サーバが数えた値。画面は足し引きしない。 -->
            <div>
              <dt>反映後の明細</dt>
              <dd>
                <span data-testid="nl-reconciliation-planned-count">{{ shown.summary.planned_count }}</span> 件 ／
                <span data-testid="nl-reconciliation-planned-total">{{ yen(shown.summary.planned_display_total) }}</span> 円
              </dd>
            </div>
            <div>
              <dt>別の請求書の明細</dt>
              <dd>
                <span data-testid="nl-reconciliation-count-other-statement">{{ shown.target.excluded.other_statement }}</span> 件
              </dd>
            </div>
            <div>
              <dt>確認が要る組</dt>
              <dd>
                <span data-testid="nl-reconciliation-count-needs-choice">{{ shown.summary.needs_choice_groups }}</span> 組
              </dd>
            </div>
            <div>
              <dt>保留の組</dt>
              <dd><span data-testid="nl-reconciliation-count-held">{{ shown.summary.held_groups }}</span> 組</dd>
            </div>
            <div>
              <dt>突合に入れなかった行</dt>
              <dd><span data-testid="nl-reconciliation-count-held-lines">{{ shown.held_lines.length }}</span> 行</dd>
            </div>
            <!--
              見えない明細は件数だけ。合計を出すと、ほかの値との差し引きで 1 件の
              金額が分かる。画面はここで和も差も計算しない。
            -->
            <div>
              <dt>あなたに表示されない明細</dt>
              <dd><span data-testid="nl-reconciliation-count-hidden">{{ shown.hidden.rows }}</span> 件</dd>
            </div>
            <div>
              <dt>表示していない共有の明細</dt>
              <dd>
                <span data-testid="nl-reconciliation-count-shared-not-shown">{{ shown.shared_not_shown.rows }}</span> 件
              </dd>
            </div>
          </dl>

          @if (!shown.applicable) {
            <div class="nl-reconciliation__blocked" data-testid="nl-reconciliation-blocked">
              <p>この内容はまだ登録できません</p>
              <ul>
                @for (reason of shown.blocked_reasons; track reason) {
                  <li data-testid="nl-reconciliation-blocked-reason">{{ label(reason) }}</li>
                }
              </ul>
            </div>
          }
          @if (undecided()) {
            <p class="nl-reconciliation__blocked" data-testid="nl-reconciliation-undecided">
              新規・更新・削除・変更なしが決まっていない明細があります。すべて決まるまで登録できません。
            </p>
          }

          @for (section of rowSections(); track section.key) {
            <details
              class="nl-reconciliation__section"
              [attr.data-testid]="'nl-reconciliation-section-' + section.key"
              [open]="section.open"
              (toggle)="toggled(section.key, $event)"
            >
              <summary>{{ section.label }} {{ section.count }} 件</summary>
              @if (section.key === 'create') {
                @if (scopeBulk(); as bulk) {
                  <!-- 新規だけ。全ページの新規に効き、更新の行には及ばない。選んだだけで、保存はしない。 -->
                  <div class="nl-reconciliation__scope-bulk" data-testid="nl-reconciliation-scope-bulk">
                    <span>新規 {{ bulk.count }} 件の区分をまとめて選ぶ</span>
                    <app-scope-select
                      data-testid="nl-reconciliation-scope-bulk-select"
                      label="新規の区分をまとめて選ぶ"
                      placeholder="選ぶ"
                      [value]="null"
                      [disabled]="locked()"
                      (choose)="stageNewScopes($event)"
                    />
                  </div>
                }
              }
              @if (section.rows.length > 0) {
                <div class="nl-reconciliation__rows" tabindex="0" role="region" [attr.aria-label]="section.label + 'の明細'">
                  <table>
                    <thead>
                      <tr>
                        <th colspan="4" scope="colgroup">既存の値</th>
                        <th colspan="4" scope="colgroup">反映後</th>
                        @if (editsOffered()) {
                          <th rowspan="2" scope="col">操作</th>
                        }
                      </tr>
                      <tr>
                        <th scope="col">利用日時</th>
                        <th scope="col">店名</th>
                        <th scope="col">金額</th>
                        <th scope="col">区分</th>
                        <th scope="col">利用日時</th>
                        <th scope="col">店名</th>
                        <th scope="col">金額</th>
                        <th scope="col">区分</th>
                      </tr>
                    </thead>
                    <tbody>
                      @for (row of section.rows; track row.key) {
                        <tr
                          data-testid="nl-reconciliation-row"
                          [attr.data-kind]="row.kind"
                          [attr.data-included]="row.included ? null : 'false'"
                        >
                          @if (row.before; as before) {
                            <td data-side="before" data-col="date" data-label="既存 利用日時">
                              {{ dateTime(before.usage_date) }}
                            </td>
                            <td data-side="before" data-col="merchant" data-label="既存 店名">
                              {{ before.merchant }}
                              @if (before.category) {
                                <span class="nl-reconciliation__sub">カテゴリ: {{ before.category }}</span>
                              }
                              @if (before.is_edited) {
                                <span class="nl-reconciliation__sub">編集済み</span>
                              }
                            </td>
                            <td data-side="before" data-col="amount" class="amount" data-label="既存 金額">
                              {{ yen(before.amount) }}
                            </td>
                            <td data-side="before" data-col="scope" data-label="既存 区分">
                              {{ scope(before.scope) }}
                            </td>
                          } @else {
                            <td data-side="before" data-col="date" data-label="既存 利用日時">—</td>
                            <td data-side="before" data-col="merchant" data-label="既存 店名">—</td>
                            <td data-side="before" data-col="amount" class="amount" data-label="既存 金額">—</td>
                            <td data-side="before" data-col="scope" data-label="既存 区分">—</td>
                          }
                          @if (row.shown; as after) {
                            <td data-side="after" data-col="date" data-label="反映後 利用日時">{{ after.date }}</td>
                            <td
                              data-side="after"
                              data-col="merchant"
                              data-label="反映後 店名"
                              [attr.data-changed]="row.changes.includes('merchant') ? 'true' : null"
                              [attr.data-unsaved]="row.edit.merchantStaged !== null ? 'true' : null"
                            >
                              {{ after.merchant }}
                              @if (after.csvMerchant !== null) {
                                <span class="nl-reconciliation__sub">CSV: {{ after.csvMerchant }}</span>
                              }
                              @if (after.note) {
                                <span class="nl-reconciliation__sub">{{ after.note }}</span>
                              }
                              @if (row.changes.includes('merchant')) {
                                <span class="nl-reconciliation__changed">変更</span>
                              }
                              @for (mark of row.marks; track mark) {
                                <span class="nl-reconciliation__mark" data-testid="nl-reconciliation-row-mark">{{ mark }}</span>
                              }
                              @if (row.edit.merchantStaged !== null) {
                                <!-- 選んだ店名。保存するまで、計画にも登録にも入らない。上の値は計画のまま。 -->
                                <span class="nl-reconciliation__staged" data-testid="nl-reconciliation-merchant-staged">
                                  変更後: <bdi>{{ row.edit.merchantStaged }}</bdi>
                                </span>
                                <span class="nl-reconciliation__mark" data-testid="nl-reconciliation-merchant-unsaved">未保存</span>
                                @if (row.edit.merchantReplaces) {
                                  <span class="nl-reconciliation__mark" data-testid="nl-reconciliation-merchant-replaces">
                                    保存すると、残している店名を置き換えます
                                  </span>
                                }
                              }
                              @if (row.editor !== null) {
                                <app-nl-reconciliation-merchant-input
                                  data-testid="nl-reconciliation-merchant-input"
                                  [label]="'反映後の店名 ' + after.date + ' ' + after.merchant"
                                  [text]="row.editor"
                                  [problem]="row.problem"
                                  [disabled]="locked()"
                                  [focused]="row.key === focusEditor()"
                                  (focusTaken)="focusEditor.set(null)"
                                  (typed)="typeMerchant(row.key, $event)"
                                  (commit)="commitMerchant(row.key, $event)"
                                  (cancel)="cancelMerchant(row.key)"
                                />
                              } @else if (row.edit.merchantEditable && editsOffered()) {
                                <!-- サーバが店名を編集できると言った行だけ。押した行だけ、入力欄になる。 -->
                                <button
                                  type="button"
                                  class="nl-reconciliation__edit"
                                  data-testid="nl-reconciliation-merchant-edit"
                                  [disabled]="locked()"
                                  (click)="openMerchant(row.key)"
                                >
                                  編集
                                </button>
                              }
                            </td>
                            <td data-side="after" data-col="amount" class="amount" data-label="反映後 金額">
                              {{ yen(after.amount) }}
                            </td>
                            <td
                              data-side="after"
                              data-col="scope"
                              data-label="反映後 区分"
                              [attr.data-changed]="row.changes.includes('scope') ? 'true' : null"
                              [attr.data-unsaved]="row.choice?.pending ? 'true' : null"
                            >
                              @if (row.choice; as choice) {
                                <!-- サーバが区分を編集できると言った行だけ。選んだだけでは保存しない。 -->
                                <app-scope-select
                                  data-testid="nl-reconciliation-scope-select"
                                  [label]="'反映後の区分 ' + after.date + ' ' + after.merchant"
                                  [value]="choice.side"
                                  [pending]="choice.pending"
                                  [disabled]="locked() || row.edit.masked"
                                  (choose)="stageRowScope(row.key, $event)"
                                />
                                @if (choice.pending) {
                                  <span class="nl-reconciliation__mark" data-testid="nl-reconciliation-scope-unsaved">未保存</span>
                                }
                              } @else {
                                {{ scope(after.scope) }}
                              }
                              @if (row.changes.includes('scope')) {
                                <span class="nl-reconciliation__changed">変更</span>
                              }
                            </td>
                          } @else {
                            <td data-side="after" data-col="date" data-label="反映後 利用日時">—</td>
                            <td data-side="after" data-col="merchant" data-label="反映後 店名">
                              <span>—</span>
                              @for (mark of row.marks; track mark) {
                                <span class="nl-reconciliation__mark" data-testid="nl-reconciliation-row-mark">{{ mark }}</span>
                              }
                            </td>
                            <td data-side="after" data-col="amount" class="amount" data-label="反映後 金額">—</td>
                            <td data-side="after" data-col="scope" data-label="反映後 区分">—</td>
                          }
                          @if (editsOffered()) {
                            <!-- 9 つ目のセル（操作）。区分・店名・取消のどれも選べない計画（ほかの方の明細あり、など）には、列ごと出さない。 -->
                            <td
                              data-side="action"
                              data-col="action"
                              data-label="操作"
                              [attr.data-unsaved]="row.edit.toggle?.pending ? 'true' : null"
                            >
                              @if (row.edit.toggle; as toggle) {
                                <!--
                                  取り消す／戻す。押しても、変わるのは下の印だけ。行の区分・件数・反映後の値は、
                                  保存の応答が来るまで計画のまま。ボタンは、押すと何を選ぶかを言う。
                                -->
                                <button
                                  type="button"
                                  data-testid="nl-reconciliation-include-toggle"
                                  [disabled]="locked()"
                                  (click)="toggleIncluded(row.key, !toggle.wanted)"
                                >
                                  {{ toggleLabel(row.kind, toggle.wanted) }}
                                </button>
                                @if (toggle.pending) {
                                  <span class="nl-reconciliation__mark" data-testid="nl-reconciliation-include-unsaved">
                                    {{ togglePending(row.kind, toggle.wanted) }}
                                  </span>
                                }
                              }
                            </td>
                          }
                        </tr>
                      }
                    </tbody>
                  </table>
                </div>
              }
              @if (section.paged) {
                <div class="nl-reconciliation__pager" [attr.data-testid]="'nl-reconciliation-pager-' + section.key">
                  <button
                    type="button"
                    [attr.data-testid]="'nl-reconciliation-prev-' + section.key"
                    [disabled]="section.first"
                    (click)="turn(section.key, -1)"
                  >
                    前へ
                  </button>
                  <span [attr.data-testid]="'nl-reconciliation-range-' + section.key">{{ section.range }}</span>
                  <button
                    type="button"
                    [attr.data-testid]="'nl-reconciliation-next-' + section.key"
                    [disabled]="section.last"
                    (click)="turn(section.key, 1)"
                  >
                    次へ
                  </button>
                </div>
              }
            </details>
            @if (section.key === 'delete') {
              @if (consentBox(); as box) {
                <!--
                  削除への同意。件数はサーバの集計で、画面は数えない。押せるのは、削除の一覧を最後の
                  ページまで表示したあと。同意は、見ている削除の集合（の指紋）に付く。
                -->
                <div class="nl-reconciliation__decide" data-testid="nl-reconciliation-consent">
                  <p>
                    既存の明細 {{ shown.summary.existing_count }} 件のうち、{{ shown.summary.delete }} 件が削除になります。
                  </p>
                  @if (box.state === 'confirmed') {
                    <p data-testid="nl-reconciliation-consent-state">確認済みです</p>
                    <div class="nl-reconciliation__actions">
                      <button
                        type="button"
                        data-testid="nl-reconciliation-consent-revoke"
                        [disabled]="locked()"
                        (click)="consent(false)"
                      >
                        確認を取り消す
                      </button>
                    </div>
                  } @else {
                    <div class="nl-reconciliation__actions">
                      <button
                        type="button"
                        data-testid="nl-reconciliation-consent-confirm"
                        [disabled]="!box.ready"
                        (click)="consent(true)"
                      >
                        削除になる明細を確認しました
                      </button>
                    </div>
                    @if (box.staged) {
                      <!-- 削除の取り消す／戻すが未保存。保存すると削除の集合が変わるので、先に保存してもらう。 -->
                      <p class="nl-reconciliation__note" data-testid="nl-reconciliation-consent-hint">
                        削除の変更を保存してから確認してください。
                      </p>
                    } @else if (!box.allShown) {
                      <p class="nl-reconciliation__note" data-testid="nl-reconciliation-consent-hint">
                        「削除」の一覧を開いて、最後のページまで表示すると、押せるようになります。
                      </p>
                    }
                  }
                </div>
              }
            }
          }

          <!--
            操作の付いていない組。どの行がどの明細に当たるのかは人が選ぶまで決まらない
            ので、新規にも削除にも入れずに、両側をそのまま並べる。
          -->
          @for (section of groupSections(); track section.key) {
            <details
              class="nl-reconciliation__section"
              [attr.data-testid]="'nl-reconciliation-section-' + section.key"
              open
            >
              <summary>{{ section.label }} {{ section.count }} 組</summary>
              @for (item of section.items; track item.group.group_no) {
                <article
                  class="nl-reconciliation__group"
                  data-testid="nl-reconciliation-group"
                  [attr.data-status]="item.status"
                >
                  <p class="nl-reconciliation__group-head">
                    {{ item.group.usage_day }} ／ {{ yen(item.group.signed_amount) }} 円 ／ CSV
                    {{ item.group.lines.length }} 行・既存 {{ item.group.existing.length }} 件
                  </p>
                  @if (item.reasons.length > 0) {
                    <ul class="nl-reconciliation__reasons">
                      @for (reason of item.reasons; track reason) {
                        <li data-testid="nl-reconciliation-reason">{{ label(reason) }}</li>
                      }
                    </ul>
                  }
                  <div class="nl-reconciliation__sides">
                    <div>
                      <p class="nl-reconciliation__eyebrow">CSV の行</p>
                      <ul>
                        @for (line of item.group.lines; track line.line) {
                          <li data-testid="nl-reconciliation-group-line">
                            {{ line.line }} 行目 {{ line.merchant }}
                            @if (line.note) {
                              <span class="nl-reconciliation__sub">{{ line.note }}</span>
                            }
                          </li>
                        }
                      </ul>
                    </div>
                    <div>
                      <p class="nl-reconciliation__eyebrow">既存の明細</p>
                      <ul>
                        @for (existing of item.group.existing; track existing.detail_id) {
                          <li data-testid="nl-reconciliation-group-existing">
                            {{ dateTime(existing.usage_date) }} {{ existing.merchant }} {{ yen(existing.amount) }} 円
                            {{ scope(existing.scope) }}
                          </li>
                        }
                      </ul>
                    </div>
                  </div>
                  @if (item.pairing; as pairing) {
                    <!--
                      同じ日・同じ額の行と明細の、どれとどれが同じ買い物かを人が選ぶ。画面は割り当てない。
                      選択欄の値は組の中の番号で、明細の ID は DOM に出さない。
                    -->
                    <div class="nl-reconciliation__decide" data-testid="nl-reconciliation-pairing">
                      <p class="nl-reconciliation__eyebrow">同じ買い物の対応を選んでください</p>
                      @for (slot of pairing.slots; track $index) {
                        <label class="nl-reconciliation__pair">
                          <span>{{ slot.label }}</span>
                          <select
                            data-testid="nl-reconciliation-pair-select"
                            [disabled]="locked()"
                            (change)="pick(item.group, $index, $event)"
                          >
                            <option value="" [selected]="slot.pick === null">選んでください</option>
                            @for (option of pairing.options; track $index) {
                              <option [value]="$index" [selected]="slot.pick === $index">{{ option }}</option>
                            }
                          </select>
                        </label>
                      }
                      <p class="nl-reconciliation__note" data-testid="nl-reconciliation-pair-note">
                        選ばなかった CSV の行は新規に、選ばなかった既存の明細は削除になります。番号は、上の一覧の並び順です。
                      </p>
                      <div class="nl-reconciliation__actions">
                        <button
                          type="button"
                          data-testid="nl-reconciliation-pair-submit"
                          [disabled]="locked() || !pairing.ready"
                          (click)="submitPairing(item.group)"
                        >
                          この対応にする
                        </button>
                      </div>
                    </div>
                  }
                  @if (item.nearShown.length > 0) {
                    <div>
                      <p class="nl-reconciliation__eyebrow">日付の近い候補</p>
                      <ul>
                        @for (near of item.nearShown; track $index) {
                          <li data-testid="nl-reconciliation-near">
                            {{ near.line }} 行目 と {{ dateTime(near.existing.usage_date) }}
                            {{ near.existing.merchant }}（{{ dayDiff(near.dayDiff) }}）
                            @if (nearDecision(near.decision); as decided) {
                              <span class="nl-reconciliation__mark" data-testid="nl-reconciliation-near-decision">{{ decided }}</span>
                            }
                            @if (offered()) {
                              <span class="nl-reconciliation__judge">
                                <button
                                  type="button"
                                  data-testid="nl-reconciliation-near-same"
                                  [attr.aria-pressed]="near.decision === 'same' ? 'true' : 'false'"
                                  [disabled]="locked()"
                                  (click)="judge(near, 'same')"
                                >
                                  同じ買い物
                                </button>
                                <button
                                  type="button"
                                  data-testid="nl-reconciliation-near-different"
                                  [attr.aria-pressed]="near.decision === 'different' ? 'true' : 'false'"
                                  [disabled]="locked()"
                                  (click)="judge(near, 'different')"
                                >
                                  別の買い物
                                </button>
                                @if (near.decision === 'same' || near.decision === 'different') {
                                  <button
                                    type="button"
                                    data-testid="nl-reconciliation-near-clear"
                                    [disabled]="locked()"
                                    (click)="judge(near, null)"
                                  >
                                    判断を取り消す
                                  </button>
                                }
                              </span>
                            }
                          </li>
                        }
                        @if (item.nearMore > 0) {
                          <li data-testid="nl-reconciliation-near-more">ほか {{ item.nearMore }} 件</li>
                        }
                      </ul>
                    </div>
                  }
                </article>
              }
              @if (section.paged) {
                <div class="nl-reconciliation__pager" [attr.data-testid]="'nl-reconciliation-pager-' + section.key">
                  <button
                    type="button"
                    [attr.data-testid]="'nl-reconciliation-prev-' + section.key"
                    [disabled]="section.first"
                    (click)="turn(section.key, -1)"
                  >
                    前へ
                  </button>
                  <span [attr.data-testid]="'nl-reconciliation-range-' + section.key">{{ section.range }}</span>
                  <button
                    type="button"
                    [attr.data-testid]="'nl-reconciliation-next-' + section.key"
                    [disabled]="section.last"
                    (click)="turn(section.key, 1)"
                  >
                    次へ
                  </button>
                </div>
              }
            </details>
          }

          @if (heldLines(); as held) {
            <details class="nl-reconciliation__section" data-testid="nl-reconciliation-section-held-lines" open>
              <summary>突合に入れなかった CSV の行 {{ held.count }} 行</summary>
              <div class="nl-reconciliation__rows" tabindex="0" role="region" aria-label="突合に入れなかった CSV の行">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">行</th>
                      <th scope="col">利用日</th>
                      <th scope="col">店名</th>
                      <th scope="col">金額</th>
                      <th scope="col">理由</th>
                    </tr>
                  </thead>
                  <tbody>
                    @for (line of held.rows; track line.line) {
                      <tr data-testid="nl-reconciliation-held-line">
                        <td data-label="行">{{ line.line }}</td>
                        <td data-label="利用日">{{ line.usage_day }}</td>
                        <td data-label="店名">{{ line.merchant }}</td>
                        <td class="amount" data-label="金額">{{ yen(line.signed_amount) }}</td>
                        <td data-label="理由">{{ label(line.reason) }}</td>
                      </tr>
                    }
                  </tbody>
                </table>
              </div>
              @if (held.paged) {
                <div class="nl-reconciliation__pager" data-testid="nl-reconciliation-pager-held-lines">
                  <button
                    type="button"
                    data-testid="nl-reconciliation-prev-held-lines"
                    [disabled]="held.first"
                    (click)="turn('held-lines', -1)"
                  >
                    前へ
                  </button>
                  <span data-testid="nl-reconciliation-range-held-lines">{{ held.range }}</span>
                  <button
                    type="button"
                    data-testid="nl-reconciliation-next-held-lines"
                    [disabled]="held.last"
                    (click)="turn('held-lines', 1)"
                  >
                    次へ
                  </button>
                </div>
              }
            </details>
          }

          @if (skippedLines(); as skipped) {
            <!--
              前の適用で対応した明細が、いま突合の対象に無い行。新規にすると二重になるので、
              サーバは何もしない。見出しの件数はサーバの集計。
            -->
            <details class="nl-reconciliation__section" data-testid="nl-reconciliation-section-skipped-lines" open>
              <summary>登録しない行 {{ shown.summary.skipped }} 行</summary>
              <div class="nl-reconciliation__rows" tabindex="0" role="region" aria-label="登録しない CSV の行">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">行</th>
                      <th scope="col">利用日</th>
                      <th scope="col">店名</th>
                      <th scope="col">金額</th>
                      <th scope="col">理由</th>
                    </tr>
                  </thead>
                  <tbody>
                    @for (line of skipped.rows; track line.line) {
                      <tr data-testid="nl-reconciliation-skipped-line">
                        <td data-label="行">{{ line.line }}</td>
                        <td data-label="利用日">{{ line.usage_day }}</td>
                        <td data-label="店名">{{ line.merchant }}</td>
                        <td class="amount" data-label="金額">{{ yen(line.signed_amount) }}</td>
                        <td data-label="理由">{{ label(line.reason) }}</td>
                      </tr>
                    }
                  </tbody>
                </table>
              </div>
              @if (skipped.paged) {
                <div class="nl-reconciliation__pager" data-testid="nl-reconciliation-pager-skipped-lines">
                  <button
                    type="button"
                    data-testid="nl-reconciliation-prev-skipped-lines"
                    [disabled]="skipped.first"
                    (click)="turn('skipped-lines', -1)"
                  >
                    前へ
                  </button>
                  <span data-testid="nl-reconciliation-range-skipped-lines">{{ skipped.range }}</span>
                  <button
                    type="button"
                    data-testid="nl-reconciliation-next-skipped-lines"
                    [disabled]="skipped.last"
                    (click)="turn('skipped-lines', 1)"
                  >
                    次へ
                  </button>
                </div>
              }
            </details>
          }

          @if (editsOffered()) {
            <!--
              選んだ区分・店名・取消は、ここで保存するまで計画に入らない。未保存があるうちは登録できない。
              件数と保存のボタンは、ほかの画面と同じ部品で描く。数えるのは行で、1 行は 1 件。
            -->
            <div class="nl-reconciliation__scope-save" data-testid="nl-reconciliation-scope-save">
              <app-scope-save-bar
                covers="filing-and-edits"
                label="変更を保存"
                [count]="editsUnsaved()"
                [saving]="editsSaving()"
                [disabled]="locked() || openCount() > 0"
                (save)="saveEdits()"
              />
              @if (editsUnsaved() > 0) {
                <button
                  type="button"
                  data-testid="nl-reconciliation-scope-discard"
                  [disabled]="editsBusy()"
                  (click)="discardEdits()"
                >
                  変更を取り消す
                </button>
              }
            </div>
          }
          @if (openCount() > 0) {
            <!-- 開いたままの入力欄は、別のページや畳んだ区分にあることがある。保存を押せない理由を、ここで言う。 -->
            <p class="nl-reconciliation__note" data-testid="nl-reconciliation-merchant-open">
              店名の入力が途中の行が {{ openCount() }} 行あります。決定するか、やめてください。
            </p>
          }
          @if (editsLost() > 0) {
            <p class="nl-reconciliation__note" role="status" data-testid="nl-reconciliation-scope-lost">
              未保存の変更 {{ editsLost() }} 件を取り消しました。
            </p>
          }
          @if (editsPartial(); as left) {
            <p class="nl-reconciliation__note" role="status" data-testid="nl-reconciliation-scope-partial">
              保存は途中で止まりました。残り {{ left }} 件は未保存です。保存できた行は、未保存の印が外れています。
            </p>
          }
          @if (leaveNotice() === 'close') {
            <p class="nl-reconciliation__error" role="alert" data-testid="nl-reconciliation-scope-leave">
              変更 {{ leaveCount() }} 件が保存されていません。もう一度操作すると、保存せずに進みます。
            </p>
          } @else if (closeUncertainNotice()) {
            <!-- 登録できたか分からないまま閉じると、確かめる手がかり（もう一度確かめる）も無くなる。1 度は言う。 -->
            <p class="nl-reconciliation__error" role="alert" data-testid="nl-reconciliation-close-uncertain">
              登録できたか、まだ確かめられていません。もう一度押すと、確かめずに最初からやり直します。
            </p>
          }

          @if (bottomSummary(); as bottom) {
            <!-- 登録したあとの、この請求書の明細の数（サーバの値）。次の操作は、下の案内（apply-hint）が言う。 -->
            <p class="nl-reconciliation__bottom" data-testid="nl-reconciliation-bottom-summary">
              登録すると、この請求書の明細は {{ bottom.planned }} 件になります（新規 {{ bottom.create }}・更新 {{ bottom.update }}・削除 {{ bottom.delete }}）。
            </p>
          }
          <div class="nl-reconciliation__actions">
            @if (offered()) {
              <!-- 対応を選び直したいときの出口。1 度目は構えるだけで、2 度目で送る。 -->
              <button type="button" appUiButton data-testid="nl-reconciliation-reset" [disabled]="locked()" (click)="resetDecisions($event)">
                {{ resetArmed() ? 'もう一度押すと取り消します' : '決定をすべて取り消す' }}
              </button>
            }
            @if (applyBox(); as box) {
              <!--
                登録。押すと最終確認が出るだけで、何も送らない。押せるかどうかはサーバの applicable と、
                この画面で削除を確認したかで決まる。画面が自分で「登録できる」とは決めない。
              -->
              <button
                #applyOpener
                type="button"
                [appUiButton]="step() === 'review' ? 'primary' : 'secondary'"
                data-testid="nl-reconciliation-apply"
                [disabled]="!box.enabled"
                (click)="openApply()"
              >
                この内容で登録する
              </button>
            }
            <!-- 登録の応答を待っている間は、閉じられない。閉じると、遅れて届く断りを出す先が無くなる（#423）。 -->
            <button type="button" appUiButton data-testid="nl-reconciliation-close" [disabled]="applyInFlight()" (click)="leave($event)">最初からやり直す</button>
          </div>
          @if (applyBox(); as box) {
            @if (box.hint) {
              <p class="nl-reconciliation__note" data-testid="nl-reconciliation-apply-hint">{{ box.hint }}</p>
            }
          }

          @if (applyConfirm(); as confirm) {
            <!-- 最終確認。件数はサーバの値で、画面は足し引きしない。初めに「やめる」に焦点を置く。 -->
            <dialog
              class="nl-reconciliation__stage nl-reconciliation__confirm"
              data-testid="nl-reconciliation-apply-confirm"
              open
              (keydown.escape)="cancelApply()"
            >
              <h4>この内容で登録します</h4>
              <p class="nl-reconciliation__statement">{{ confirm.card }} ／ 支払月 {{ confirm.paymentMonth }}</p>
              <dl class="nl-reconciliation__summary">
                <div><dt>新規</dt><dd>{{ confirm.summary.create }} 件</dd></div>
                <div><dt>更新</dt><dd>{{ confirm.summary.update }} 件</dd></div>
                <div><dt>削除</dt><dd>{{ confirm.summary.delete }} 件</dd></div>
                <div><dt>変更なし</dt><dd>{{ confirm.summary.unchanged }} 件</dd></div>
                <div><dt>取消</dt><dd>{{ confirm.summary.cancelled }} 件</dd></div>
                <div><dt>削除から外した明細</dt><dd>{{ confirm.summary.withheld }} 件</dd></div>
                <div><dt>登録しない行</dt><dd>{{ confirm.summary.skipped }} 行</dd></div>
                <div>
                  <dt>反映後の明細</dt>
                  <dd>{{ confirm.summary.planned_count }} 件 ／ {{ yen(confirm.summary.planned_display_total) }} 円</dd>
                </div>
              </dl>
              @if (confirm.deletes.length > 0) {
                <div>
                  <p class="nl-reconciliation__eyebrow">削除になる明細</p>
                  <ul class="nl-reconciliation__list">
                    @for (row of confirm.deletes; track row.key) {
                      <li data-testid="nl-reconciliation-apply-delete-row">
                        {{ dateTime(row.usageDate) }} {{ row.merchant }}
                        <span class="nl-reconciliation__amount">{{ yen(row.amount) }} 円</span>
                      </li>
                    }
                    @if (confirm.deletesMore > 0) {
                      <li data-testid="nl-reconciliation-apply-delete-more">ほか {{ confirm.deletesMore }} 件</li>
                    }
                  </ul>
                </div>
              }
              @if (confirm.merchants.length > 0) {
                <!-- 手で書き換える店名。計画の値から作る（この画面で打ったものとは限らない）。 -->
                <div>
                  <p class="nl-reconciliation__eyebrow">店名を書き換える明細</p>
                  <ul class="nl-reconciliation__list">
                    @for (row of confirm.merchants; track row.key) {
                      <li data-testid="nl-reconciliation-apply-merchant-row">
                        {{ dateTime(row.usageDate) }} <bdi>{{ row.from }}</bdi> → <bdi>{{ row.to }}</bdi>&ngsp;
                        <span class="nl-reconciliation__amount">{{ yen(row.amount) }} 円</span>
                      </li>
                    }
                    @if (confirm.merchantsMore > 0) {
                      <li data-testid="nl-reconciliation-apply-merchant-more">ほか {{ confirm.merchantsMore }} 件</li>
                    }
                  </ul>
                </div>
              }
              @if (confirm.scopes; as scopes) {
                <!-- どの区分へ入るか。共有に入れた明細は、グループの全員に見える。 -->
                <div>
                  <p class="nl-reconciliation__eyebrow">区分</p>
                  <ul class="nl-reconciliation__list">
                    <li data-testid="nl-reconciliation-apply-scope-create">
                      新規の区分: 共有 {{ scopes.create.shared }} 件 ／ 個人 {{ scopes.create.personal }} 件
                    </li>
                    @for (move of scopes.moved; track move.label) {
                      <li data-testid="nl-reconciliation-apply-scope-moved">{{ move.label }} {{ move.count }} 件</li>
                    }
                  </ul>
                </div>
                @if (!scopes.complete) {
                  <p class="nl-reconciliation__error" role="alert" data-testid="nl-reconciliation-apply-scope-incomplete">
                    区分の内訳を表示しきれません。比較し直してください。
                  </p>
                }
              }
              @if (!confirm.complete) {
                <p class="nl-reconciliation__error" role="alert" data-testid="nl-reconciliation-apply-incomplete">
                  削除になる明細を表示しきれません。比較し直してください。
                </p>
              }
              <p class="nl-reconciliation__blocked">登録すると、取り消せません。</p>
              <div class="nl-reconciliation__actions">
                <button #applyCancel type="button" appUiButton data-testid="nl-reconciliation-apply-cancel" (click)="cancelApply()">
                  やめる
                </button>
                <button
                  type="button"
                  appUiButton="primary"
                  data-testid="nl-reconciliation-apply-submit"
                  [disabled]="locked() || !confirm.complete || confirm.scopes?.complete === false"
                  (click)="submitApply()"
                >
                  登録する
                </button>
              </div>
            </dialog>
          }
        </div>
      }

      @if (applyStatus(); as status) {
        <p class="nl-reconciliation__note" role="status" data-testid="nl-reconciliation-apply-status">{{ status }}</p>
      }
      @if (applyFailure(); as message) {
        <!-- 反映の失敗と、結果が分からないとき。計画を捨てたあとも読めるように、結果の外に置く。 -->
        <div class="nl-reconciliation__failure">
          <p class="nl-reconciliation__error" role="alert" data-testid="nl-reconciliation-apply-error">{{ message }}</p>
          @if (applyUncertain()) {
            <div class="nl-reconciliation__actions">
              <button type="button" appUiButton="primary" data-testid="nl-reconciliation-apply-check" [disabled]="applying() !== 'idle'" (click)="checkApplied()">
                もう一度確かめる
              </button>
            </div>
          }
        </div>
      }

      @if (appliedResult(); as done) {
        <!-- 反映の結果。件数は反映の応答のもので、計画はもう無い。 -->
        <div class="nl-reconciliation__stage nl-reconciliation__applied" data-testid="nl-reconciliation-applied">
          <h4>登録しました</h4>
          <p class="nl-reconciliation__statement">支払月 {{ done.payment_month }}</p>
          <dl class="nl-reconciliation__summary">
            <div>
              <dt>新規</dt>
              <dd><span data-testid="nl-reconciliation-applied-count-created">{{ done.counts.created }}</span> 件</dd>
            </div>
            <div>
              <dt>更新</dt>
              <dd><span data-testid="nl-reconciliation-applied-count-updated">{{ done.counts.updated }}</span> 件</dd>
            </div>
            <div>
              <dt>変更なし</dt>
              <dd><span data-testid="nl-reconciliation-applied-count-unchanged">{{ done.counts.unchanged }}</span> 件</dd>
            </div>
            <div>
              <dt>削除</dt>
              <dd><span data-testid="nl-reconciliation-applied-count-deleted">{{ done.counts.deleted }}</span> 件</dd>
            </div>
          </dl>
          @if (appliedExceptions().length > 0) {
            <ul class="nl-reconciliation__list nl-reconciliation__reasons">
              @for (line of appliedExceptions(); track line) {
                <li data-testid="nl-reconciliation-applied-exception">{{ line }}</li>
              }
            </ul>
          }
          <p data-testid="nl-reconciliation-applied-summary">{{ appliedSummary() }}</p>
          <div class="nl-reconciliation__actions">
            <button type="button" appUiButton="primary" data-testid="nl-reconciliation-applied-close" (click)="startAnother()">別のファイルを取り込む</button>
          </div>
        </div>
      }
    </section>
  `,
})
export class NlReconciliationPanelComponent {
  private readonly api = inject(ApiService);
  private readonly display = inject(GroupDisplaySettingsService);
  private readonly dashboard = inject(DashboardService);

  readonly applied = output<NlReconciliationApplied>();

  readonly format = signal<NlFormatCheckResult | null>(null);
  readonly plan = signal<PlanView | null>(null);
  readonly failure = signal<StatementFailure | null>(null);

  readonly chosen = signal<{ name: string; size: string } | null>(null);
  readonly dropProblem = signal<string | null>(null);

  readonly mode = signal<'compare' | 'add'>('compare');
  readonly adding = signal(false);
  readonly additionsAdded = signal<string | null>(null);
  readonly additionsFailure = signal<AdditionsFailure | null>(null);
  readonly additionsResend = signal(false);
  private addition: { key: string; bytes: ArrayBuffer } | null = null;
  readonly modeLocked = computed(() => this.applyBusy() || this.leaveCount() > 0);

  private readonly pending = signal<'format' | 'compare' | null>(null);
  readonly working = computed(() => this.pending() !== null);
  readonly comparing = computed(() => this.pending() === 'compare');

  private readonly changing = signal(false);
  readonly locked = computed(() => this.changing() || this.working() || this.frozen() || this.applyBusy());

  readonly applying = signal<'idle' | 'sending' | 'checking'>('idle');
  private readonly confirming = signal<Rendering | null>(null);
  readonly applyFailure = signal<string | null>(null);
  readonly applyUncertain = signal(false);
  readonly applyBusy = computed(() => this.applyInFlight() || this.applyUncertain());
  private readonly applySettling = signal(false);
  readonly applyInFlight = computed(() => this.applying() !== 'idle' || this.applySettling() || this.adding());
  private readonly closeUncertainAsked = signal(false);
  readonly closeUncertainNotice = computed(() => this.closeUncertainAsked() && this.applyUncertain() && !this.applyInFlight());
  readonly appliedResult = signal<NlReconciliationResult | null>(null);
  readonly appliedExceptions = computed(() => {
    const result = this.appliedResult();
    return result ? resultExceptions(result) : [];
  });
  readonly appliedSummary = computed(() => {
    const result = this.appliedResult();
    return result ? resultSummary(result) : '';
  });
  readonly applyStatus = computed(() =>
    this.applying() === 'sending' ? '登録しています。' : this.applying() === 'checking' ? APPLY_UNKNOWN : '',
  );

  readonly applyBox = computed(() => {
    const plan = this.plan();
    if (!plan || !this.offered()) {
      return null;
    }
    const block = applyBlock(
      plan,
      consentState(plan, this.consented()),
      this.locked(),
      canMakeKey(),
      this.editsUnsaved() > 0,
      this.openCount() > 0,
    );
    return { enabled: block === null, hint: applyHint(block) };
  });

  readonly applyConfirm = computed(() => {
    const plan = this.plan();
    const view = this.view();
    const confirming = this.confirming();
    if (!plan || !view || !confirming || !sameRendering(confirming, renderingOf(plan))) {
      return null;
    }
    const deletes = view.sections.delete.filter((row) => row.included && row.before);
    const rewrites = merchantRewrites(plan);
    return {
      card: plan.statement.card_label,
      paymentMonth: plan.statement.payment_month,
      summary: plan.summary,
      deletes: deletes.slice(0, APPLY_DELETES_SHOWN).map((row) => ({
        key: row.key,
        usageDate: row.before?.usage_date ?? '',
        merchant: row.before?.merchant ?? '',
        amount: row.before?.amount ?? 0,
      })),
      deletesMore: Math.max(0, deletes.length - APPLY_DELETES_SHOWN),
      complete: deletes.length === plan.summary.delete,
      scopes: this.scopeSummary(plan),
      merchants: rewrites.slice(0, APPLY_MERCHANTS_SHOWN),
      merchantsMore: Math.max(0, rewrites.length - APPLY_MERCHANTS_SHOWN),
    };
  });
  readonly changeFailure = signal<string | null>(null);
  readonly planDead = signal(false);

  readonly step = computed(() => importStep({
    applied: this.appliedResult() !== null,
    confirming: this.applyConfirm() !== null,
    applying: this.applyInFlight(),
    uncertain: this.applyUncertain(),
    planShown: this.plan() !== null,
    formatShown: this.format() !== null,
    working: this.working(),
    planDead: this.planDead(),
  }));

  readonly bottomSummary = computed(() => {
    const plan = this.plan();
    if (!plan) {
      return null;
    }
    const summary = plan.summary;
    return { planned: summary.planned_count, create: summary.create, update: summary.update, delete: summary.delete };
  });
  private readonly frozen = signal(false);
  readonly resetArmed = signal(false);
  private readonly picks = signal<Record<string, (number | null)[]>>({});
  private readonly consented = signal<string | null>(null);
  private readonly deleteShown = signal<{ fingerprint: string; pages: number[] }>({ fingerprint: '', pages: [] });
  private readonly deleteOpen = signal(true);
  private readonly deleteSeen = signal<string[]>([]);

  readonly offered = computed(() => {
    const plan = this.plan();
    return plan !== null && decisionsOffered(plan);
  });

  private readonly editState = linkedSignal<PlanView | null, EditState>({
    source: () => this.plan(),
    computation: (plan, previous) => rebasedState(plan, previous?.value ?? null),
  });
  readonly editsUnsaved = computed(() => editCount(this.editState().edits));
  readonly editsLost = computed(() => this.editState().lost);
  readonly openCount = computed(() => Object.keys(this.editState().open).length);
  readonly leaveCount = computed(() => {
    const state = this.editState();
    return new Set([...rowsWithEdits(state.edits), ...Object.keys(state.open)]).size;
  });
  readonly focusEditor = signal<string | null>(null);
  readonly editsOffered = computed(() => {
    const plan = this.plan();
    if (!plan || !this.offered()) {
      return false;
    }
    return (
      this.scopeOffered() ||
      plan.groups.some((group) =>
        group.operations.some((operation) => merchantEditable(operation) || toggleOffered(operation)),
      )
    );
  });
  readonly scopeOffered = computed(() => {
    const plan = this.plan();
    return (
      plan !== null &&
      this.offered() &&
      filingIsPossible(this.display.writableScopes()) &&
      scopeEditableCount(plan) > 0
    );
  });
  readonly scopeBulk = computed(() => {
    const plan = this.plan();
    if (!plan || !this.scopeOffered()) {
      return null;
    }
    const count = scopeEditableCount(plan, 'create');
    return count > 0 ? { count } : null;
  });
  private readonly editsSending = signal(false);
  readonly editsSaving = computed(() => this.editsSending() && this.changing());
  readonly editsBusy = computed(() => this.changing() || this.working() || this.applyBusy());
  private readonly leaveAsked = signal<'close' | 'file' | null>(null);
  readonly leaveNotice = computed(() => (this.leaveCount() > 0 ? this.leaveAsked() : null));
  private editRequests = 0;
  private readonly editsAccepted = signal(false);
  readonly editsPartial = computed(() =>
    this.editsAccepted() && !this.changing() ? this.editsUnsaved() : 0,
  );

  readonly consentBox = computed(() => {
    const plan = this.plan();
    const view = this.view();
    if (!plan || !view || !this.offered()) {
      return null;
    }
    const state = consentState(plan, this.consented());
    if (state === 'none') {
      return null;
    }
    const shown = this.deleteShown();
    const pages = shown.fingerprint === plan.target.deletes_fingerprint ? shown.pages : [];
    const rows = view.sections.delete.length;
    const keys = view.sections.delete.filter((row) => row.included).map((row) => row.key);
    const allShown = consentReady(plan, pages, rows, false) && deleteRowsSeen(keys, this.deleteSeen());
    const staged = deleteToggleStaged(plan, this.editState().edits);
    return {
      state,
      allShown,
      staged,
      ready: allShown && !staged && consentReady(plan, pages, rows, this.locked()),
    };
  });

  private readonly pages = signal<Record<SectionKey, number>>({ ...FIRST_PAGES });

  private readonly view = computed(() => {
    const plan = this.plan();
    return plan ? toReconciliationView(plan) : null;
  });

  readonly undecided = computed(() => this.view()?.undecided ?? false);

  readonly rowSections = computed(() => {
    const plan = this.plan();
    const view = this.view();
    if (!plan || !view) {
      return [];
    }
    const pages = this.pages();
    const offered = this.scopeOffered();
    const state = this.editState();
    const draft = state.edits;
    return ROW_SECTIONS.map(({ key, label, open }) => {
      const rows = view.sections[key];
      return {
        key,
        label,
        open,
        count: plan.summary[key],
        rows: pageOf(rows, pages[key]).map((row) => ({
          ...row,
          shown: afterShown(row),
          marks: rowMarks(row),
          choice: offered && scopeEditable(row) ? scopeSide(row.key, row.after?.scope ?? null, draft) : null,
          edit: rowEditState({ ...row, operation_id: row.key }, draft),
          editor: Object.hasOwn(state.open, row.key) ? state.open[row.key] : null,
          problem: Object.hasOwn(state.problems, row.key) ? MERCHANT_PROBLEMS[state.problems[row.key]] : '',
        })),
        ...paging(rows.length, pages[key]),
      };
    });
  });

  readonly groupSections = computed(() => {
    const plan = this.plan();
    const view = this.view();
    if (!plan || !view) {
      return [];
    }
    const pages = this.pages();
    const picks = this.picks();
    const offered = this.offered();
    const sections: { key: GroupSectionKey; label: string; count: number; groups: ReconciliationGroupView[] }[] = [
      { key: 'needs-choice', label: '確認が要る組', count: plan.summary.needs_choice_groups, groups: view.needsChoice },
      { key: 'held', label: '保留の組', count: plan.summary.held_groups, groups: view.held },
    ];
    return sections
      .filter((section) => section.groups.length > 0)
      .map(({ key, label, count, groups }) => ({
        key,
        label,
        count,
        items: pageOf(groups, pages[key]).map((item) => ({
          ...item,
          status: key === 'needs-choice' ? 'needs_choice' : 'held',
          nearShown: item.near.slice(0, NEAR_CANDIDATES_SHOWN),
          nearMore: Math.max(0, item.near.length - NEAR_CANDIDATES_SHOWN),
          pairing: key === 'needs-choice' && offered ? this.pairingView(item.group, picks[item.group.group_ref]) : null,
        })),
        ...paging(groups.length, pages[key]),
      }));
  });

  readonly heldLines = computed(() => {
    const view = this.view();
    if (!view || view.heldLines.length === 0) {
      return null;
    }
    const page = this.pages()['held-lines'];
    return {
      count: view.heldLines.length,
      rows: pageOf(view.heldLines, page),
      ...paging(view.heldLines.length, page),
    };
  });

  readonly skippedLines = computed(() => {
    const view = this.view();
    if (!view || view.skippedLines.length === 0) {
      return null;
    }
    const page = this.pages()['skipped-lines'];
    return {
      rows: pageOf(view.skippedLines, page),
      ...paging(view.skippedLines.length, page),
    };
  });

  readonly shownMonths = computed(() => (this.failure()?.months ?? []).slice(0, MIXED_MONTHS_SHOWN));
  readonly moreMonths = computed(() => Math.max(0, (this.failure()?.months.length ?? 0) - MIXED_MONTHS_SHOWN));

  private bytes: ArrayBuffer | null = null;
  private subscription: Subscription | null = null;
  private changeSubscription: Subscription | null = null;
  private applyKey: (Rendering & { key: string }) | null = null;
  private applySent: SentApplication | null = null;
  private readonly applyOpener = viewChild('applyOpener', { read: ElementRef<HTMLButtonElement> });
  private readonly applyCancel = viewChild('applyCancel', { read: ElementRef<HTMLButtonElement> });
  private readonly picker = viewChild.required(NlReconciliationPickerComponent);
  private applyRetries = 0;
  private applyRetryTimer: ReturnType<typeof setTimeout> | null = null;

  private generation = 0;

  constructor() {
    let seen: string | null = null;
    effect(() => {
      if (!this.display.loaded()) {
        return;
      }
      const fingerprint = this.display.settingsFingerprint();
      untracked(() => {
        if (seen !== null && seen !== fingerprint) {
          if (this.plan() !== null) {
            this.dashboard.notice.set(this.editsUnsaved() > 0
              ? '設定が変わったため、選んでいたファイルの比較を閉じました。保存していない変更も捨てました。'
              : '設定が変わったため、選んでいたファイルの比較を閉じました。');
            this.dashboard.noticeTone.set('error');
          }
          this.close();
        }
        seen = fingerprint;
      });
    });
    effect(() => {
      const plan = this.plan();
      const view = this.view();
      if (!plan || !view) {
        return;
      }
      const page = Math.min(this.pages()['delete'], pageCount(view.sections.delete.length) - 1);
      const fingerprint = plan.target.deletes_fingerprint;
      untracked(() => {
        const shown = this.deleteShown();
        const pages = shown.fingerprint === fingerprint ? shown.pages : [];
        if (shown.fingerprint !== fingerprint || !pages.includes(page)) {
          this.deleteShown.set({ fingerprint, pages: pages.includes(page) ? pages : [...pages, page] });
        }
      });
    });
    effect(() => {
      const view = this.view();
      if (!view || !this.deleteOpen()) {
        return;
      }
      const drawn = pageOf(view.sections.delete, this.pages()['delete'])
        .filter((row) => row.included)
        .map((row) => row.key);
      untracked(() => {
        const seen = this.deleteSeen();
        const fresh = drawn.filter((key) => !seen.includes(key));
        if (fresh.length > 0) {
          this.deleteSeen.set([...seen, ...fresh]);
        }
      });
    });
    effect(() => {
      const confirming = this.confirming();
      const plan = this.plan();
      if (confirming && (!plan || !this.applyBox()?.enabled || !sameRendering(confirming, renderingOf(plan)))) {
        untracked(() => this.confirming.set(null));
      }
    });
    effect(() => {
      this.applyCancel()?.nativeElement.focus();
    });
    inject(DestroyRef).onDestroy(() => this.invalidate());
  }

  formatRows(result: NlFormatCheckResult) {
    return formatCheckRows(result);
  }

  yen(value: number): string {
    return signedYen(value);
  }

  scope(value: string | null): string {
    return scopeLabel(value);
  }

  dateTime(value: string): string {
    return existingDateTime(value);
  }

  label(code: string): string {
    return reasonLabel(code);
  }

  dayDiff(days: number): string {
    return dayDiffLabel(days);
  }

  nearDecision(decision: string | null): string {
    return nearDecisionLabel(decision);
  }

  turn(key: SectionKey, step: number): void {
    const total = this.sectionTotal(key);
    this.pages.update((pages) => ({
      ...pages,
      [key]: clampPage(total, clampPage(total, pages[key]) + step),
    }));
  }

  private sectionTotal(key: SectionKey): number {
    const view = this.view();
    if (!view) {
      return 0;
    }
    switch (key) {
      case 'needs-choice':
        return view.needsChoice.length;
      case 'held':
        return view.held.length;
      case 'held-lines':
        return view.heldLines.length;
      case 'skipped-lines':
        return view.skippedLines.length;
      default:
        return view.sections[key].length;
    }
  }

  async chooseFile(file: File | null): Promise<void> {
    this.dropProblem.set(null);
    if (this.applyBusy()) {
      return;
    }
    if (this.leaveCount() > 0 && this.leaveAsked() !== 'file') {
      this.leaveAsked.set('file');
      return;
    }
    const generation = this.invalidate();
    if (!file) {
      return;
    }
    this.chosen.set({ name: file.name, size: fileSizeLabel(file.size) });
    const adding = this.mode() === 'add';
    if (fileTooLarge(file.size)) {
      if (adding) {
        this.additionsFailure.set(describeAdditionsFailure(413, null));
      } else {
        this.failure.set(describeStatementFailure('format', 413, null));
      }
      return;
    }
    if (adding && !canMakeKey()) {
      this.additionsFailure.set({ message: ADDITIONS_UNSUPPORTED, lines: [], more: null });
      return;
    }
    if (adding) {
      this.adding.set(true);
    } else {
      this.pending.set('format');
    }
    let bytes: ArrayBuffer;
    try {
      bytes = await file.arrayBuffer();
    } catch {
      if (this.current(generation)) {
        this.pending.set(null);
        this.adding.set(false);
        if (adding) {
          this.additionsFailure.set({ message: READ_FAILED, lines: [], more: null });
        } else {
          this.failure.set({ message: READ_FAILED, fingerprint: null, months: [] });
        }
      }
      return;
    }
    if (!this.current(generation)) {
      return;
    }
    if (adding) {
      this.addition = { key: crypto.randomUUID(), bytes };
      this.sendAdditions(generation);
      return;
    }
    this.bytes = bytes;
    this.subscription = this.api.checkNlStatementFormat(bytes).subscribe({
      next: (result) => {
        if (!this.current(generation)) {
          return;
        }
        this.format.set(result);
        this.pending.set(null);
      },
      error: (failure: unknown) => this.fail('format', generation, failure),
    });
  }

  dropFiles(files: readonly File[]): void {
    const outcome = droppedFile(files);
    if (outcome.kind === 'ignore' || this.applyBusy()) {
      return;
    }
    if (outcome.kind === 'problem') {
      this.dropProblem.set(outcome.message);
      return;
    }
    void this.chooseFile(outcome.file);
  }

  chooseMode(mode: 'compare' | 'add'): void {
    if (this.applyBusy() || this.leaveCount() > 0 || this.mode() === mode) {
      return;
    }
    this.invalidate();
    this.mode.set(mode);
  }

  private sendAdditions(generation: number): void {
    const sent = this.addition;
    if (sent === null) {
      return;
    }
    this.adding.set(true);
    this.additionsFailure.set(null);
    this.additionsResend.set(false);
    this.subscription = this.api.addNlStatementRows(sent.bytes, sent.key)
      .pipe(timeout({ first: ADDITIONS_TIMEOUT_MS }))
      .subscribe({
        next: (result) => {
          this.rereadHeldMonths();
          if (!this.current(generation)) {
            return;
          }
          this.adding.set(false);
          this.addition = null;
          this.additionsAdded.set(describeAdditionsAdded(result?.added));
        },
        error: (failure: unknown) => {
          const response = failure as { status?: unknown; error?: unknown } | null;
          const status = typeof response?.status === 'number' ? response.status : 0;
          if (status === 0 || status >= 500) {
            this.rereadHeldMonths();
          }
          if (!this.current(generation)) {
            return;
          }
          const body = response?.error ?? null;
          const resend = additionsMayResend(status, body);
          this.adding.set(false);
          this.additionsFailure.set(describeAdditionsFailure(status, body));
          this.additionsResend.set(resend);
          if (!resend) {
            this.addition = null;
          }
        },
      });
  }

  resendAdditions(): void {
    if (this.addition === null || !this.additionsResend() || this.applyBusy()) {
      return;
    }
    this.sendAdditions(this.generation);
  }

  private rereadHeldMonths(): void {
    this.rereadMonths(this.dashboard.heldMonths());
  }

  confirm(): void {
    if (!this.format()) {
      return;
    }
    this.compare();
  }

  recompare(): void {
    if (!this.planDead()) {
      return;
    }
    this.compare();
  }

  private compare(): void {
    const bytes = this.bytes;
    if (!bytes || this.working() || this.changing()) {
      return;
    }
    const generation = this.generation;
    this.forgetApplication();
    this.failure.set(null);
    this.pending.set('compare');
    this.subscription = this.api.compareNlStatement(bytes).subscribe({
      next: (plan) => {
        if (!this.current(generation)) {
          return;
        }
        if (!isRenderablePlan(plan)) {
          this.fail('compare', generation, { status: 500 });
          return;
        }
        this.pages.set({ ...FIRST_PAGES });
        this.forgetDecisions();
        this.plan.set(plan);
        this.format.set(null);
        this.pending.set(null);
      },
      error: (failure: unknown) => this.fail('compare', generation, failure),
    });
  }


  pick(group: NlReconciliationGroup, slot: number, event: Event): void {
    const raw = (event.target as HTMLSelectElement).value;
    const { slots } = pairingSlots(group);
    const current = this.picks()[group.group_ref] ?? Array.from({ length: slots }, () => null);
    const next = current.map((value, index) => (index === slot ? (raw === '' ? null : Number(raw)) : value));
    this.picks.update((picks) => ({ ...picks, [group.group_ref]: next }));
  }

  submitPairing(group: NlReconciliationGroup): void {
    const plan = this.plan();
    const change = plan ? pairingChange(plan, group, this.picks()[group.group_ref] ?? []) : null;
    if (change) {
      this.send(change);
    }
  }

  judge(near: ReconciliationNear, decision: NearDecision | null): void {
    const plan = this.plan();
    const change = plan
      ? nearDecisionChange(plan, { line: near.line, detail_id: near.existing.detail_id }, decision)
      : null;
    if (change) {
      this.send(change);
    }
  }

  consent(confirmed: boolean): void {
    const plan = this.plan();
    const box = this.consentBox();
    if (!plan || !box || (confirmed && !box.ready)) {
      return;
    }
    const fingerprint = confirmed ? plan.target.deletes_fingerprint : null;
    this.send(consentChange(plan, confirmed), () => this.consented.set(fingerprint));
  }

  toggled(key: SectionKey, event: Event): void {
    if (key === 'delete') {
      this.deleteOpen.set((event.target as HTMLDetailsElement).open);
    }
  }

  resetDecisions(event?: MouseEvent): void {
    const plan = this.plan();
    if (!plan || this.locked()) {
      return;
    }
    if (!this.resetArmed()) {
      this.resetArmed.set(true);
      this.confirmationAsked('reset');
      return;
    }
    if (!this.isSeparatePress('reset', event)) {
      return;
    }
    this.send(resetChange(plan), () => {
      this.picks.set({});
      this.consented.set(null);
      this.editState.set(NO_EDITS);
      this.editsAccepted.set(false);
    });
  }


  private stage(edits: PlanEdits, open?: Readonly<Record<string, string>>): void {
    const state = this.editState();
    this.leaveAsked.set(null);
    this.editsAccepted.set(false);
    this.editState.set({
      planId: edits.planId,
      edits,
      lost: 0,
      open: open ?? state.open,
      problems: open ? withoutMissing(state.problems, open) : state.problems,
    });
  }

  stageRowScope(operationId: string, side: DashboardScopeKey): void {
    const plan = this.plan();
    if (!plan || this.locked() || !this.scopeOffered()) {
      return;
    }
    this.stage(stageEditScope(plan, this.editState().edits, operationId, side === 'share' ? 'shared' : 'personal'));
  }

  stageNewScopes(side: DashboardScopeKey): void {
    const plan = this.plan();
    if (!plan || this.locked() || !this.scopeBulk()) {
      return;
    }
    this.stage(stageNewEditScopes(plan, this.editState().edits, side === 'share' ? 'shared' : 'personal'));
  }


  openMerchant(operationId: string): void {
    const plan = this.plan();
    if (!plan || this.locked() || !this.editsOffered()) {
      return;
    }
    const operation = operationOf(plan, operationId);
    const state = this.editState();
    if (!operation || !rowEditState(operation, state.edits).merchantEditable) {
      return;
    }
    const text = state.edits?.merchants[operationId] ?? operation.after?.merchant ?? '';
    this.leaveAsked.set(null);
    this.focusEditor.set(operationId);
    this.editState.set({ ...state, planId: plan.plan_id, lost: 0, open: { ...state.open, [operationId]: text } });
  }

  typeMerchant(operationId: string, text: string): void {
    const state = this.editState();
    if (!Object.hasOwn(state.open, operationId)) {
      return;
    }
    const { [operationId]: _cleared, ...problems } = state.problems;
    this.editState.set({ ...state, open: { ...state.open, [operationId]: text }, problems });
  }

  commitMerchant(operationId: string, text: string): void {
    const plan = this.plan();
    const state = this.editState();
    if (!plan || this.locked() || !Object.hasOwn(state.open, operationId)) {
      return;
    }
    const problem = merchantProblem(text);
    if (problem !== null) {
      this.editState.set({
        ...state,
        open: { ...state.open, [operationId]: text },
        problems: { ...state.problems, [operationId]: problem },
      });
      return;
    }
    const { [operationId]: _closed, ...open } = state.open;
    this.stage(stageMerchant(plan, state.edits, operationId, normalizedMerchant(text)), open);
  }

  cancelMerchant(operationId: string): void {
    const state = this.editState();
    if (!Object.hasOwn(state.open, operationId)) {
      return;
    }
    const { [operationId]: _closed, ...open } = state.open;
    this.editState.set({ ...state, open, problems: withoutMissing(state.problems, open) });
  }


  toggleIncluded(operationId: string, wanted: boolean): void {
    const plan = this.plan();
    const state = this.editState();
    if (!plan || this.locked() || !this.editsOffered()) {
      return;
    }
    const { [operationId]: _closed, ...open } = state.open;
    this.stage(stageIncluded(plan, state.edits, operationId, wanted), wanted ? state.open : open);
  }

  toggleLabel(kind: ReconciliationKind, wanted: boolean): string {
    return TOGGLE_LABELS[kind]?.[wanted ? 'cancel' : 'restore'] ?? '';
  }

  togglePending(kind: ReconciliationKind, wanted: boolean): string {
    return TOGGLE_PENDING[kind]?.[wanted ? 'restored' : 'cancelled'] ?? '';
  }

  discardEdits(): void {
    if (this.editsBusy()) {
      return;
    }
    this.leaveAsked.set(null);
    this.editsAccepted.set(false);
    this.editState.set(NO_EDITS);
  }

  saveEdits(): void {
    const count = this.editsUnsaved();
    if (!this.plan() || this.locked() || count === 0 || this.openCount() > 0) {
      return;
    }
    this.leaveAsked.set(null);
    this.editsAccepted.set(false);
    this.editRequests = Math.ceil(count / EDITS_PER_REQUEST);
    this.sendEdits();
  }

  private sendEdits(): void {
    const plan = this.plan();
    const change = plan ? editsChange(plan, this.editState().edits) : null;
    if (!change || this.editRequests <= 0) {
      return;
    }
    this.editRequests -= 1;
    this.send(change, () => {
      this.editsAccepted.set(true);
      this.sendEdits();
    });
    this.editsSending.set(true);
  }

  @HostListener('keydown', ['$event'])
  ignoreHeldEnter(event: KeyboardEvent): void {
    if (event.repeat && event.key === 'Enter' && event.target instanceof Element && event.target.closest('button, a') !== null) {
      event.preventDefault();
    }
  }

  private readonly confirmationTimes = new Map<'reset' | 'close' | 'close-uncertain', { at: number; last: number }>();

  private confirmationAsked(kind: 'reset' | 'close' | 'close-uncertain'): void {
    const now = performance.now();
    this.confirmationTimes.set(kind, { at: now, last: now });
  }

  private isSeparatePress(kind: 'reset' | 'close' | 'close-uncertain', event?: MouseEvent): boolean {
    if (event && event.detail >= 1) {
      return event.detail < 2;
    }
    const now = performance.now();
    const asked = this.confirmationTimes.get(kind);
    if (!asked) {
      this.confirmationTimes.set(kind, { at: now, last: now });
      return false;
    }
    const separate = isSecondPress(asked.at, asked.last, now);
    asked.last = now;
    return separate;
  }

  leave(event?: MouseEvent): void {
    if (this.applyInFlight()) {
      return;
    }
    if (this.leaveCount() > 0) {
      if (this.leaveAsked() !== 'close') {
        this.leaveAsked.set('close');
        this.confirmationAsked('close');
        return;
      }
      if (!this.isSeparatePress('close', event)) {
        return;
      }
    } else if (this.applyUncertain()) {
      if (!this.closeUncertainAsked()) {
        this.closeUncertainAsked.set(true);
        this.confirmationAsked('close-uncertain');
        return;
      }
      if (!this.isSeparatePress('close-uncertain', event)) {
        return;
      }
    }
    this.close();
  }

  private scopeSummary(plan: PlanView) {
    const breakdown = scopeBreakdown(plan);
    if (!this.scopeOffered() && breakdown.create.shared === 0 && breakdown.moved.length === 0) {
      return null;
    }
    return {
      create: breakdown.create,
      moved: breakdown.moved.map((move) => ({
        label: `${move.from === null ? '未仕分け' : scopeLabel(move.from)} → ${scopeLabel(move.to)}`,
        count: move.count,
      })),
      complete: breakdown.complete,
    };
  }

  private pairingView(group: NlReconciliationGroup, picked: (number | null)[] | undefined) {
    const { over, slots } = pairingSlots(group);
    const lines = group.lines.map((line, index) => `CSV ${index + 1}: ${line.line} 行目 ${line.merchant}`);
    const existing = group.existing.map(
      (item, index) =>
        `既存 ${index + 1}: ${existingDateTime(item.usage_date)} ${item.merchant} ${scopeLabel(item.scope)}` +
        (item.is_edited ? ' 編集済み' : ''),
    );
    const picks =
      picked && picked.length === slots ? picked : Array.from({ length: slots }, (): number | null => null);
    const labels = over === 'lines' ? lines : existing;
    return {
      slots: labels.slice(0, slots).map((label, index) => ({ label, pick: picks[index] ?? null })),
      options: over === 'lines' ? existing : lines,
      ready: pairingReady(group, picks),
    };
  }

  private send(change: PlanChange, accepted?: () => void): void {
    const plan = this.plan();
    if (!plan || this.locked()) {
      return;
    }
    const generation = this.generation;
    const planId = plan.plan_id;
    this.changing.set(true);
    this.editsSending.set(false);
    this.changeFailure.set(null);
    this.applyFailure.set(null);
    this.resetArmed.set(false);
    this.changeSubscription = this.api.changeNlReconciliation(planId, change).subscribe({
      next: (next) => {
        if (!this.current(generation)) {
          return;
        }
        if (!isRenderablePlan(next)) {
          this.reread(planId, generation, describeChangeFailure(0, null).message, 'keep');
          return;
        }
        this.changing.set(false);
        this.plan.set(next);
        accepted?.();
      },
      error: (failure: unknown) => {
        if (!this.current(generation)) {
          return;
        }
        const response = failure as { status?: number; error?: unknown } | null;
        const described = describeChangeFailure(response?.status ?? 0, response?.error ?? null);
        switch (described.action) {
          case 'dead':
            this.dropPlan(described.message, true);
            break;
          case 'signed-out':
            this.dropPlan(described.message, false);
            break;
          case 'frozen':
            this.changing.set(false);
            this.frozen.set(true);
            this.changeFailure.set(described.message);
            this.editState.set({ ...NO_EDITS, lost: this.leaveCount() });
            break;
          case 'keep':
            this.changing.set(false);
            this.changeFailure.set(described.message);
            break;
          case 'reread':
            this.reread(
              planId,
              generation,
              described.message,
              response?.status === 409 || response?.status === 422 ? 'dead' : 'keep',
            );
            break;
        }
      },
    });
  }

  private reread(
    planId: string,
    generation: number,
    message: string,
    onFailure: 'dead' | 'keep',
    about: 'change' | 'apply' = 'change',
  ): void {
    if (about === 'apply') {
      this.editsSending.set(false);
    }
    this.changing.set(true);
    const read = this.api.readNlReconciliation(planId);
    const bounded = about === 'apply' ? read.pipe(timeout({ first: RESULT_TIMEOUT_MS })) : read;
    this.changeSubscription = bounded.subscribe({
      next: (plan) => {
        if (!this.current(generation)) {
          return;
        }
        if (!isRenderablePlan(plan)) {
          this.dropPlan(describeChangeFailure(409, { detail: 'this reconciliation plan can no longer be used' }).message, true);
          return;
        }
        this.changing.set(false);
        this.plan.set(plan);
        if (about === 'apply') {
          this.applyFailure.set(message);
          this.applySettling.set(false);
        } else {
          this.changeFailure.set(message);
        }
      },
      error: (failure: unknown) => {
        if (!this.current(generation)) {
          return;
        }
        const response = failure as { status?: number; error?: unknown } | null;
        const described = describeChangeFailure(response?.status ?? 0, response?.error ?? null);
        if (described.action === 'signed-out') {
          this.dropPlan(described.message, false);
        } else if (described.action === 'dead' || onFailure === 'dead') {
          this.dropPlan(describeChangeFailure(409, { detail: 'this reconciliation plan can no longer be used' }).message, true);
        } else {
          this.changing.set(false);
          this.changeFailure.set('通信できませんでした。接続を確認してもう一度お試しください。');
        }
      },
    });
  }

  private dropPlan(message: string, canRecompare: boolean): void {
    this.forgetDecisions();
    this.forgetApplication(canRecompare);
    this.plan.set(null);
    this.pages.set({ ...FIRST_PAGES });
    this.changeFailure.set(message);
    this.planDead.set(canRecompare);
  }

  private forgetDecisions(): void {
    this.changeSubscription?.unsubscribe();
    this.changeSubscription = null;
    this.changing.set(false);
    this.applySettling.set(false);
    this.changeFailure.set(null);
    this.planDead.set(false);
    this.frozen.set(false);
    this.resetArmed.set(false);
    this.picks.set({});
    this.consented.set(null);
    this.deleteShown.set({ fingerprint: '', pages: [] });
    this.deleteSeen.set([]);
    this.editState.set(NO_EDITS);
    this.focusEditor.set(null);
    this.editsSending.set(false);
    this.editsAccepted.set(false);
    this.leaveAsked.set(null);
    this.editRequests = 0;
  }

  private forgetApplication(reread = true): void {
    if (this.applyRetryTimer !== null) {
      clearTimeout(this.applyRetryTimer);
      this.applyRetryTimer = null;
    }
    const sent = this.applySent;
    if (reread && sent && sent.unknown && !sent.announced) {
      this.rereadLedger(sent);
    }
    this.applying.set('idle');
    this.applySettling.set(false);
    this.closeUncertainAsked.set(false);
    this.confirming.set(null);
    this.applyFailure.set(null);
    this.applyUncertain.set(false);
    this.applyKey = null;
    this.applySent = null;
    this.applyRetries = 0;
  }


  openApply(): void {
    const plan = this.plan();
    if (plan && this.applyBox()?.enabled) {
      this.applyFailure.set(null);
      this.confirming.set(renderingOf(plan));
    }
  }

  cancelApply(): void {
    this.confirming.set(null);
    this.applyOpener()?.nativeElement.focus();
  }

  submitApply(): void {
    const plan = this.plan();
    const confirm = this.applyConfirm();
    if (!plan || !confirm || !confirm.complete || !this.applyBox()?.enabled) {
      return;
    }
    if (this.editsUnsaved() > 0 || this.openCount() > 0 || confirm.scopes?.complete === false) {
      return;
    }
    const rendering = renderingOf(plan);
    const kept = this.applyKey;
    const key = kept !== null && sameRendering(kept, rendering) ? kept.key : crypto.randomUUID();
    const application = planApplication(plan, key);
    if (!application) {
      return;
    }
    this.applyKey = { ...rendering, key };
    const sent: SentApplication = {
      planId: plan.plan_id,
      months: { paymentMonth: plan.statement.payment_month, usageMonths: affectedUsageMonths(plan) },
      announced: false,
      unknown: this.applySent?.unknown ?? false,
      finished: false,
      absences: 0,
    };
    this.applySent = sent;
    this.applyRetries = 0;
    this.confirming.set(null);
    this.applyFailure.set(null);
    this.post(sent, application, this.generation);
  }

  checkApplied(): void {
    if (this.applySent && this.applying() === 'idle') {
      this.closeUncertainAsked.set(false);
      this.lookUp(this.applySent, this.generation);
    }
  }

  closeApplied(): void {
    this.appliedResult.set(null);
  }

  startAnother(): void {
    this.closeApplied();
    this.picker().focusChoose();
  }

  private post(sent: SentApplication, application: PlanApplication, generation: number): void {
    if (this.current(generation)) {
      this.applying.set('sending');
    }
    this.api.applyNlReconciliation(sent.planId, application).pipe(timeout({ first: APPLY_TIMEOUT_MS })).subscribe({
      next: (result) => {
        if (isApplyResult(result) && result.plan_id === sent.planId) {
          this.settled(result, generation, sent);
          return;
        }
        sent.unknown = true;
        this.lookUp(sent, generation);
      },
      error: (failure: unknown) => {
        const response = failure as
          | { status?: number; error?: unknown; headers?: { get(name: string): string | null } }
          | null;
        const described = describeApplyFailure(response?.status ?? 0, response?.error ?? null, sent.unknown);
        if (described.action === 'result' || described.action === 'finished') {
          if (described.action === 'result') {
            sent.unknown = true;
          } else {
            sent.finished = true;
          }
          this.lookUp(sent, generation);
          return;
        }
        if (!this.current(generation)) {
          return;
        }
        switch (described.action) {
          case 'retry':
            if (this.applyRetries < APPLY_RETRIES) {
              this.applyRetries += 1;
              const wait = retryDelaySeconds(response?.headers?.get('Retry-After')) * 1000;
              this.applyRetryTimer = setTimeout(() => {
                this.applyRetryTimer = null;
                if (this.current(generation)) {
                  this.post(sent, application, generation);
                }
              }, wait);
              return;
            }
            this.applying.set('idle');
            this.applyFailure.set(described.message);
            return;
          case 'reread':
            this.applyKey = null;
            this.applying.set('idle');
            this.applySettling.set(true);
            this.reread(sent.planId, generation, described.message, 'dead', 'apply');
            return;
          case 'dead':
            this.applying.set('idle');
            this.dropPlan(described.message, true);
            return;
          case 'signed-out':
            this.applying.set('idle');
            this.dropPlan(described.message, false);
            return;
          default:
            this.applying.set('idle');
            this.applyFailure.set(described.message);
        }
      },
    });
  }

  private lookUp(sent: SentApplication, generation: number): void {
    if (this.current(generation)) {
      this.applying.set('checking');
      this.applyFailure.set(null);
    }
    this.api.readNlReconciliationResult(sent.planId).pipe(timeout({ first: RESULT_TIMEOUT_MS })).subscribe({
      next: (result) => {
        if (isApplyResult(result) && result.plan_id === sent.planId) {
          this.settled(result, generation, sent);
        } else {
          this.unsettled(sent, generation);
        }
      },
      error: (failure: unknown) => {
        const response = failure as { status?: number; error?: { detail?: unknown } | null } | null;
        const status = response?.status ?? 0;
        if (status === 409 && response?.error?.detail === PLAN_NOT_USABLE) {
          this.absent(sent, generation);
        } else if (status === 401 || status === 403) {
          if (this.current(generation)) {
            this.applying.set('idle');
            this.dropPlan(describeApplyFailure(status, null, true).message, false);
          }
        } else {
          this.unsettled(sent, generation);
        }
      },
    });
  }

  private absent(sent: SentApplication, generation: number): void {
    if (!this.current(generation)) {
      if (sent.unknown) {
        this.rereadLedger(sent);
      }
      return;
    }
    if (sent.finished) {
      this.applying.set('idle');
      this.dropPlan(describeApplyFailure(409, { detail: PLAN_NOT_USABLE }, false).message, true);
      return;
    }
    sent.absences += 1;
    if (sent.absences === 1) {
      this.applyRetryTimer = setTimeout(() => {
        this.applyRetryTimer = null;
        if (this.current(generation)) {
          this.lookUp(sent, generation);
        }
      }, APPLY_SETTLE_WAIT_MS);
      return;
    }
    sent.absences = 0;
    this.applying.set('idle');
    this.applyUncertain.set(false);
    this.applyFailure.set('登録されていません。もう一度お試しください。');
  }

  private unsettled(sent: SentApplication, generation: number): void {
    sent.unknown = true;
    this.rereadLedger(sent);
    if (!this.current(generation)) {
      return;
    }
    this.applying.set('idle');
    this.applyUncertain.set(true);
    this.applyFailure.set('登録できたか確認できませんでした。');
  }

  private rereadLedger(sent: SentApplication): void {
    this.rereadMonths(sent.months.usageMonths);
  }

  private rereadMonths(usageMonths: string[]): void {
    this.dashboard.refreshDashboardMonths(usageMonths, LEDGER_NOT_REREAD);
    this.dashboard.refresh();
  }

  private settled(result: NlReconciliationResult, generation: number, sent: SentApplication): void {
    if (!sent.announced) {
      sent.announced = true;
      this.rereadLedger(sent);
      if (this.current(generation)) {
        this.applied.emit(sent.months);
      } else {
        this.dashboard.notice.set(APPLIED_AFTER_CLOSE);
        this.dashboard.noticeTone.set('success');
      }
    }
    if (!this.current(generation)) {
      return;
    }
    this.invalidate();
    this.appliedResult.set(result);
  }

  close(): void {
    this.invalidate();
  }

  private current(generation: number): boolean {
    return generation === this.generation;
  }

  private invalidate(): number {
    this.generation += 1;
    this.subscription?.unsubscribe();
    this.subscription = null;
    this.forgetDecisions();
    this.forgetApplication();
    this.appliedResult.set(null);
    this.bytes = null;
    this.chosen.set(null);
    this.dropProblem.set(null);
    this.format.set(null);
    this.plan.set(null);
    this.failure.set(null);
    this.pending.set(null);
    this.pages.set({ ...FIRST_PAGES });
    this.adding.set(false);
    this.additionsAdded.set(null);
    this.additionsFailure.set(null);
    this.additionsResend.set(false);
    this.addition = null;
    return this.generation;
  }

  private fail(stage: 'format' | 'compare', generation: number, failure: unknown): void {
    if (!this.current(generation)) {
      return;
    }
    this.pending.set(null);
    const response = failure as { status?: number; error?: { detail?: unknown } | null } | null;
    this.failure.set(describeStatementFailure(stage, response?.status ?? 0, response?.error?.detail));
  }
}
