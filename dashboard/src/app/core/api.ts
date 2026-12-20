import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { apiUrl } from './api-base-url';

export interface ReceiptLineItem {
  line_number: number;
  name: string;
  amount: number;
  category?: string | null;
  category_source?: string | null;
  ai_category?: string | null;
  ai_confidence?: number | null;
  ai_model?: string | null;
  ai_prompt_version?: string | null;
  confirmed_at?: string | null;
  memo?: string | null;
}

export interface ReceiptReading {
  receipt_id: string;
  transaction_id: string;
  merchant: string;
  usage_date?: string | null;
  amount: number;
  line_items: ReceiptLineItem[];
}

export interface ReceiptLineItemCorrection {
  line_number: number;
  category?: string;
  memo?: string;
}

export interface NlFormatCheckResult {
  upload_id: string;
  encoding: string;
  byte_count: number;
  row_count: number;
  excluded_lines: number;
  card_holder: string;
  card_name: string;
  checks: string[][];
}

export interface NlStatementRowsAdded {
  added: number;
}

export interface NlReconciliationStatement {
  payment_month: string;
  card_label: string;
  currency: string;
  line_count: number;
  signed_total: number;
}

export interface NlReconciliationExcluded {
  manual: number;
  advance: number;
  other_card: number;
  other_currency: number;
  other_statement: number;
}

export interface NlReconciliationTarget {
  window_from: string;
  window_to: string;
  confirmed: boolean;
  deletes_fingerprint: string;
  excluded: NlReconciliationExcluded;
}

export interface NlReconciliationLine {
  line: number;
  merchant: string;
  note: string;
}

export interface NlReconciliationExisting {
  detail_id: number;
  usage_date: string;
  amount: number;
  merchant: string;
  category: string | null;
  scope: string | null;
  is_edited: boolean;
  origin: string;
}

export interface NlReconciliationAfter {
  merchant: string;
  scope: string | null;
}

export interface NlReconciliationOperation {
  operation_id: string;
  kind: string;
  line: number | null;
  detail_id: number | null;
  changes: string[];
  included: boolean;
  cancellable: boolean;
  after: NlReconciliationAfter | null;
  editable: string[];
  protected: string[];
  withheld: string[];
}

export interface NlReconciliationGroup {
  group_ref: string;
  group_no: number;
  usage_day: string;
  signed_amount: number;
  lines: NlReconciliationLine[];
  existing: NlReconciliationExisting[];
  keep: number;
  create: number;
  delete: number;
  status: string;
  hold_reasons: string[];
  operations: NlReconciliationOperation[];
}

export interface NlReconciliationNearCandidate {
  line: number;
  detail_id: number;
  day_diff: number;
  decision: string | null;
}

export interface NlReconciliationHeldLine {
  line: number;
  usage_day: string;
  signed_amount: number;
  merchant: string;
  reason: string;
}

export interface NlReconciliationSkippedLine {
  line: number;
  usage_day: string;
  signed_amount: number;
  merchant: string;
  reason: string;
}

export interface NlReconciliationUnseen {
  rows: number;
}

export interface NlReconciliationSummary {
  csv_count: number;
  csv_signed_total: number;
  existing_count: number;
  existing_display_total: number;
  create: number;
  update: number;
  unchanged: number;
  delete: number;
  cancelled: number;
  withheld: number;
  skipped: number;
  needs_choice_groups: number;
  held_groups: number;
  planned_count: number;
  planned_display_total: number;
}

export interface PlanView {
  plan_id: string;
  preview_version: number;
  rule_version: string;
  expires_at: string;
  statement: NlReconciliationStatement;
  target: NlReconciliationTarget;
  applicable: boolean;
  blocked_reasons: string[];
  groups: NlReconciliationGroup[];
  near_candidates: NlReconciliationNearCandidate[];
  held_lines: NlReconciliationHeldLine[];
  skipped_lines: NlReconciliationSkippedLine[];
  hidden: NlReconciliationUnseen;
  shared_not_shown: NlReconciliationUnseen;
  summary: NlReconciliationSummary;
  effect_fingerprint: string;
}

