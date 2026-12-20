import type { NlReconciliationGroup, PlanChange, PlanView } from '../core/api';
import { RECONCILIATION_PAGE_SIZE } from './nl-reconciliation-view';


export type NearDecision = 'same' | 'different';

export interface PairingSlots {
  over: 'lines' | 'existing';
  slots: number;
  choices: number;
}

export function decisionsOffered(plan: PlanView): boolean {
  return !plan.blocked_reasons.includes('other_members_rows');
}

export function pairingSlots(group: NlReconciliationGroup): PairingSlots {
  const lines = group.lines.length;
  const existing = group.existing.length;
  return lines <= existing
    ? { over: 'lines', slots: lines, choices: existing }
    : { over: 'existing', slots: existing, choices: lines };
}

export function pairingReady(group: NlReconciliationGroup, picks: readonly (number | null)[]): boolean {
  const { slots, choices } = pairingSlots(group);
  if (slots === 0 || picks.length !== slots) {
    return false;
  }
  const seen = new Set<number>();
  for (const pick of picks) {
    if (pick === null || !Number.isInteger(pick) || pick < 0 || pick >= choices || seen.has(pick)) {
      return false;
    }
    seen.add(pick);
  }
  return true;
}

export function pairingChange(
  plan: PlanView,
  group: NlReconciliationGroup,
  picks: readonly (number | null)[],
): PlanChange | null {
  if (group.status !== 'needs_choice' || !pairingReady(group, picks)) {
    return null;
  }
  const { over } = pairingSlots(group);
  const pairs = picks.map((pick, slot) => {
    const chosen = pick as number;
    return over === 'lines'
      ? { line: group.lines[slot].line, detail_id: group.existing[chosen].detail_id }
      : { line: group.lines[chosen].line, detail_id: group.existing[slot].detail_id };
  });
  return {
    expected_preview_version: plan.preview_version,
    pairings: [{ group_ref: group.group_ref, pairs }],
  };
}

export function nearDecisionChange(
  plan: PlanView,
  candidate: { line: number; detail_id: number },
  decision: NearDecision | null,
): PlanChange | null {
  const known = plan.near_candidates.some(
    (near) => near.line === candidate.line && near.detail_id === candidate.detail_id,
  );
  if (!known || (decision !== 'same' && decision !== 'different' && decision !== null)) {
    return null;
  }
  return {
    expected_preview_version: plan.preview_version,
    near_decisions: [{ line: candidate.line, detail_id: candidate.detail_id, decision }],
  };
}

export function consentChange(plan: PlanView, confirmed: boolean): PlanChange {
  return {
    expected_preview_version: plan.preview_version,
    target: confirmed
      ? { confirmed: true, deletes_fingerprint: plan.target.deletes_fingerprint }
      : { confirmed: false },
  };
}

export function resetChange(plan: PlanView): PlanChange {
  return { expected_preview_version: plan.preview_version, reset: true };
}

export type ConsentState = 'none' | 'needed' | 'confirmed';

export function consentState(plan: PlanView, consented: string | null): ConsentState {
  if (plan.summary.delete === 0) {
    return 'none';
  }
  return plan.target.confirmed === true && consented !== null && consented === plan.target.deletes_fingerprint
    ? 'confirmed'
    : 'needed';
}

export function consentReady(
  plan: PlanView,
  shownPages: readonly number[],
  deleteRows: number,
  busy: boolean,
): boolean {
  if (busy || !decisionsOffered(plan)) {
    return false;
  }
  const pages = Math.max(1, Math.ceil(deleteRows / RECONCILIATION_PAGE_SIZE));
  for (let page = 0; page < pages; page += 1) {
    if (!shownPages.includes(page)) {
      return false;
    }
  }
  return true;
}

export function deleteRowsSeen(rowKeys: readonly string[], seen: readonly string[]): boolean {
  const known = new Set(seen);
  return rowKeys.every((key) => known.has(key));
}

export type ChangeFailureAction = 'dead' | 'reread' | 'keep' | 'frozen' | 'signed-out';

export interface ChangeFailure {
  action: ChangeFailureAction;
  message: string;
}

const PLAN_NOT_USABLE = 'this reconciliation plan can no longer be used';

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function describeChangeFailure(status: number, body: unknown): ChangeFailure {
  const detail = isRecord(body) ? body['detail'] : undefined;
  const detailCode = isRecord(detail) && typeof detail['code'] === 'string' ? detail['code'] : null;
  const topCode = isRecord(body) && typeof body['code'] === 'string' ? body['code'] : null;
  switch (status) {
    case 409:
      if (detail === PLAN_NOT_USABLE) {
        return { action: 'dead', message: 'この比較の結果は使えなくなりました。比較し直してください。' };
      }
      if (detailCode === 'preview_version_conflict') {
        return {
          action: 'reread',
          message: 'ほかの操作で内容が変わったため、読み直しました。もう一度選んでください。',
        };
      }
      if (topCode === 'ledger_busy') {
        return { action: 'keep', message: '混み合っています。少し待ってから、もう一度押してください。' };
      }
      return { action: 'reread', message: '保存できませんでした。内容を読み直しました。' };
    case 422:
      return { action: 'reread', message: 'この選択は受け付けられませんでした。内容を読み直しました。' };
    case 429:
      return { action: 'frozen', message: 'この比較では、これ以上決定を変えられません。' };
    case 401:
      return { action: 'signed-out', message: 'ログインの有効期限が切れました。ログインし直してください。' };
    case 403:
      return { action: 'signed-out', message: 'この操作は許可されていません。' };
    default:
      return { action: 'reread', message: '保存できたか確認できませんでした。内容を読み直します。' };
  }
}
