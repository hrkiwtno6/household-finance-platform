import type {
  NlFormatCheckResult,
  NlReconciliationAfter,
  NlReconciliationExisting,
  NlReconciliationGroup,
  NlReconciliationHeldLine,
  NlReconciliationSkippedLine,
  PlanView,
} from '../core/api';


export const RECONCILIATION_PAGE_SIZE = 50;
export const MAX_STATEMENT_BYTES = 4 * 1024 * 1024;
export const NEAR_CANDIDATES_SHOWN = 5;
export const MIXED_MONTHS_SHOWN = 12;

export type ReconciliationKind = 'create' | 'update' | 'delete' | 'unchanged';

export const RECONCILIATION_KINDS: readonly ReconciliationKind[] = ['create', 'update', 'delete', 'unchanged'];

export interface ReconciliationCsvValue {
  line: number;
  usageDay: string;
  merchant: string;
  note: string;
  signedAmount: number;
}

export interface ReconciliationRow {
  key: string;
  kind: ReconciliationKind;
  before: NlReconciliationExisting | null;
  csv: ReconciliationCsvValue | null;
  after: NlReconciliationAfter | null;
  changes: string[];
  included: boolean;
  cancellable: boolean;
  editable: string[];
  withheld: string[];
  protected: string[];
}

export interface ReconciliationAfterShown {
  date: string;
  merchant: string;
  amount: number;
  scope: string | null;
  csvMerchant: string | null;
  note: string;
}

export interface ReconciliationNear {
  line: number;
  dayDiff: number;
  existing: NlReconciliationExisting;
  decision: string | null;
}

export interface ReconciliationGroupView {
  group: NlReconciliationGroup;
  reasons: string[];
  near: ReconciliationNear[];
}

export interface ReconciliationView {
  sections: Record<ReconciliationKind, ReconciliationRow[]>;
  needsChoice: ReconciliationGroupView[];
  held: ReconciliationGroupView[];
  heldLines: NlReconciliationHeldLine[];
  skippedLines: NlReconciliationSkippedLine[];
  hiddenRows: number;
  sharedNotShownRows: number;
  undecided: boolean;
}

const SUMMARY_NUMBERS = [
  'csv_count',
  'csv_signed_total',
  'existing_count',
  'existing_display_total',
  'create',
  'update',
  'unchanged',
  'delete',
  'cancelled',
  'withheld',
  'skipped',
  'needs_choice_groups',
  'held_groups',
  'planned_count',
  'planned_display_total',
] as const;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isNumber(value: unknown): value is number {
  return typeof value === 'number' && !Number.isNaN(value);
}

export function isRenderablePlan(value: unknown): value is PlanView {
  if (!isRecord(value)) {
    return false;
  }
  const { statement, target, summary, hidden } = value;
  const sharedNotShown = value['shared_not_shown'];
  if (!isRecord(statement) || !isRecord(target) || !isRecord(summary) || !isRecord(hidden) || !isRecord(sharedNotShown)) {
    return false;
  }
  const excluded = target['excluded'];
  return (
    typeof value['applicable'] === 'boolean' &&
    ['blocked_reasons', 'groups', 'near_candidates', 'held_lines', 'skipped_lines'].every((key) =>
      Array.isArray(value[key]),
    ) &&
    typeof statement['card_label'] === 'string' &&
    typeof statement['payment_month'] === 'string' &&
    typeof target['window_from'] === 'string' &&
    typeof target['window_to'] === 'string' &&
    isRecord(excluded) &&
    isNumber(excluded['other_statement']) &&
    isNumber(hidden['rows']) &&
    isNumber(sharedNotShown['rows']) &&
    SUMMARY_NUMBERS.every((key) => isNumber(summary[key]))
  );
}

function isKind(kind: string): kind is ReconciliationKind {
  return (RECONCILIATION_KINDS as readonly string[]).includes(kind);
}

export const MARK_NOT_INCLUDED = '反映しない';
export const MARK_MERCHANT_PROTECTED = '店名は、いまの値を残します';

export function nearDecisionLabel(decision: unknown): string {
  if (decision === 'same') {
    return '同じ買い物と判断済み';
  }
  if (decision === 'different') {
    return '別の買い物と判断済み';
  }
  return '';
}