export interface PlanAfterChange {
  merchant?: string | null;
  scope?: 'shared' | 'personal' | null;
}

export interface PlanOperationChange {
  operation_id: string;
  included?: boolean | null;
  after?: PlanAfterChange | null;
}

export interface PlanPair {
  line: number;
  detail_id: number;
}

export interface PlanPairing {
  group_ref: string;
  pairs: PlanPair[];
}

export interface PlanNearDecision {
  line: number;
  detail_id: number;
  decision: 'same' | 'different' | null;
}

export interface PlanTargetChange {
  confirmed: boolean;
  deletes_fingerprint?: string | null;
}

export interface PlanChange {
  expected_preview_version: number;
  operations?: PlanOperationChange[];
  pairings?: PlanPairing[];
  near_decisions?: PlanNearDecision[];
  target?: PlanTargetChange | null;
  reset?: boolean;
}

export interface PlanApplication {
  expected_preview_version: number;
  idempotency_key: string;
  effect_fingerprint: string;
}

export interface NlReconciliationResultCounts {
  created: number;
  updated: number;
  unchanged: number;
  deleted: number;
}

export interface NlReconciliationResultExceptions {
  updates_declined: number;
  deletes_kept: number;
  deletes_withheld: number;
  merchants_kept: number;
  lines_skipped: number;
}

export interface NlReconciliationResult {
  plan_id: string;
  applied_at: string;
  payment_month: string;
  statement_version: number;
  counts: NlReconciliationResultCounts;
  exceptions: NlReconciliationResultExceptions;
  complete: boolean;
}

export interface TransactionItem {
  id: number;
  transaction_id?: string | null;
  message_id?: string | null;
  source?: string | null;
  source_record_id?: string | null;
  scope?: 'shared' | 'personal' | null;
  usage_date: string;
  amount: number;
  merchant: string;
  is_edited?: boolean;
  merchant_normalized?: string | null;
  category?: string | null;
  category_source?: string | null;
  category_score?: number | null;
  needs_review?: boolean;
  category_feedback_status?: 'success' | 'failure' | null;
  category_feedback_updated_at?: string | null;
  deleted?: boolean;
  deleted_at?: string | null;
  deletion_reason?: string | null;
  advance_group_id?: string | null;
  advance_payer_user_id?: string | null;
  advance_registered_by?: string | null;
  personal_user_id?: string | null;
  advance_total?: number | null;
  advance_members?: AdvanceMemberItem[] | null;
  merchant_learnable?: boolean;
  card_id?: string | null;
  card_label?: string | null;
}

export interface AdvanceMemberItem {
  user_id: string;
  amount: number;
}

export interface TransactionUpsertPayload {
  usage_date: string;
  amount: number;
  merchant: string;
  category?: string | null;
  scope?: 'shared' | 'personal' | null;
  card_id?: string | null;
}

export interface TransactionOverridePayload extends TransactionUpsertPayload {
  remember_for_merchant?: boolean;
}

export interface ManualTransactionCreatePayload {
  card_id: string;
  usage_date: string;
  amount: number;
  merchant: string;
  category?: string | null;
  scope: 'shared' | 'personal';
  is_advance?: boolean;
  advance_payer_user_id?: string | null;
}

export interface RefileItem {
  transaction_id: string;
  from: { scope: 'shared' | 'personal' | null; owner_user_id: string };
  to: { scope: 'shared'; owner_user_id: null } | { scope: 'personal'; owner_user_id: string };
}

export interface RefileResponse {
  items: Array<{ transaction_id: string; scope: string | null; owner_user_id: string | null; changed: boolean }>;
}

export function isRowMovedRefusal(error: unknown): boolean {
  const refusal = error as { status?: number; error?: { code?: unknown } | null } | null;
  return refusal?.status === 409 && refusal?.error?.code === 'row_moved';
}

