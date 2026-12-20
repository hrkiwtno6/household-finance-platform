export interface LedgerUnsaved {
  changes: number;
  typedEntry: boolean;
  receipt: boolean;
  writing: boolean;
}

export const NOTHING_UNSAVED: LedgerUnsaved = { changes: 0, typedEntry: false, receipt: false, writing: false };

export function ledgerUnsaved(
  stagedRowIds: readonly unknown[] | null | undefined,
  editedRowIds: readonly unknown[] | null | undefined,
  typedEntry: unknown,
  receipt?: unknown,
  writing?: unknown,
): LedgerUnsaved {
  const rows = new Set<string>();
  for (const ids of [stagedRowIds, editedRowIds]) {
    if (!Array.isArray(ids)) {
      continue;
    }
    for (const id of ids) {
      if (typeof id === 'string' && id !== '') {
        rows.add(id);
      }
    }
  }
  return { changes: rows.size, typedEntry: typedEntry === true, receipt: receipt === true, writing: writing === true };
}

export function hasLedgerUnsaved(unsaved: LedgerUnsaved | null | undefined): boolean {
  return ledgerChanges(unsaved) > 0 || unsaved?.typedEntry === true || unsaved?.receipt === true || unsaved?.writing === true;
}

export function sameLedgerUnsaved(a: LedgerUnsaved | null | undefined, b: LedgerUnsaved | null | undefined): boolean {
  return ledgerChanges(a) === ledgerChanges(b)
    && (a?.typedEntry === true) === (b?.typedEntry === true)
    && (a?.receipt === true) === (b?.receipt === true)
    && (a?.writing === true) === (b?.writing === true);
}

export function ledgerLeaveNotice(unsaved: LedgerUnsaved | null | undefined): string {
  const changes = ledgerChanges(unsaved);
  const kinds: string[] = [];
  if (changes > 0) {
    kinds.push(`明細の変更 ${changes} 件`);
  }
  if (unsaved?.typedEntry === true) {
    kinds.push('入力中の手入力');
  }
  if (unsaved?.receipt === true) {
    kinds.push('レシート');
  }
  const writing = unsaved?.writing === true;
  if (kinds.length === 0) {
    return writing ? '直前の操作の結果を待っています。もう一度操作すると、結果を確かめずに離れます。' : '';
  }
  const verb = changes > 0 ? '保存' : '登録';
  const notDone = `${kinds.join('と、')}が${verb}されていません。`;
  return writing
    ? `${notDone}直前の操作の結果も待っています。もう一度操作すると、${verb}せず、結果も確かめずに離れます。`
    : `${notDone}もう一度操作すると、${verb}せずに離れます。`;
}

function ledgerChanges(unsaved: LedgerUnsaved | null | undefined): number {
  const changes = unsaved?.changes;
  return typeof changes === 'number' && Number.isFinite(changes) && changes > 0 ? Math.floor(changes) : 0;
}
