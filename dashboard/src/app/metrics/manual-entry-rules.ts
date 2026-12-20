import type { ManualTransactionCreatePayload } from '../core/api';
import { DashboardScopeKey, apiScopeOf } from '../core/dashboard-model';
import { MAX_MERCHANT_LENGTH, MerchantProblem, merchantProblem, normalizedMerchant } from '../shared/merchant-name';
import { dateKey } from '../shared/calendar';
import { formatYen } from '../shared/yen';

export const MAX_TRANSACTION_AMOUNT = 999_999;

export type AmountProblem = 'not-integer' | 'too-small' | 'too-large';

export type EntryDisplayScope = DashboardScopeKey | 'all';

export interface EntryCard {
  card_id: string;
  is_default: boolean;
}

export interface ManualEntry {
  usageDate: string;
  merchant: string;
  cardId: string;
  category: string;
  amount: number;
  advance: boolean;
  payerUserId: string;
  scope: DashboardScopeKey;
  scopeChosen: boolean;
  dateChosen: boolean;
  month: string;
}

export function amountProblem(amount: number): AmountProblem | null {
  if (!Number.isInteger(amount)) return 'not-integer';
  if (amount < 1) return 'too-small';
  if (amount > MAX_TRANSACTION_AMOUNT) return 'too-large';
  return null;
}

export function amountMessage(problem: AmountProblem | null): string {
  switch (problem) {
    case 'not-integer': return '整数で入力してください';
    case 'too-small': return '1円以上で入力してください';
    case 'too-large': return '登録可能な桁数を超えています';
    default: return '';
  }
}

export function merchantMessage(problem: MerchantProblem | null): string {
  switch (problem) {
    case 'blank': return '利用先を入力してください';
    case 'too-long': return `${MAX_MERCHANT_LENGTH}文字以内で入力してください`;
    case 'control': return '制御文字は入力できません';
    case 'malformed': return '使えない文字が含まれています';
    default: return '';
  }
}

function firstOfMonth(month: string): string {
  return `${month}-01T12:00`;
}

function scopeFor(displayScope: EntryDisplayScope, otherwise: DashboardScopeKey): DashboardScopeKey {
  return displayScope === 'all' ? otherwise : displayScope;
}

export function initialEntry(month: string, displayScope: EntryDisplayScope): ManualEntry {
  return {
    usageDate: firstOfMonth(month),
    merchant: '',
    cardId: '',
    category: 'uncategorized',
    amount: 0,
    advance: false,
    payerUserId: '',
    scope: scopeFor(displayScope, 'share'),
    scopeChosen: false,
    dateChosen: false,
    month,
  };
}

export function onOfferedCard(entry: ManualEntry, cards: readonly EntryCard[]): ManualEntry {
  if (cards.some((card) => card.card_id === entry.cardId)) {
    return entry;
  }
  const cardId = (cards.find((card) => card.is_default) ?? cards[0])?.card_id ?? '';
  return cardId === entry.cardId ? entry : { ...entry, cardId };
}

export function onAnOfferedCard(entry: ManualEntry, cards: readonly EntryCard[] | null): boolean {
  return !!cards && cards.some((card) => card.card_id === entry.cardId);
}

export function canRegister(entry: ManualEntry): boolean {
  return !!entry.usageDate
    && merchantProblem(entry.merchant) === null
    && !!entry.category
    && amountProblem(entry.amount) === null;
}

export function createPayload(entry: ManualEntry, selfUserId: string): ManualTransactionCreatePayload {
  const payload: ManualTransactionCreatePayload = {
    card_id: entry.cardId,
    usage_date: entry.usageDate,
    amount: entry.amount,
    merchant: normalizedMerchant(entry.merchant),
    category: entry.category,
    scope: entry.advance ? 'personal' : apiScopeOf(entry.scope),
  };
  if (entry.advance) {
    payload.is_advance = true;
    payload.advance_payer_user_id = entry.payerUserId || selfUserId;
  }
  return payload;
}

export function followConditions(entry: ManualEntry, month: string, displayScope: EntryDisplayScope): ManualEntry {
  const scope = entry.scopeChosen ? entry.scope : scopeFor(displayScope, entry.scope);
  if (month === entry.month && scope === entry.scope) {
    return entry;
  }
  return {
    ...entry,
    scope,
    month,
    usageDate: month === entry.month ? entry.usageDate : firstOfMonth(month),
    dateChosen: month === entry.month ? entry.dateChosen : false,
  };
}

export function withoutSharedLedger(entry: ManualEntry): ManualEntry {
  return entry.scope === 'share' ? { ...entry, scope: 'mine', scopeChosen: false } : entry;
}

export function afterRegistered(entry: ManualEntry, displayScope: EntryDisplayScope): ManualEntry {
  return {
    ...entry,
    usageDate: firstOfMonth(entry.month),
    dateChosen: false,
    merchant: '',
    amount: 0,
    advance: false,
    scope: scopeFor(displayScope, entry.scope),
    scopeChosen: false,
  };
}

export function localDateTimeValue(now: Date): string {
  const two = (value: number) => String(value).padStart(2, '0');
  return `${dateKey(now)}T${two(now.getHours())}:${two(now.getMinutes())}`;
}

export function stillAsSent(sent: ManualEntry, current: ManualEntry): boolean {
  return sent.merchant === current.merchant
    && sent.amount === current.amount
    && sent.advance === current.advance
    && sent.payerUserId === current.payerUserId
    && sent.cardId === current.cardId
    && sent.category === current.category
    && !(current.dateChosen && (!sent.dateChosen || sent.usageDate !== current.usageDate))
    && !(current.scopeChosen && (!sent.scopeChosen || sent.scope !== current.scope));
}

function sentLabel(sent: ManualEntry): string {
  return `「${normalizedMerchant(sent.merchant)}」${formatYen(sent.amount)}`;
}

export function registeredText(sent: ManualEntry, changedSince: boolean): string {
  if (!changedSince) {
    return sent.advance ? '立て替えとして登録しました。' : '手動明細を登録しました。';
  }
  return `${sentLabel(sent)} を${sent.advance ? '立て替えとして' : ''}登録しました。`;
}

export function refusedText(sent: ManualEntry, changedSince: boolean, detail: unknown): string {
  const reason = typeof detail === 'string' && detail ? detail : reusedKeyReason(detail);
  if (!changedSince) {
    return reason || '明細を登録できませんでした。';
  }
  return reason ? `${sentLabel(sent)}: ${reason}` : `${sentLabel(sent)} は登録できませんでした。`;
}

function reusedKeyReason(detail: unknown): string {
  const code = typeof detail === 'object' && detail !== null ? (detail as { code?: unknown }).code : undefined;
  return code === 'idempotency_key_reused'
    ? '送ったあとに内容を直したため、登録しませんでした。直す前の内容が登録されていないか一覧で確かめ、キャンセルしてから入れ直してください。'
    : '';
}

export function entrySummary(entry: ManualEntry, scopeLabel: string): string {
  const amount = amountProblem(entry.amount) === null ? ` ${formatYen(entry.amount)} を` : '';
  if (entry.advance) {
    return `立て替え明細として、個人ごとに${amount}登録します`;
  }
  return `${scopeLabel}の明細として${amount}登録します`;
}