export function afterShown(row: ReconciliationRow): ReconciliationAfterShown | null {
  if (row.kind === 'delete' || !row.after) {
    return null;
  }
  const csvMerchant = row.csv && row.csv.merchant !== row.after.merchant ? row.csv.merchant : null;
  const shared = { merchant: row.after.merchant, scope: row.after.scope, csvMerchant, note: row.csv?.note ?? '' };
  if (row.kind === 'create') {
    return row.csv ? { ...shared, date: row.csv.usageDay, amount: row.csv.signedAmount } : null;
  }
  return row.before
    ? { ...shared, date: existingDateTime(row.before.usage_date), amount: row.before.amount }
    : null;
}

export function rowMarks(row: ReconciliationRow): string[] {
  const marks: string[] = [];
  if (row.withheld.length > 0) {
    marks.push(...row.withheld.map((code) => reasonLabel(code)));
  } else if (!row.included) {
    marks.push(MARK_NOT_INCLUDED);
  }
  if (row.protected.includes('merchant')) {
    marks.push(MARK_MERCHANT_PROTECTED);
  }
  return marks;
}

export function toReconciliationView(plan: PlanView): ReconciliationView {
  const sections: Record<ReconciliationKind, ReconciliationRow[]> = {
    create: [],
    update: [],
    delete: [],
    unchanged: [],
  };
  const needsChoice: ReconciliationGroupView[] = [];
  const held: ReconciliationGroupView[] = [];

  const existingById = new Map<number, NlReconciliationExisting>();
  for (const group of plan.groups) {
    for (const existing of group.existing) {
      existingById.set(existing.detail_id, existing);
    }
  }

  for (const group of plan.groups) {
    if (group.status !== 'resolved') {
      const lines = new Set(group.lines.map((line) => line.line));
      const near: ReconciliationNear[] = [];
      for (const candidate of plan.near_candidates) {
        const existing = existingById.get(candidate.detail_id);
        if (lines.has(candidate.line) && existing) {
          near.push({
            line: candidate.line,
            dayDiff: candidate.day_diff,
            existing,
            decision: candidate.decision ?? null,
          });
        }
      }
      const shown = { group, reasons: [...group.hold_reasons], near };
      (group.status === 'needs_choice' ? needsChoice : held).push(shown);
      continue;
    }
    for (const operation of group.operations) {
      if (!isKind(operation.kind)) {
        continue;
      }
      const line = operation.line === null ? undefined : group.lines.find((item) => item.line === operation.line);
      const before =
        operation.detail_id === null
          ? undefined
          : group.existing.find((item) => item.detail_id === operation.detail_id);
      sections[operation.kind].push({
        key: operation.operation_id,
        kind: operation.kind,
        before: before ?? null,
        csv: line
          ? {
              line: line.line,
              usageDay: group.usage_day,
              merchant: line.merchant,
              note: line.note,
              signedAmount: group.signed_amount,
            }
          : null,
        after: operation.after ? { merchant: operation.after.merchant, scope: operation.after.scope } : null,
        changes: [...operation.changes],
        included: operation.included !== false,
        cancellable: operation.cancellable === true,
        editable: Array.isArray(operation.editable) ? [...operation.editable] : [],
        withheld: [...(operation.withheld ?? [])],
        protected: [...(operation.protected ?? [])],
      });
    }
  }

  return {
    sections,
    needsChoice,
    held,
    heldLines: [...plan.held_lines],
    skippedLines: [...(plan.skipped_lines ?? [])],
    hiddenRows: plan.hidden.rows,
    sharedNotShownRows: plan.shared_not_shown.rows,
    undecided: needsChoice.length + held.length + plan.held_lines.length > 0,
  };
}

