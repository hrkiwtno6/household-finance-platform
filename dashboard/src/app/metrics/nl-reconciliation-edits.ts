import type { NlReconciliationGroup, NlReconciliationOperation, PlanChange, PlanView } from '../core/api';
import { merchantProblem, normalizedMerchant } from '../shared/merchant-name';
import { scopeEditable, stageNewRows, stageScope, undecidedScope } from './nl-reconciliation-draft';
import type { ScopeChoice, ScopeDraft } from './nl-reconciliation-draft';

export interface PlanEdits extends ScopeDraft {
  readonly merchants: Readonly<Record<string, string>>;
  readonly included: Readonly<Record<string, boolean>>;
}

export const EDITS_PER_REQUEST = 500;

type Operation = NlReconciliationOperation;

interface Placed {
  group: NlReconciliationGroup;
  operation: Operation;
}

function placed(plan: PlanView): Placed[] {
  const found: Placed[] = [];
  for (const group of plan.groups) {
    for (const operation of group.operations) {
      found.push({ group, operation });
    }
  }
  return found;
}

function byId(plan: PlanView): Map<string, Placed> {
  return new Map(placed(plan).map((item) => [item.operation.operation_id, item]));
}

export function emptyEdits(planId: string): PlanEdits {
  return { planId, scopes: {}, merchants: {}, included: {} };
}

function startFor(plan: PlanView, edits: PlanEdits | null): PlanEdits {
  return edits && edits.planId === plan.plan_id ? edits : emptyEdits(plan.plan_id);
}

function without<T>(record: Readonly<Record<string, T>>, key: string): Record<string, T> {
  const { [key]: _dropped, ...rest } = record;
  return rest;
}

export function merchantEditable(operation: Pick<Operation, 'kind' | 'editable' | 'after'>): boolean {
  return (
    operation.kind !== 'delete' &&
    operation.after !== null &&
    Array.isArray(operation.editable) &&
    operation.editable.includes('merchant')
  );
}

export function toggleOffered(operation: Pick<Operation, 'kind' | 'cancellable' | 'included'>): boolean {
  return (
    operation.cancellable === true &&
    (operation.kind === 'update' || operation.kind === 'delete' || operation.included === false)
  );
}

function cancelStaged(edits: PlanEdits, operation: Operation): boolean {
  return edits.included[operation.operation_id] === false && operation.included !== false;
}

export function stageMerchant(plan: PlanView, edits: PlanEdits | null, operationId: string, text: string): PlanEdits {
  const current = startFor(plan, edits);
  if (typeof text !== 'string' || merchantProblem(text) !== null) {
    return current;
  }
  const found = byId(plan).get(operationId);
  if (!found || !merchantEditable(found.operation) || cancelStaged(current, found.operation)) {
    return current;
  }
  const name = normalizedMerchant(text);
  const rest = without(current.merchants, operationId);
  return {
    ...current,
    merchants: name === normalizedMerchant(found.operation.after?.merchant ?? '') ? rest : { ...rest, [operationId]: name },
  };
}

export function stageIncluded(plan: PlanView, edits: PlanEdits | null, operationId: string, wanted: boolean): PlanEdits {
  const current = startFor(plan, edits);
  const found = byId(plan).get(operationId);
  if (!found || typeof wanted !== 'boolean' || !toggleOffered(found.operation)) {
    return current;
  }
  const rest = without(current.included, operationId);
  return {
    ...current,
    included: wanted === (found.operation.included !== false) ? rest : { ...rest, [operationId]: wanted },
  };
}

export function stageEditScope(plan: PlanView, edits: PlanEdits | null, operationId: string, scope: ScopeChoice): PlanEdits {
  const current = startFor(plan, edits);
  const found = byId(plan).get(operationId);
  if (found && cancelStaged(current, found.operation)) {
    return current;
  }
  return { ...current, scopes: stageScope(plan, current, operationId, scope).scopes };
}

export function stageNewEditScopes(plan: PlanView, edits: PlanEdits | null, scope: ScopeChoice): PlanEdits {
  const current = startFor(plan, edits);
  return { ...current, scopes: stageNewRows(plan, current, scope).scopes };
}

function rowsOf(edits: PlanEdits): string[] {
  return [...new Set([...Object.keys(edits.scopes), ...Object.keys(edits.merchants), ...Object.keys(edits.included)])];
}

export function editCount(edits: PlanEdits | null): number {
  return edits ? rowsOf(edits).length : 0;
}

