import { HttpErrorResponse, HttpInterceptorFn, HttpRequest, HttpResponse } from '@angular/common/http';
import { delay, of, throwError } from 'rxjs';
import { dateKey, monthKey, shiftMonth } from '../app/shared/calendar';
import type {
  CategoryCatalogItem,
  CategoryMonthlyTotalItem,
  RefileItem,
  TransactionItem,
  TransactionOverrideBulkItem,
} from '../app/core/api';
import type { PaymentScheduleItem } from '../app/core/payment-flow-api.service';

// All fixtures are fictional and scoped to this page load. No network fallback.
const now = new Date();
const current = monthKey(now);
const avatar = (color: string) =>
  'data:image/svg+xml;base64,' +
  btoa(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40"><circle cx="20" cy="20" r="20" fill="${color}"/><circle cx="20" cy="15" r="7" fill="white"/><path d="M7 36a13 13 0 0 1 26 0" fill="white"/></svg>`,
  );
const me = {
  user_id: 'demo-a',
  group_id: 'sample',
  display_name: 'アオイ（デモ）',
  avatar_url: avatar('#4878b3'),
};
const partner = {
  user_id: 'demo-b',
  group_id: 'sample',
  display_name: 'ソラ',
  avatar_url: avatar('#b97455'),
};
const profile = {
  display_name: me.display_name,
  user_name: me.display_name,
  group_name: 'デモ世帯',
  icon_image_base64: me.avatar_url,
  user_icon_image_base64: me.avatar_url,
};
const settings = {
  show_shared: true,
  self_user_id: me.user_id,
  members: [
    {
      user_id: partner.user_id,
      display_name: partner.display_name,
      outgoing_status: 'enabled',
      incoming_status: 'enabled',
      available_actions: ['disable'],
    },
  ],
};
const cards = ['JCB', '三井住友カード NL'].map((label, i) => ({
  card_id: i ? 'nl' : 'jcb',
  label,
  display_name: label,
  is_default: !i,
}));
const categories: CategoryCatalogItem[] = [
  ['food', '食費', '🍽️'],
  ['daily', '日用品', '🧼'],
  ['transport', '交通費', '🚃'],
  ['leisure', '趣味・娯楽', '🎬'],
  ['utilities', '水道光熱費', '💡'],
  ['communication', '通信費', '📱'],
  ['clothes', '衣服', '👕'],
  ['uncategorized', '未分類', ''],
].map(([key, label, emoji]) => ({ key, label, emoji, cashflow_group: 'variable_expense', active: true }));
type Row = TransactionItem & {
  transaction_id: string;
  card_id: string;
  manual_revision?: number;
  is_manual?: boolean;
};
let rows: Row[] = [];
let id = 0;
const shops: [string, number, number, boolean][] = [
  ['緑のマルシェ', 0, 4680, true],
  ['空色カフェ', 0, 780, false],
  ['南北鉄道', 2, 3000, false],
  ['ひかり映画館', 3, 3600, true],
  ['木の実ストア', 1, 2360, true],
  ['こもれび電力', 4, 9700, true],
  ['湖畔モバイル', 5, 3100, false],
  ['風の洋服店', 6, 5800, false],
  ['月の書店', 3, 1690, false],
  ['丘のスーパー', 0, 6240, true],
  ['青葉ドラッグ', 1, 1380, true],
  ['港町ダイニング', 0, 5900, true],
  ['水辺ベーカリー', 0, 980, true],
  ['環状バス', 2, 480, false],
  ['森の雑貨店', 1, 2490, true],
];
for (let offset = -24; offset <= 0; offset++) {
  const month = shiftMonth(current, offset);
  const seed = Number(month.replace('-', ''));
  for (let i = 0; i < 42; i++) {
    const day = 1 + Math.floor((i * 28) / 42);
    if (!offset && day > now.getDate()) break;
    const [merchant, k, base, shared] = shops[(i + seed) % shops.length];
    const card = cards[(i + Math.floor(i / 4)) % 2];
    const owner = shared ? null : (i % 3 ? me : partner).user_id;
    const amount = i === 35 ? -600 : base + (((seed * 17 + i * 73) % 51) - 25) * 10;
    rows.push({
      id: ++id,
      transaction_id: 'example-' + id,
      source: card.card_id === 'nl' ? 'mail_nl_notice_v1' : 'mail_jcb_notice_v1',
      usage_date: month + '-' + String(day).padStart(2, '0') + 'T' + (i % 2 ? '18:20' : '10:15') + ':00',
      merchant,
      merchant_normalized: merchant,
      amount,
      category: categories[i === 13 ? 7 : k].key,
      category_source: 'rule',
      needs_review: i === 13,
      merchant_learnable: true,
      scope: shared ? 'shared' : 'personal',
      personal_user_id: owner,
      card_id: card.card_id,
      card_label: card.label,
    });
  }
}
const sum = (items: Row[]) => items.reduce((total, x) => total + x.amount, 0);
const summary = (items: Row[]) => ({
  items,
  total: sum(items),
  count: items.length,
  average: items.length ? sum(items) / items.length : 0,
});
const booked = (x: Row) => shiftMonth(x.usage_date.slice(0, 7), 1) + '-' + x.card_id;
const byPayment = (key: string) => rows.filter((x) => booked(x) === key);
const statuses = new Map<string, 'paid' | 'unpaid'>();
function payment(month: string, card: (typeof cards)[number]): PaymentScheduleItem {
  const payment_id = month + '-' + card.card_id;
  const items = byPayment(payment_id);
  const shared_total = sum(items.filter((x) => x.scope === 'shared'));
  const withdrawal_date = month + (card.is_default ? '-10' : '-26');
  const status = statuses.get(payment_id) ?? (withdrawal_date < dateKey(now) ? 'paid' : 'unpaid');
  const gap = (Date.parse(withdrawal_date) - Date.parse(dateKey(now))) / 86400000;
  return {
    payment_id,
    kind: 'card',
    card_id: card.card_id,
    card_name: card.label,
    withdrawal_date,
    account_name: card.is_default ? 'あおぞら口座（架空）' : 'みどり口座（架空）',
    account_alias: card.label,
    shared_total,
    personal_total: sum(items) - shared_total,
    required_total: sum(items),
    transaction_count: items.length,
    status,
    schedule_status:
      status === 'paid'
        ? 'completed'
        : gap < 0
          ? 'overdue'
          : gap <= 7
            ? 'soon'
            : month > current
              ? 'unconfirmed'
              : 'upcoming',
    deposit_instructions: [me, partner].map((u, i) => {
      const shared_amount = i ? Math.floor(shared_total / 2) : Math.ceil(shared_total / 2);
      const personal_amount = sum(
        items.filter((x) => x.scope === 'personal' && x.personal_user_id === u.user_id),
      );
      return {
        person: u.user_id,
        label: u.display_name,
        shared_amount,
        personal_amount,
        advance_amount: 0,
        required_amount: shared_amount + personal_amount,
      };
    }),
  };
}
function respond(req: HttpRequest<unknown>): unknown {
  const url = req.url;
  const path = url.split('/').map(decodeURIComponent);
  const q = req.params;
  const body = req.body as Record<string, any>;
  const month = q.get('month') || current;
  const owner = q.get('owner') || me.user_id;
  const scope = q.get('scope');
  const inMonth = (m: string) =>
    rows.filter(
      (r) =>
        r.usage_date.startsWith(m) &&
        (!scope || scope === r.scope) &&
        (r.scope === 'shared' || r.personal_user_id === owner),
    );
  if (url === '/auth/me') return { ...me, email: 'demo@example.invalid', avatar_image_base64: me.avatar_url };
  if (url === '/users/me/profile') {
    if (req.method === 'PATCH') {
      Object.assign(profile, body);
      me.display_name = profile.user_name = profile.display_name;
      me.avatar_url = profile.user_icon_image_base64 = profile.icon_image_base64 || me.avatar_url;
    }
    return profile;
  }
  if (url === '/groups/me/display-settings') {
    if (body) settings.show_shared = body['show_shared'];
    return settings;
  }
  if (url === '/payment-flow/cards') return cards;
  if (url === '/payment-flow/statuses')
    return [...statuses].map(([payment_id, status]) => ({
      payment_id,
      status,
      updated_at: now.toISOString(),
    }));
  if (path[1] === 'payment-flow' && path[2] === 'statuses') {
    statuses.set(path[3], body['status']);
    return { payment_id: path[3], status: body['status'], updated_at: now.toISOString() };
  }
  if (path[1] === 'payment-flow' && path[2] === 'payments') return summary(byPayment(path[3]));
  if (url === '/dashboard/payment-schedule' || url === '/dashboard/payment-history') {
    const history = url.endsWith('history');
    const months = [];
    for (
      let m = q.get('from') || shiftMonth(current, -12);
      m <= (q.get('to') || current);
      m = shiftMonth(m, 1)
    ) {
      months.push({
        month: m,
        payments: cards
          .map((c) => payment(m, c))
          .filter((p) => (history ? p.status === 'paid' : p.status !== 'paid')),
      });
    }
    return { generated_at: now.toISOString(), participants: { me, others: [partner] }, months };
  }
  if (url === '/dashboard/transactions' || (url === '/transactions' && req.method === 'GET'))
    return summary(inMonth(month));
  if (url === '/dashboard/summary') {
    const items = inMonth(month),
      total = sum(items),
      previous_total = sum(inMonth(shiftMonth(month, -1)));
    return {
      month,
      scope,
      total,
      previous_total,
      difference: total - previous_total,
      count: items.length,
      status: month < current ? 'confirmed' : 'pending',
    };
  }
  if (url === '/dashboard/category-monthly-summaries') {
    const groups = new Map<string, CategoryMonthlyTotalItem>();
    for (const m of (q.get('months') || month).split(','))
      for (const x of inMonth(m)) {
        const key = [m, x.scope, x.category].join('/');
        const g = groups.get(key) ?? {
          month: m,
          scope: x.scope ?? null,
          category: x.category ?? null,
          amount: 0,
          transaction_count: 0,
        };
        g.amount += x.amount;
        g.transaction_count++;
        groups.set(key, g);
      }
    return [...groups.values()];
  }
  if (url === '/categorization/reclassify') {
    // No model is run. Only apply explicit feedback for the same fictional merchant.
    const choices = new Map(
      rows.filter((x) => x.category_feedback_status === 'success').map((x) => [x.merchant, x.category]),
    );
    let changed = 0;
    for (const x of rows) {
      const choice = choices.get(x.merchant);
      if (choice && !x.is_edited && choice !== x.category) {
        x.category = choice;
        changed++;
      }
    }
    return {
      rebuilt_count: changed,
      skipped_count: rows.length - changed,
      synced_count: changed,
      duration_seconds: 0,
    };
  }
  if (url === '/categories') {
    if (req.method === 'GET') return categories;
    const item = {
      label: body['key'],
      key: body['key'],
      emoji: '',
      active: true,
      cashflow_group: 'variable_expense',
      ...body,
    };
    categories.push(item);
    return item;
  }
  if (path[1] === 'categories') {
    const i = categories.findIndex((c) => c.key === path[2]);
    if (i < 0) throw new Error();
    if (req.method === 'DELETE') {
      categories.splice(i, 1);
      return { key: path[2], deleted: true };
    }
    return Object.assign(categories[i], body);
  }
  const find = (key: string) => {
    const x = rows.find((r) => r.transaction_id === key || String(r.id) === key);
    if (!x) throw new Error();
    return x;
  };
  if (url === '/transactions/refile')
    return {
      items: (body['items'] as RefileItem[]).map((item) => {
        const x = find(item.transaction_id);
        x.scope = item.to.scope;
        x.personal_user_id = item.to.owner_user_id;
        return { transaction_id: x.transaction_id, ...item.to, changed: true };
      }),
    };
  if (url === '/transactions/overrides/bulk')
    return {
      items: (body['items'] as TransactionOverrideBulkItem[]).map((item) => {
        const x = find(item.transaction_id);
        Object.assign(x, item, { is_edited: true });
        x.personal_user_id = x.scope === 'personal' ? x.personal_user_id || me.user_id : null;
        return { transaction_id: x.transaction_id, saved: true };
      }),
    };
  if (url === '/manual-transactions' || url === '/transactions') {
    if (body['is_advance']) throw new Error();
    const x: Row = {
      ...body,
      id: ++id,
      transaction_id: 'manual-' + id,
      card_id: body['card_id'] || 'jcb',
      usage_date: body['usage_date'],
      amount: body['amount'],
      merchant: body['merchant'],
      source: 'manual_dashboard_v1',
      is_manual: true,
      manual_revision: 1,
      personal_user_id: body['scope'] === 'personal' ? me.user_id : null,
    };
    x.card_label = cards.find((c) => c.card_id === x.card_id)?.label;
    rows.push(x);
    return {
      ...x,
      payment_id: booked(x),
      manual_fields: Object.keys(body),
      last_changed_fields: [],
      deleted: false,
    };
  }
  if (path[1] === 'transactions' || path[1] === 'manual-transactions') {
    const x = find(path[2] === 'by-transaction-id' ? path[3] : path[2]);
    if (req.method === 'DELETE') {
      rows = rows.filter((r) => r !== x);
      return x.is_manual ? { ...x, deleted: true, deleted_at: new Date().toISOString() } : null;
    }
    if (path[3] === 'category-feedback') {
      x.category_feedback_status = body['status'];
      return x;
    }
    Object.assign(x, body, { is_edited: true });
    x.personal_user_id = x.scope === 'personal' ? x.personal_user_id || me.user_id : null;
    if (path[4] === 'override') return { transaction_id: x.transaction_id, saved: true };
    if (!x.is_manual) return x;
    x.manual_revision = (x.manual_revision ?? 0) + 1;
    return { ...x, manual_fields: Object.keys(body), last_changed_fields: Object.keys(body), deleted: false };
  }
  if (url === '/categorization-feedback/bulk') {
    const items: Row[] = [];
    for (const rule of body['items'])
      for (const x of rows)
        if (x.merchant === rule.merchant_name) {
          x.category = rule.category;
          x.category_feedback_status = rule.status;
          x.needs_review = false;
          items.push(x);
        }
    return { items };
  }
  if (url === '/ai/chat')
    return {
      provider: body['provider'],
      model: 'demo',
      response: 'デモ用の固定応答です。外部のAIサービスには送信していません。',
    };
  throw new Error();
}

export const demoApi: HttpInterceptorFn = (req) => {
  try {
    return of(new HttpResponse({ body: structuredClone(respond(req)) })).pipe(delay(65));
  } catch {
    return throwError(
      () =>
        new HttpErrorResponse({
          status: 409,
          url: req.url,
          error: { code: 'demo_unavailable', detail: '公開デモではこの操作は利用できません。' },
        }),
    );
  }
};