const REASON_LABELS: Record<string, string> = {
  apply_not_available: '登録の機能は準備中です',
  unresolved_groups: '確認が要る組、または保留の組が残っています',
  other_members_rows: '対象の月に、ほかの方の個人の明細があるため、この請求書は登録できません',
  target_not_confirmed: '削除になる明細があり、削除への同意がまだありません',
  payment_month_paid: '支払済みにした支払月が対象に入っているため、登録できません',
  origin_mismatch: '照合に使う保存済みの情報が、元の通知と食い違っている明細があります。修正が済むまで登録できません',
  statement_matches_nothing: '既存の明細のうち、CSV の行と対応するものが少なすぎるため、この請求書は登録できません。別のカードの明細や、行の足りないファイルでないか確認してください',
  population_truncated: '既存の明細が多すぎて、すべてを読み切れていません',
  card_unresolved: 'カードを特定できない明細があります',
  original_unknown: '元の通知を確認できない明細があります',
  near_candidate: '日付の近い候補があります。同じ買い物かどうかの確認が要ります',
  too_many_near_candidates: '同じ金額で日付の近い明細が多すぎて、候補を出せません。この請求書は、画面からは登録できません',
  decision_conflict: '選んだ対応が、ほかの組で選んだ対応と重なっています',
  owner_confirmation_required: 'ほかの方の確認が必要です',
  shared_ledger_not_shown: '共有の明細を表示していないため確認できません',
  detail_deleted: '対応していた明細が削除されているため、登録しません',
  detail_out_of_scope: '対応していた明細が、いまは突合の対象に無いため、登録しません',
  line_items: '内訳が付いているため、削除しません',
  receipt: 'レシートが付いているため、削除しません',
};

export function reasonLabel(code: string): string {
  return Object.hasOwn(REASON_LABELS, code) ? REASON_LABELS[code] : `確認が必要です（${code}）`;
}

export interface StatementMonth {
  month: string;
  rows: number;
}

export interface StatementFailure {
  message: string;
  fingerprint: string | null;
  months: StatementMonth[];
}

const FINGERPRINT = /^[0-9a-f]{32}$/;

const UNREADABLE = '明細として読めないファイルです。内容を確認してください。';

export const READ_FAILED =
  'ファイルを読み込めませんでした。表計算ソフトで開いているときは閉じてから、もう一度選んでください。';

const STATEMENT_REFUSALS: ReadonlyMap<string, string> = new Map([
  ['statement_unreadable', UNREADABLE],
  ['statement_empty', 'ファイルが空です。保存が終わってから、もう一度選んでください。'],
  ['statement_undecodable', '文字コードを読み取れません。カード会社のサイトから取得した CSV を選んでください。'],
  ['statement_unparsable', 'CSV として読み取れません。引用符（"）の閉じ忘れがないか確認してください。'],
  ['statement_card_line', 'カード情報の行（氏名・カード番号・カード名）として読めません。'],
  ['statement_no_rows', '明細の行がありません。'],
  ['statement_column_count', '列の数が明細の形と合いません。'],
  ['statement_too_many_rows', '行の数が上限を超えています。'],
  ['statement_field_too_long', '長すぎる項目があります。'],
  ['statement_too_large', 'ファイルが大きすぎます。'],
  ['statement_payment_month_column', '支払月の列が読み取れないか、行ごとに違います。'],
  ['statement_row_ambiguous', '列を読み分けられません。表計算ソフトで足された空の列を消してから、もう一度選んでください。'],
  ['statement_rows_invalid', '登録できない行が含まれています。ファイルの内容を確認してください。'],
]);

function statementRefusal(detail: unknown): string | null {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    return null;
  }
  const { code, line } = detail as Record<string, unknown>;
  const words = typeof code === 'string' ? STATEMENT_REFUSALS.get(code) : undefined;
  if (words === undefined) {
    return null;
  }
  const where = typeof line === 'number' && Number.isSafeInteger(line) && line > 0 ? `${line} 行目: ` : '';
  return `${where}${words}`;
}

const UNPROCESSABLE: Record<string, string> = {
  'this statement has more rows than a comparison accepts': '明細の行数が多すぎます（1 回に 1,000 行まで）。',
  'the statement month is out of range': 'このファイルの利用月は、比較できる期間の外です。',
  "the statement's payment month does not match its rows":
    'このファイルに書かれた支払月が、明細の利用日から決まる支払月と合いません。ファイルの内容を確認してください。',
  "the statement's period has not closed yet":
    'このファイルの月は、まだ締めが終わっていません。締めが終わってから、もう一度お試しください。',
};

const CONFLICT: Record<string, string> = {
  'another comparison is already in progress': '別の比較が進行中です。少し待ってからもう一度お試しください。',
  'this reconciliation plan can no longer be used': 'この比較結果はもう使えません。もう一度比較してください。',
};