export function refusalSentence(error: unknown): string | null {
  const refusal = error as { status?: number; error?: { code?: unknown; detail?: unknown } | null } | null;
  if (refusal?.status !== 409) {
    return null;
  }
  const code = refusal.error?.code;
  const detail = refusal.error?.detail;
  if (typeof code !== 'string' || code === 'ledger_busy' || code === 'row_moved') {
    return null;
  }
  return typeof detail === 'string' && detail.trim() !== '' ? detail : null;
}

export function refusedStoredField(error: unknown): 'amount' | 'merchant' | 'both' | null {
  const refusal = error as { status?: number; error?: { detail?: unknown } | null } | null;
  const detail = refusal?.error?.detail;
  if (refusal?.status !== 422 || !Array.isArray(detail)) {
    return null;
  }
  const fields = detail.map((item: { loc?: unknown } | null) =>
    Array.isArray(item?.loc) ? item.loc[item.loc.length - 1] : null,
  );
  const amount = fields.includes('amount');
  const merchant = fields.includes('merchant');
  if (amount && merchant) {
    return 'both';
  }
  return amount ? 'amount' : merchant ? 'merchant' : null;
}

export interface ManualTransactionUpdatePayload {
  card_id?: string;
  usage_date?: string;
  amount?: number;
  merchant?: string;
  category?: string | null;
  scope?: 'shared' | 'personal';
}

export interface ManualTransactionItem {
  transaction_id: string;
  card_id?: string | null;
  payment_id?: string | null;
  usage_date: string;
  amount: number;
  merchant: string;
  category?: string | null;
  scope: 'shared' | 'personal';
  source: string;
  is_manual: true;
  manual_revision: number;
  manual_fields: string[];
  last_changed_fields: string[];
  created_at?: string | null;
  updated_at?: string | null;
  deleted: boolean;
  deleted_at?: string | null;
  advance_group_id?: string | null;
  advance_payer_user_id?: string | null;
}

export interface AdvanceGroupItem {
  advance_group_id: string;
  group_id: string;
  payer_user_id: string;
  total_amount: number;
  member_count: number;
  row_count: number;
  source_transaction_id?: string | null;
  registered_by: string;
  registered_at?: string | null;
}

export interface TransactionSummary {
  items: TransactionItem[];
  total: number;
  count: number;
  average: number;
}

export interface DashboardSummaryItem {
  scope: 'shared' | 'personal';
  month: string;
  total: number;
  previous_total: number;
  difference: number;
  count: number;
  status: 'confirmed' | 'pending';
}

export interface CategoryMonthlyTotalItem {
  month: string;
  scope: 'shared' | 'personal' | null;
  category: string | null;
  amount: number;
  transaction_count: number;
}

export interface OverrideSaveResponse {
  transaction_id: string;
  saved: boolean;
}

export interface TransactionOverrideBulkItem extends TransactionUpsertPayload {
  transaction_id: string;
}

export interface OverrideBulkSaveResponse {
  items: OverrideSaveResponse[];
}

export interface CategoryCatalogItem {
  key: string;
  label: string;
  emoji: string;
  cashflow_group: string;
  active: boolean;
}

export interface CreateCategoryPayload {
  key: string;
  label?: string | null;
  emoji?: string | null;
  cashflow_group?: string | null;
  active?: boolean | null;
}

export interface UpdateCategoryPayload {
  label?: string | null;
  emoji?: string | null;
  cashflow_group?: string | null;
  active?: boolean | null;
}

export interface DeleteCategoryResponse {
  key: string;
  deleted: boolean;
}

export interface ReclassifyResponse {
  rebuilt_count: number;
  skipped_count: number;
  synced_count: number;
  duration_seconds: number;
}

export interface CategoryFeedbackPayload {
  status: 'success' | 'failure';
}

export interface MerchantCategoryFeedbackPayload {
  items: Array<{
    merchant_name: string;
    merchant_normalized: string;
    category: string;
    status: 'success' | 'failure';
  }>;
}

export interface MerchantCategoryFeedbackResponse {
  items: TransactionItem[];
}

export interface ChatPayload {
  provider: 'codex' | 'gemini';
  message: string;
}

export interface ChatResponse {
  provider: 'codex' | 'gemini';
  model: string;
  response: string;
}