export function rebaseEdits(
  plan: PlanView | null,
  edits: PlanEdits | null,
  selectable = true,
): { edits: PlanEdits | null; lost: number } {
  if (!plan || !edits || edits.planId !== plan.plan_id) {
    return { edits: null, lost: 0 };
  }
  if (!selectable) {
    return { edits: emptyEdits(edits.planId), lost: editCount(edits) };
  }
  const operations = byId(plan);
  const scopes: Record<string, ScopeChoice> = {};
  const merchants: Record<string, string> = {};
  const included: Record<string, boolean> = {};
  let lost = 0;
  for (const operationId of rowsOf(edits)) {
    const operation = operations.get(operationId)?.operation;
    if (!operation) {
      lost += 1;
      continue;
    }
    let dropped = false;
    const wanted = edits.included[operationId];
    const sentWithCancel = wanted === false && operation.included === false;
    if (wanted !== undefined) {
      if (!operation.cancellable) {
        dropped = true;
      } else if (wanted !== (operation.included !== false)) {
        included[operationId] = wanted;
      }
    }
    const scope = edits.scopes[operationId];
    const merchant = edits.merchants[operationId];
    if (operation.included === false) {
      dropped ||= !sentWithCancel && (scope !== undefined || merchant !== undefined);
    } else {
      if (scope !== undefined) {
        if (!scopeEditable(operation)) {
          dropped = true;
        } else if (operation.after?.scope !== scope) {
          scopes[operationId] = scope;
        }
      }
      if (merchant !== undefined) {
        if (!merchantEditable(operation)) {
          dropped = true;
        } else if (normalizedMerchant(operation.after?.merchant ?? '') !== merchant) {
          merchants[operationId] = merchant;
        }
      }
    }
    if (dropped) {
      lost += 1;
    }
  }
  return { edits: { planId: edits.planId, scopes, merchants, included }, lost };
}

export function editsChange(plan: PlanView, edits: PlanEdits | null): PlanChange | null {
  if (!edits || edits.planId !== plan.plan_id) {
    return null;
  }
  const operations: NonNullable<PlanChange['operations']> = [];
  for (const { group, operation } of placed(plan)) {
    if (operations.length >= EDITS_PER_REQUEST) {
      break;
    }
    const operationId = operation.operation_id;
    const wanted = edits.included[operationId];
    const toggles = wanted !== undefined && operation.cancellable === true && wanted !== (operation.included !== false);
    const after: { merchant?: string; scope?: ScopeChoice | null } = {};
    if (!(toggles && wanted === true)) {
      const merchant = edits.merchants[operationId];
      if (
        merchant !== undefined &&
        merchantEditable(operation) &&
        normalizedMerchant(operation.after?.merchant ?? '') !== merchant
      ) {
        after.merchant = merchant;
      }
      const scope = edits.scopes[operationId];
      if (scope !== undefined && scopeEditable(operation) && operation.after?.scope !== scope) {
        after.scope = scope === undecidedScope(group, operation) ? null : scope;
      }
    }
    const edited = Object.keys(after).length > 0;
    if (!toggles && !edited) {
      continue;
    }
    operations.push({
      operation_id: operationId,
      ...(toggles ? { included: wanted } : {}),
      ...(edited ? { after } : {}),
    });
  }
  return operations.length > 0 ? { expected_preview_version: plan.preview_version, operations } : null;
}

export function deleteToggleStaged(plan: PlanView, edits: PlanEdits | null): boolean {
  if (!edits || edits.planId !== plan.plan_id) {
    return false;
  }
  const operations = byId(plan);
  return Object.keys(edits.included).some((operationId) => operations.get(operationId)?.operation.kind === 'delete');
}

export interface MerchantRewrite {
  key: string;
  usageDate: string;
  amount: number;
  from: string;
  to: string;
}

export function merchantRewrites(plan: PlanView): MerchantRewrite[] {
  const rewrites: MerchantRewrite[] = [];
  for (const { group, operation } of placed(plan)) {
    if (operation.included === false || operation.kind !== 'update' || !operation.after) {
      continue;
    }
    const existing = group.existing.find((item) => item.detail_id === operation.detail_id);
    const line = group.lines.find((item) => item.line === operation.line);
    const to = operation.after.merchant;
    if (!existing || !line || to === existing.merchant || to === line.merchant) {
      continue;
    }
    rewrites.push({
      key: operation.operation_id,
      usageDate: existing.usage_date,
      amount: existing.amount,
      from: existing.merchant,
      to,
    });
  }
  return rewrites;
}

export interface RowEditState {
  masked: boolean;
  merchantEditable: boolean;
  merchantStaged: string | null;
  merchantReplaces: boolean;
  toggle: { wanted: boolean; pending: boolean } | null;
}

export function rowEditState(
  operation: Pick<Operation, 'operation_id' | 'kind' | 'cancellable' | 'included' | 'editable' | 'after' | 'protected'>,
  edits: PlanEdits | null,
): RowEditState {
  const operationId = operation.operation_id;
  const wanted = edits?.included[operationId];
  const includedNow = operation.included !== false;
  const masked = wanted === false && includedNow;
  const staged = edits?.merchants[operationId];
  return {
    masked,
    merchantEditable: merchantEditable(operation) && !masked,
    merchantStaged: staged !== undefined && !masked ? staged : null,
    merchantReplaces: staged !== undefined && !masked && (operation.protected ?? []).includes('merchant'),
    toggle: toggleOffered(operation)
      ? { wanted: wanted ?? includedNow, pending: wanted !== undefined && wanted !== includedNow }
      : null,
  };
}