function cardNotRegistered(detail: unknown): boolean {
  return typeof detail === 'object' && detail !== null && (detail as Record<string, unknown>)['code'] === 'card_not_registered';
}

function cardFingerprint(detail: unknown): string | null {
  if (!cardNotRegistered(detail)) {
    return null;
  }
  const fingerprint = (detail as Record<string, unknown>)['section_fingerprint'];
  return typeof fingerprint === 'string' && FINGERPRINT.test(fingerprint) ? fingerprint : null;
}

const MONTH_KEY = /^\d{4}-\d{2}$/;

function mixedMonths(detail: unknown): StatementMonth[] {
  if (typeof detail !== 'object' || detail === null) {
    return [];
  }
  const { code, months } = detail as Record<string, unknown>;
  if (code !== 'statement_months_mixed' || typeof months !== 'object' || months === null || Array.isArray(months)) {
    return [];
  }
  const entries = Object.entries(months as Record<string, unknown>);
  const wellFormed = entries.every(
    ([month, rows]) => MONTH_KEY.test(month) && typeof rows === 'number' && Number.isInteger(rows) && rows >= 0,
  );
  if (!wellFormed) {
    return [];
  }
  return entries
    .map(([month, rows]) => ({ month, rows: rows as number }))
    .sort((left, right) => left.month.localeCompare(right.month));
}

export function describeStatementFailure(
  stage: 'format' | 'compare',
  status: number,
  detail: unknown,
): StatementFailure {
  const plain = (message: string): StatementFailure => ({ message, fingerprint: null, months: [] });
  const known = (table: Record<string, string>): string | null =>
    typeof detail === 'string' && Object.hasOwn(table, detail) ? table[detail] : null;

  switch (status) {
    case 413:
      return plain('ファイルが大きすぎます（4MB まで）。');
    case 415:
      return plain('このファイル形式は受け付けていません。');
    case 422: {
      const months = mixedMonths(detail);
      if (months.length > 0) {
        return {
          message: 'このファイルには複数の月の明細が含まれています。1 つの月だけのファイルにしてください。',
          fingerprint: null,
          months,
        };
      }
      return plain(
        statementRefusal(detail) ??
          known(UNPROCESSABLE) ??
          (stage === 'format' ? UNREADABLE : 'この明細は比較できませんでした。内容を確認してください。'),
      );
    }
    case 409: {
      const fingerprint = cardFingerprint(detail);
      if (fingerprint) {
        return {
          message:
            'このカードは比較の対象として確認できませんでした。管理者にカードの識別子を伝えてください。',
          fingerprint,
          months: [],
        };
      }
      if (cardNotRegistered(detail)) {
        return plain(
          '比較の対象にするカードを 1 枚に決められませんでした。管理者に、カードの登録を確認してもらってください。',
        );
      }
      return plain(known(CONFLICT) ?? '比較できませんでした。もう一度お試しください。');
    }
    case 429:
      return plain('比較の回数が上限に達しました。時間をおいてからお試しください。');
    case 401:
      return plain('ログインの有効期限が切れました。ログインし直してください。');
    case 403:
      return plain('この操作は許可されていません。');
    case 0:
      return plain('通信できませんでした。接続を確認してもう一度お試しください。');
    default:
      return plain('比較できませんでした。しばらくしてからもう一度お試しください。');
  }
}

export interface FormatCheckRow {
  label: string;
  value: string;
}

export function formatCheckRows(result: NlFormatCheckResult): FormatCheckRow[] {
  const rows: FormatCheckRow[] = [];
  for (const pair of Array.isArray(result.checks) ? result.checks : []) {
    if (Array.isArray(pair) && pair.length === 2 && typeof pair[0] === 'string' && typeof pair[1] === 'string') {
      rows.push({ label: pair[0], value: pair[1] });
    }
  }
  if (!rows.some((row) => row.label === '明細件数')) {
    rows.push({ label: '明細件数', value: `${result.row_count} 件` });
  }
  const card = typeof result.card_name === 'string' ? result.card_name.trim() : '';
  if (card !== '') {
    rows.push({ label: 'カード', value: card });
  }
  return rows;
}

export function signedYen(value: number): string {
  return value.toLocaleString('ja-JP');
}

export function scopeLabel(scope: string | null): string {
  if (scope === 'personal') {
    return '個人';
  }
  if (scope === 'shared') {
    return '共有';
  }
  return '—';
}