export interface UserProfileItem {
  display_name: string;
  group_name: string;
  user_name: string;
  icon_image_base64?: string | null;
  user_icon_image_base64?: string | null;
  updated_at?: string | null;
}

export interface UserProfileUpsertPayload {
  display_name?: string;
  group_name?: string;
  icon_image_base64?: string | null;
}

export interface AuthenticatedUserItem {
  user_id: string;
  email: string;
  google_sub?: string | null;
  group_id?: string | null;
  display_name: string;
  avatar_image_base64?: string | null;
}

export type GroupPartnerPersonalStatus = 'disabled' | 'pending' | 'enabled';
export type GroupPartnerPersonalAction = 'request' | 'approve' | 'reject' | 'cancel' | 'disable';

export interface GroupMemberDisplayItem {
  user_id: string;
  display_name: string;
  outgoing_status: GroupPartnerPersonalStatus;
  incoming_status: GroupPartnerPersonalStatus;
  requested_by?: string | null;
  approver_user_id?: string | null;
  requested_at?: string | null;
  decided_at?: string | null;
  available_actions: GroupPartnerPersonalAction[];
}

export interface GroupDisplaySettingsItem {
  show_shared: boolean;
  self_user_id: string;
  members: GroupMemberDisplayItem[];
}

export interface DevAuthUserItem {
  user_id: string;
  email: string;
  group_id?: string | null;
  display_name: string;
}

export type LedgerOwner = 'me' | (string & {});

export const OWN_LEDGER: LedgerOwner = 'me';

function ownerParam(owner: LedgerOwner): { owner?: string } {
  return owner === 'me' ? {} : { owner };
}

@Injectable({
  providedIn: 'root',
})
export class ApiService {
  constructor(private http: HttpClient) {}

  getCurrentUser(): Observable<AuthenticatedUserItem> {
    return this.http.get<AuthenticatedUserItem>(apiUrl('/auth/me'));
  }

  getDevAuthUsers(): Observable<DevAuthUserItem[]> {
    return this.http.get<DevAuthUserItem[]>(apiUrl('/auth/dev-users'));
  }

  getTransactions(): Observable<TransactionSummary> {
    return this.http.get<TransactionSummary>(apiUrl('/transactions'));
  }

  getScopedTransactions(
    scope: 'shared' | 'personal',
    month: string,
    owner: LedgerOwner = 'me',
  ): Observable<TransactionSummary> {
    return this.http.get<TransactionSummary>(apiUrl('/dashboard/transactions'), {
      params: { scope, month, ...ownerParam(owner) },
    });
  }

  getDashboardSummary(
    scope: 'shared' | 'personal',
    month: string,
    owner: LedgerOwner = 'me',
  ): Observable<DashboardSummaryItem> {
    return this.http.get<DashboardSummaryItem>(apiUrl('/dashboard/summary'), {
      params: { scope, month, ...ownerParam(owner) },
    });
  }

  getAllScopeTransactions(month: string, owner: LedgerOwner = 'me'): Observable<TransactionSummary> {
    return this.http.get<TransactionSummary>(apiUrl('/dashboard/transactions'), {
      params: { month, ...ownerParam(owner) },
    });
  }

  getCategoryMonthlySummaries(
    months: string[],
    owner: LedgerOwner = 'me',
  ): Observable<CategoryMonthlyTotalItem[]> {
    return this.http.get<CategoryMonthlyTotalItem[]>(apiUrl('/dashboard/category-monthly-summaries'), {
      params: { months: months.join(','), ...ownerParam(owner) },
    });
  }


  getCategories(): Observable<CategoryCatalogItem[]> {
    return this.http.get<CategoryCatalogItem[]>(apiUrl('/categories'));
  }

  createCategory(payload: CreateCategoryPayload): Observable<CategoryCatalogItem> {
    return this.http.post<CategoryCatalogItem>(apiUrl('/categories'), payload);
  }

  updateCategory(key: string, payload: UpdateCategoryPayload): Observable<CategoryCatalogItem> {
    return this.http.patch<CategoryCatalogItem>(apiUrl(`/categories/${key}`), payload);
  }

