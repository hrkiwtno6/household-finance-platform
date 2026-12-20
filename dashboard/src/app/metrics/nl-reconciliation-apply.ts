import type {
  NlReconciliationResult,
  NlReconciliationResultExceptions,
  PlanApplication,
  PlanView,
} from '../core/api';
import type { ConsentState } from './nl-reconciliation-decisions';


const FINGERPRINT = /^[0-9a-f]{64}$/;
const KEY = /^[A-Za-z0-9_-]{16,64}$/;

export type ApplyBlock = 'reasons' | 'editing' | 'unsaved' | 'consent' | 'busy' | 'unsupported' | null;

export function applyBlock(
  plan: PlanView,
  consent: ConsentState,
  busy: boolean,
  canMakeKey: boolean,
  unsaved = false,
  editing = false,
): ApplyBlock {
  if (plan.applicable !== true || plan.blocked_reasons.length > 0 || !FINGERPRINT.test(plan.effect_fingerprint)) {
    return 'reasons';
  }
  if (editing) {
    return 'editing';
  }
  if (unsaved) {
    return 'unsaved';
  }
  if (consent === 'needed') {
    return 'consent';
  }
  if (!canMakeKey) {
    return 'unsupported';
  }
  return busy ? 'busy' : null;
}

export function canApply(
  plan: PlanView,
  consent: ConsentState,
  busy: boolean,
  canMakeKey: boolean,
  unsaved = false,
  editing = false,
): boolean {
  return applyBlock(plan, consent, busy, canMakeKey, unsaved, editing) === null;
}

export function applyHint(block: ApplyBlock): string {
  switch (block) {
    case 'reasons':
      return '上の理由が無くなると、登録できます。';
    case 'editing':
      return '店名の入力が途中です。決定するか、やめてください。';
    case 'unsaved':
      return '保存していない変更があります。保存するか、取り消してください。';
    case 'consent':
      return '削除になる明細の確認が要ります。';
    case 'unsupported':
      return 'このブラウザでは登録できません。';
    default:
      return '';
  }
}

export function planApplication(plan: PlanView, idempotencyKey: string): PlanApplication | null {
  if (typeof idempotencyKey !== 'string' || !KEY.test(idempotencyKey)) {
    return null;
  }
  if (typeof plan.effect_fingerprint !== 'string' || !FINGERPRINT.test(plan.effect_fingerprint)) {
    return null;
  }
  return {
    expected_preview_version: plan.preview_version,
    idempotency_key: idempotencyKey,
    effect_fingerprint: plan.effect_fingerprint,
  };
}

export function affectedUsageMonths(plan: PlanView): string[] {
  const months = new Set<string>();
  const add = (value: string | undefined): void => {
    const match = /^(\d{4}-\d{2})-\d{2}/.exec(value ?? '');
    if (match) {
      months.add(match[1]);
    }
  };
  for (const group of plan.groups) {
    for (const operation of group.operations) {
      if (operation.included === false) {
        continue;
      }
      if (operation.kind === 'create') {
        add(group.usage_day);
      } else if (operation.kind === 'update' || operation.kind === 'delete') {
        add(group.existing.find((item) => item.detail_id === operation.detail_id)?.usage_date);
      }
    }
  }
  return [...months].sort();
}

export type ApplyFailureAction =
  | 'retry'
  | 'reread'
  | 'result'
  | 'finished'
  | 'dead'
  | 'keep'
  | 'signed-out';

export interface ApplyFailure {
  action: ApplyFailureAction;
  message: string;
}

const PLAN_NOT_USABLE = 'this reconciliation plan can no longer be used';
export const APPLY_UNKNOWN = '登録できたかを確かめています。';

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function describeApplyFailure(status: number, body: unknown, unknownBefore: boolean): ApplyFailure {
  const detail = isRecord(body) ? body['detail'] : undefined;
  const detailCode = isRecord(detail) && typeof detail['code'] === 'string' ? detail['code'] : null;
  const topCode = isRecord(body) && typeof body['code'] === 'string' ? body['code'] : null;
  switch (status) {
    case 409:
      if (topCode === 'ledger_busy') {
        return { action: 'retry', message: '混み合っています。少し待ってから、もう一度押してください。' };
      }
      if (detailCode === 'already_applied') {
        return { action: 'finished', message: '' };
      }
      if (detailCode === 'preview_version_conflict' || detailCode === 'effect_changed') {
        return { action: 'reread', message: '内容が変わりました。確認し直してください。' };
      }
      if (detailCode === 'not_applicable') {
        return { action: 'reread', message: 'この内容は、いまは登録できません。' };
      }
      if (detail === PLAN_NOT_USABLE) {
        return unknownBefore
          ? { action: 'finished', message: '' }
          : { action: 'dead', message: 'この比較の結果は使えなくなりました。比較し直してください。' };
      }
      return { action: 'reread', message: '登録できませんでした。内容を読み直しました。' };
    case 401:
      return { action: 'signed-out', message: 'ログインの有効期限が切れました。ログインし直してください。' };
    case 403:
      return { action: 'signed-out', message: 'この操作は許可されていません。' };
    case 413:
    case 415:
    case 422:
      return {
        action: 'keep',
        message: '登録できませんでした。画面を読み込み直して、もう一度お試しください。',
      };
    default:
      return { action: 'result', message: APPLY_UNKNOWN };
  }
}

export function retryDelaySeconds(retryAfter: string | null | undefined): number {
  const seconds = Number((retryAfter ?? '').trim());
  if (!Number.isFinite(seconds) || (retryAfter ?? '').trim() === '') {
    return 1;
  }
  return Math.min(5, Math.max(1, Math.ceil(seconds)));
}

const RESULT_NUMBERS = {
  counts: ['created', 'updated', 'unchanged', 'deleted'],
  exceptions: ['updates_declined', 'deletes_kept', 'deletes_withheld', 'merchants_kept', 'lines_skipped'],
} as const;

export function isApplyResult(value: unknown): value is NlReconciliationResult {
  if (
    !isRecord(value) ||
    typeof value['plan_id'] !== 'string' ||
    typeof value['payment_month'] !== 'string' ||
    typeof value['complete'] !== 'boolean'
  ) {
    return false;
  }
  return (['counts', 'exceptions'] as const).every((part) => {
    const numbers = value[part];
    return (
      isRecord(numbers) &&
      RESULT_NUMBERS[part].every((key) => typeof numbers[key] === 'number' && !Number.isNaN(numbers[key]))
    );
  });
}

const EXCEPTION_LABELS: readonly [keyof NlReconciliationResultExceptions, string, string][] = [
  ['updates_declined', '更新しなかった明細', '件'],
  ['deletes_kept', '削除しなかった明細（取消）', '件'],
  ['deletes_withheld', '削除しなかった明細（内訳・レシート）', '件'],
  ['merchants_kept', '店名を残した明細', '件'],
  ['lines_skipped', '登録しなかった行', '行'],
];

export function resultExceptions(result: NlReconciliationResult): string[] {
  return EXCEPTION_LABELS.filter(([key]) => result.exceptions[key] > 0).map(
    ([key, label, unit]) => `${label} ${result.exceptions[key]} ${unit}`,
  );
}

export function resultSummary(result: NlReconciliationResult): string {
  return result.complete ? 'CSV の内容を、すべて反映しました。' : '反映しなかったものがあります（上の件数）。';
}