export function existingDateTime(usageDate: string): string {
  const match = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/.exec(usageDate);
  return match ? `${match[1]} ${match[2]}` : usageDate;
}

export function pageCount(total: number, size: number = RECONCILIATION_PAGE_SIZE): number {
  return Math.max(1, Math.ceil(total / size));
}

export function clampPage(total: number, page: number, size: number = RECONCILIATION_PAGE_SIZE): number {
  return Math.min(Math.max(0, page), pageCount(total, size) - 1);
}

export function pageOf<T>(rows: readonly T[], page: number, size: number = RECONCILIATION_PAGE_SIZE): T[] {
  const start = clampPage(rows.length, page, size) * size;
  return rows.slice(start, start + size);
}

export function rangeLabel(total: number, page: number, size: number = RECONCILIATION_PAGE_SIZE): string {
  if (total === 0) {
    return '0 件';
  }
  const start = clampPage(total, page, size) * size;
  return `${start + 1}〜${Math.min(start + size, total)} 件目 / 全 ${total} 件`;
}

export interface Paging {
  paged: boolean;
  first: boolean;
  last: boolean;
  range: string;
}

export function paging(total: number, page: number, size: number = RECONCILIATION_PAGE_SIZE): Paging {
  const shown = clampPage(total, page, size);
  return {
    paged: total > size,
    first: shown === 0,
    last: shown >= pageCount(total, size) - 1,
    range: rangeLabel(total, page, size),
  };
}

export function dayDiffLabel(days: number): string {
  return `${days > 0 ? '+' : ''}${days} 日`;
}

export function fileTooLarge(size: number): boolean {
  return size > MAX_STATEMENT_BYTES;
}

export const ADDITIONS_LINES_SHOWN = 10;

export interface AdditionsFailure {
  message: string;
  lines: string[];
  more: string | null;
}

export function describeAdditionsAdded(added: unknown): string {
  if (typeof added === 'number' && Number.isSafeInteger(added) && added > 0) {
    return `${added.toLocaleString('ja-JP')} 件を追加しました。`;
  }
  return '追加しました。件数は明細の一覧で確かめてください。';
}

const ADDITIONS_FILE_REFUSALS: ReadonlyMap<string, string> = new Map([
  ['statement_empty', '追加する行がありません。保存が終わってから、もう一度選んでください。'],
  ['statement_undecodable', '文字コードを読み取れません。UTF-8 か Shift_JIS で保存したファイルを選んでください。'],
  ['statement_not_tab_separated', 'タブ区切りのファイルではありません。列をタブで区切って保存したファイルを選んでください。'],
  ['statement_column_count', '列の数が合いません。1 行は 7 列です。'],
  ['statement_too_many_rows', '行の数が上限を超えています（1 回に 1,000 行まで）。'],
  ['statement_field_too_long', '長すぎる項目があります。項目の内容を確認してください。'],
  [
    'statement_rows_invalid',
    '登録できない値があります。日付が追加できる期間の中か、店名が空でないか、金額が 1 円以上かを確認してください。',
  ],
]);

const ADDITIONS_DUPLICATE_WORDS =
  'すでにある明細と同じ行か、ファイルの中で重なる行があるため、どの行も追加していません。次の行を消してから、もう一度選んでください。';

const ADDITIONS_REFUSALS: ReadonlyMap<string, string> = new Map([
  ['additions_duplicate', ADDITIONS_DUPLICATE_WORDS],
  [
    'additions_hidden_rows',
    'このファイルの利用月に、あなたからは見えない明細があるため、どの行も追加していません。その月の明細を登録した人に確認してください。',
  ],
  ['period_closed', '支払済みの月の行が含まれているため、どの行も追加していません。'],
  [
    'card_not_registered',
    '行を追加するカードを 1 枚に決められませんでした。管理者に、カードの登録を確認してもらってください。',
  ],
  [
    'additions_card_undetermined',
    '追加する行に付けるカードを決められませんでした。管理者に、カードの設定を確認してもらってください。',
  ],
  ['ledger_busy', 'ほかの登録を処理している最中でした。少し待ってから「もう一度送る」を押してください。'],
  ['idempotency_key_reused', 'この送信は前の送信と食い違うため、受け付けられませんでした。ファイルを選び直してください。'],
  ['idempotency_key_required', '送信の準備が整っていませんでした。画面を読み込み直してから、もう一度ファイルを選んでください。'],
  ['idempotency_key_invalid', '送信の準備が整っていませんでした。画面を読み込み直してから、もう一度ファイルを選んでください。'],
]);