  deleteCategory(key: string): Observable<DeleteCategoryResponse> {
    return this.http.delete<DeleteCategoryResponse>(apiUrl(`/categories/${key}`));
  }

  reclassifyCategorization(): Observable<ReclassifyResponse> {
    return this.http.post<ReclassifyResponse>(apiUrl('/categorization/reclassify'), {});
  }


  checkNlStatementFormat(bytes: ArrayBuffer): Observable<NlFormatCheckResult> {
    return this.http.post<NlFormatCheckResult>(
      apiUrl('/nl-statements/format'),
      bytes,
      { headers: { 'Content-Type': 'application/octet-stream' } },
    );
  }

  compareNlStatement(bytes: ArrayBuffer): Observable<PlanView> {
    return this.http.post<PlanView>(
      apiUrl('/nl-statements/reconciliations'),
      bytes,
      { headers: { 'Content-Type': 'application/octet-stream' } },
    );
  }

  addNlStatementRows(bytes: ArrayBuffer, idempotencyKey: string): Observable<NlStatementRowsAdded> {
    return this.http.post<NlStatementRowsAdded>(
      apiUrl('/nl-statements/reconciliations/additions'),
      bytes,
      { headers: { 'Content-Type': 'application/octet-stream', 'Idempotency-Key': idempotencyKey } },
    );
  }

  changeNlReconciliation(planId: string, change: PlanChange): Observable<PlanView> {
    return this.http.patch<PlanView>(apiUrl(`/nl-statements/reconciliations/${encodeURIComponent(planId)}`), change);
  }

  readNlReconciliation(planId: string): Observable<PlanView> {
    return this.http.get<PlanView>(apiUrl(`/nl-statements/reconciliations/${encodeURIComponent(planId)}`));
  }

  applyNlReconciliation(planId: string, application: PlanApplication): Observable<NlReconciliationResult> {
    return this.http.post<NlReconciliationResult>(
      apiUrl(`/nl-statements/reconciliations/${encodeURIComponent(planId)}/apply`),
      application,
    );
  }

  readNlReconciliationResult(planId: string): Observable<NlReconciliationResult> {
    return this.http.get<NlReconciliationResult>(
      apiUrl(`/nl-statements/reconciliations/${encodeURIComponent(planId)}/result`),
    );
  }

  createTransaction(payload: TransactionUpsertPayload): Observable<TransactionItem> {
    return this.http.post<TransactionItem>(apiUrl('/transactions'), payload);
  }

  updateTransaction(id: number, payload: TransactionUpsertPayload): Observable<TransactionItem> {
    return this.http.put<TransactionItem>(apiUrl(`/transactions/${id}`), payload);
  }

  updateTransactionOverride(transactionId: string, payload: TransactionOverridePayload): Observable<OverrideSaveResponse> {
    return this.http.put<OverrideSaveResponse>(
      apiUrl(`/transactions/by-transaction-id/${encodeURIComponent(transactionId)}/override`),
      payload,
    );
  }

  refileTransactions(items: RefileItem[]): Observable<RefileResponse> {
    return this.http.post<RefileResponse>(apiUrl('/transactions/refile'), { items });
  }

  updateTransactionOverridesBulk(items: TransactionOverrideBulkItem[]): Observable<OverrideBulkSaveResponse> {
    return this.http.post<OverrideBulkSaveResponse>(apiUrl('/transactions/overrides/bulk'), { items });
  }

  convertToAdvance(transactionId: string, payerUserId: string): Observable<AdvanceGroupItem> {
    return this.http.post<AdvanceGroupItem>(
      apiUrl(`/advance-transactions/from/${encodeURIComponent(transactionId)}`),
      { payer_user_id: payerUserId },
    );
  }

  revertAdvance(advanceGroupId: string): Observable<AdvanceGroupItem> {
    return this.http.post<AdvanceGroupItem>(
      apiUrl(`/advance-transactions/${encodeURIComponent(advanceGroupId)}/revert`),
      {},
    );
  }

