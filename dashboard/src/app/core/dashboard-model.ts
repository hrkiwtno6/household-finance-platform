import type { AdvanceMemberItem } from './api';
import { UI_COPY } from '../shared/ui-copy';

export type DashboardScopeKey = 'share' | 'mine';

export type RowDivision = DashboardScopeKey | (string & {});

export function apiScopeOf(scope: DashboardScopeKey): 'shared' | 'personal' {
  return scope === 'share' ? 'shared' : 'personal';
}

export type DashboardDetailTarget = DashboardScopeKey | 'trend';

export const TRANSACTION_ORIGINS = ['import', 'manual', 'receipt', 'advance'] as const;
export type TransactionOrigin = (typeof TRANSACTION_ORIGINS)[number];

export function transactionOriginOf(item: {
  transaction_id?: string | null;
  source?: string | null;
  advance_group_id?: string | null;
}): TransactionOrigin {
  if (item.advance_group_id) return 'advance';
  if (isReceiptSource(item.source)) return 'receipt';
  if ((item.transaction_id ?? '').startsWith('manual-')) return 'manual';
  return 'import';
}

export function isReceiptSource(source: string | null | undefined): boolean {
  return source === 'receipt_image_v1';
}

export function cardTextOf(item: { card_label?: string | null; source?: string | null }): string {
  if (item.card_label) return item.card_label;
  return isReceiptSource(item.source) ? UI_COPY.ledger.origins.receipt : '—';
}

export interface TrendPoint {
  key: string;
  label: string;
  shareTotal: number;
  mineTotal: number;
  unsortedTotal?: number;
}

export interface MonthOption {
  key: string;
  label: string;
}

export interface ScopeTransactionRow {
  id: number;
  transactionId: string;
  scope: DashboardScopeKey;
  apiScope: 'shared' | 'personal' | null;
  usageDate: string;
  dateKey: string;
  merchant: string;
  merchantNormalized: string;
  category: string;
  apiCategory: string | null;
  categorySource: string;
  sourceRecordId: string;
  signedAmount: number;
  source: string;
  sourceKey: string;
  cardId: string | null;
  cardLabel: string | null;
  needsReview: boolean;
  isEdited: boolean;
  isManual: boolean;
  advanceGroupId: string | null;
  advancePayerUserId: string | null;
  advanceRegisteredBy: string | null;
  origin: TransactionOrigin;
  ownerUserId: string | null;
  advanceTotal: number | null;
  advanceMembers: AdvanceMemberItem[] | null;
  merchantLearnable: boolean;
}

export interface TrendTransactionRow extends ScopeTransactionRow {}