const ADDITIONS_NOT_ADDED_409 = '行を追加できませんでした。もう一度お試しください。';
const ADDITIONS_NOT_ADDED_422 = '行を追加できませんでした。ファイルの内容を確認してください。';

function positiveLine(line: unknown): line is number {
  return typeof line === 'number' && Number.isSafeInteger(line) && line > 0;
}

function duplicateLines(detail: Record<string, unknown>): Pick<AdditionsFailure, 'lines' | 'more'> {
  const none = { lines: [], more: null };
  const lines = detail['lines'];
  if (!Array.isArray(lines)) {
    return none;
  }
  const labels: string[] = [];
  for (const entry of lines) {
    if (typeof entry !== 'object' || entry === null || Array.isArray(entry)) {
      return none;
    }
    const { line, against } = entry as Record<string, unknown>;
    if (!positiveLine(line) || (against !== 'existing' && against !== 'file')) {
      return none;
    }
    labels.push(`${line} 行目（${against === 'existing' ? '既存の明細と同じ' : 'ファイル内に同じ行がある'}）`);
  }
  const hidden = labels.length - ADDITIONS_LINES_SHOWN;
  return { lines: labels.slice(0, ADDITIONS_LINES_SHOWN), more: hidden > 0 ? `ほか ${hidden} 行` : null };
}

export function describeAdditionsFailure(status: number, body: unknown): AdditionsFailure {
  const plain = (message: string): AdditionsFailure => ({ message, lines: [], more: null });
  const record = typeof body === 'object' && body !== null && !Array.isArray(body) ? (body as Record<string, unknown>) : null;
  const rawDetail = record?.['detail'];
  const detail =
    typeof rawDetail === 'object' && rawDetail !== null && !Array.isArray(rawDetail)
      ? (rawDetail as Record<string, unknown>)
      : null;
  const code = detail?.['code'];

  switch (status) {
    case 422: {
      const words = typeof code === 'string' ? ADDITIONS_FILE_REFUSALS.get(code) : undefined;
      if (words !== undefined && detail !== null) {
        return plain(`${positiveLine(detail['line']) ? `${detail['line']} 行目: ` : ''}${words}`);
      }
      const refusal = typeof code === 'string' && code.startsWith('idempotency_key_') ? ADDITIONS_REFUSALS.get(code) : undefined;
      return plain(refusal ?? ADDITIONS_NOT_ADDED_422);
    }
    case 409: {
      if (record?.['code'] === 'ledger_busy') {
        return plain(ADDITIONS_REFUSALS.get('ledger_busy') ?? ADDITIONS_NOT_ADDED_409);
      }
      if (code === 'additions_duplicate' && detail !== null) {
        return { message: ADDITIONS_DUPLICATE_WORDS, ...duplicateLines(detail) };
      }
      const known =
        typeof code === 'string' && code !== 'ledger_busy' && !code.startsWith('idempotency_key_')
          ? ADDITIONS_REFUSALS.get(code)
          : undefined;
      return plain(known ?? ADDITIONS_NOT_ADDED_409);
    }
    case 413:
      return plain('ファイルが大きすぎます（4MB まで）。');
    case 415:
      return plain('このファイル形式は受け付けていません。');
    case 401:
      return plain('ログインの有効期限が切れました。ログインし直してください。');
    case 403:
      return plain('この操作は許可されていません。');
    case 0:
      return plain(
        '通信が途中で切れたため、行が追加されたかどうかが分かりません。「もう一度送る」で同じ内容を送り直しても、二重には追加されません。',
      );
    default:
      return plain(
        '行を追加できたかどうかを確かめられませんでした。「もう一度送る」で同じ内容を送り直しても、二重には追加されません。',
      );
  }
}

export function additionsMayResend(status: number, body: unknown): boolean {
  if (status === 0 || status >= 500) {
    return true;
  }
  return (
    status === 409 &&
    typeof body === 'object' &&
    body !== null &&
    (body as Record<string, unknown>)['code'] === 'ledger_busy'
  );
}