  cancelAdvance(advanceGroupId: string): Observable<AdvanceGroupItem> {
    return this.http.delete<AdvanceGroupItem>(
      apiUrl(`/advance-transactions/${encodeURIComponent(advanceGroupId)}`),
    );
  }

  createManualTransaction(payload: ManualTransactionCreatePayload, idempotencyKey: string): Observable<ManualTransactionItem> {
    return this.http.post<ManualTransactionItem>(apiUrl('/manual-transactions'), payload, {
      headers: { 'Idempotency-Key': idempotencyKey },
    });
  }

  uploadReceipt(file: File): Observable<ReceiptReading> {
    const body = new FormData();
    body.append('file', file, file.name);
    return this.http.post<ReceiptReading>(apiUrl('/receipts'), body);
  }

  rereadReceipt(receiptId: string): Observable<ReceiptReading> {
    return this.http.post<ReceiptReading>(
      apiUrl(`/receipts/${encodeURIComponent(receiptId)}/reread`),
      {},
    );
  }

  correctReceiptLineItems(
    receiptId: string,
    corrections: ReceiptLineItemCorrection[],
  ): Observable<{ receipt_id: string; changed: number }> {
    return this.http.patch<{ receipt_id: string; changed: number }>(
      apiUrl(`/receipts/${encodeURIComponent(receiptId)}/line-items`),
      { corrections },
    );
  }

  registerReceipt(receiptId: string): Observable<{ receipt_id: string; confirmed: number }> {
    return this.http.post<{ receipt_id: string; confirmed: number }>(
      apiUrl(`/receipts/${encodeURIComponent(receiptId)}/register`),
      {},
    );
  }

  updateManualTransaction(transactionId: string, payload: ManualTransactionUpdatePayload): Observable<ManualTransactionItem> {
    return this.http.patch<ManualTransactionItem>(
      apiUrl(`/manual-transactions/${encodeURIComponent(transactionId)}`),
      payload,
    );
  }

  deleteManualTransaction(transactionId: string): Observable<ManualTransactionItem> {
    return this.http.delete<ManualTransactionItem>(
      apiUrl(`/manual-transactions/${encodeURIComponent(transactionId)}`),
    );
  }

  deleteTransaction(id: number): Observable<void> {
    return this.http.delete<void>(apiUrl(`/transactions/${id}`));
  }

  submitCategoryFeedback(id: number, payload: CategoryFeedbackPayload): Observable<TransactionItem> {
    return this.http.post<TransactionItem>(apiUrl(`/transactions/${id}/category-feedback`), payload);
  }

  submitMerchantCategoryFeedback(payload: MerchantCategoryFeedbackPayload): Observable<MerchantCategoryFeedbackResponse> {
    return this.http.post<MerchantCategoryFeedbackResponse>(apiUrl('/categorization-feedback/bulk'), payload);
  }

  sendChatMessage(payload: ChatPayload): Observable<ChatResponse> {
    return this.http.post<ChatResponse>(apiUrl('/ai/chat'), payload);
  }

  getUserProfile(): Observable<UserProfileItem> {
    return this.http.get<UserProfileItem>(apiUrl('/users/me/profile'));
  }

  saveUserProfile(payload: UserProfileUpsertPayload): Observable<UserProfileItem> {
    return this.http.patch<UserProfileItem>(apiUrl('/users/me/profile'), payload);
  }

  getGroupDisplaySettings(): Observable<GroupDisplaySettingsItem> {
    return this.http.get<GroupDisplaySettingsItem>(apiUrl('/groups/me/display-settings'));
  }

  saveGroupShowShared(showShared: boolean): Observable<GroupDisplaySettingsItem> {
    return this.http.patch<GroupDisplaySettingsItem>(apiUrl('/groups/me/display-settings'), {
      show_shared: showShared,
    });
  }

  actOnPersonalLedgerGrant(
    targetUserId: string,
    action: GroupPartnerPersonalAction,
  ): Observable<GroupDisplaySettingsItem> {
    return this.http.post<GroupDisplaySettingsItem>(
      apiUrl(`/groups/me/display-settings/personal-ledger/${encodeURIComponent(targetUserId)}/${action}`),
      {},
    );
  }
}
