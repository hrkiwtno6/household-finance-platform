import type { NlReconciliationGroup, NlReconciliationOperation, PlanView } from '../core/api';

export type ScopeChoice = 'shared' | 'personal';

export interface ScopeDraft {
  readonly planId: string;
  readonly scopes: Readonly<Record<string, ScopeChoice>>;
}

interface ScopedOperation {
  kind: string;
  editable: string[];
  after: { scope: string | null } | null;
}

function isChoice(value: unknown): value is ScopeChoice {
  return value === 'shared' || value === 'personal';
}

export function scopeEditable(operation: ScopedOperation): boolean {
  if (operation.kind === 'delete' || !operation.after || !Array.isArray(operation.editable)) {
    return false;
  }
  const scope = operation.after.scope;
  return operation.editable.includes('scope') && (scope === null || isChoice(scope));
}

function operationsOf(plan: PlanView): { group: NlReconciliationGroup; operation: NlReconciliationOperation }[] {
  const found: { group: NlReconciliationGroup; operation: NlReconciliationOperation }[] = [];
  for (const group of plan.groups) {
    for (const operation of group.operations) {
      found.push({ group, operation });
    }
  }
  return found;
}

export function scopeEditableCount(plan: PlanView, kind?: string): number {
  return operationsOf(plan).filter(
    ({ operation }) => scopeEditable(operation) && (kind === undefined || operation.kind === kind),
  ).length;
}

function startFor(plan: PlanView, draft: ScopeDraft | null): ScopeDraft {
  return draft && draft.planId === plan.plan_id ? draft : { planId: plan.plan_id, scopes: {} };
}

function staged(draft: ScopeDraft, operation: NlReconciliationOperation, scope: ScopeChoice): ScopeDraft {
  const { [operation.operation_id]: _dropped, ...rest } = draft.scopes;
  return operation.after?.scope === scope
    ? { planId: draft.planId, scopes: rest }
    : { planId: draft.planId, scopes: { ...rest, [operation.operation_id]: scope } };
}

export function stageScope(
  plan: PlanView,
  draft: ScopeDraft | null,
  operationId: string,
  scope: ScopeChoice,
): ScopeDraft {
  const current = startFor(plan, draft);
  if (!isChoice(scope)) {
    return current;
  }
  const found = operationsOf(plan).find(({ operation }) => operation.operation_id === operationId);
  return found && scopeEditable(found.operation) ? staged(current, found.operation, scope) : current;
}

export function stageNewRows(plan: PlanView, draft: ScopeDraft | null, scope: ScopeChoice): ScopeDraft {
  let current = startFor(plan, draft);
  if (!isChoice(scope)) {
    return current;
  }
  for (const { operation } of operationsOf(plan)) {
    if (operation.kind === 'create' && scopeEditable(operation)) {
      current = staged(current, operation, scope);
    }
  }
  return current;
}

export function scopeShown(
  operationId: string,
  planScope: string | null,
  draft: ScopeDraft | null,
): { scope: string | null; pending: boolean } {
  const chosen = draft?.scopes[operationId];
  return chosen === undefined ? { scope: planScope, pending: false } : { scope: chosen, pending: true };
}

export function undecidedScope(group: NlReconciliationGroup, operation: NlReconciliationOperation): string | null {
  if (operation.kind === 'create') {
    return 'personal';
  }
  const existing = group.existing.find((item) => item.detail_id === operation.detail_id);
  return existing ? existing.scope : null;
}

export interface ScopeMove {
  from: string | null;
  to: string;
  count: number;
}

export interface ScopeBreakdown {
  create: { shared: number; personal: number };
  moved: ScopeMove[];
  complete: boolean;
}

export function scopeBreakdown(plan: PlanView): ScopeBreakdown {
  const create = { shared: 0, personal: 0 };
  const moved: ScopeMove[] = [];
  for (const { group, operation } of operationsOf(plan)) {
    if (operation.included === false || !operation.after) {
      continue;
    }
    const to = operation.after.scope;
    if (operation.kind === 'create') {
      if (isChoice(to)) {
        create[to] += 1;
      }
      continue;
    }
    if (operation.kind !== 'update' || !operation.changes.includes('scope') || to === null) {
      continue;
    }
    const from = undecidedScope(group, operation);
    const known = moved.find((move) => move.from === from && move.to === to);
    if (known) {
      known.count += 1;
    } else {
      moved.push({ from, to, count: 1 });
    }
  }
  return { create, moved, complete: create.shared + create.personal === plan.summary.create };
}
