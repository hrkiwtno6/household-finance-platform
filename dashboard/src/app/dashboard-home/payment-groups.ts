import { PaymentFlowBlock, PaymentGroup, PaymentGroupKey } from './dashboard-home-model';
import { hasBilledRows } from './payment-status';

const GROUP_LABELS: Record<PaymentGroupKey, string> = {
  overdue: '期限超過',
  next: '次の引き落とし',
  upcoming: '今後',
  paid: '入金済み',
};

const GROUP_ORDER: PaymentGroupKey[] = ['overdue', 'next', 'upcoming', 'paid'];

export function nextPayment(blocks: PaymentFlowBlock[], today: string): PaymentFlowBlock | null {
  return blocks
    .filter((block) => block.manualStatus !== 'paid' && hasBilledRows(block) && block.dueDate >= today)
    .sort((a, b) => a.dueDate.localeCompare(b.dueDate) || a.cardName.localeCompare(b.cardName, 'ja'))[0] ?? null;
}

export function groupPayments(blocks: PaymentFlowBlock[], today: string): PaymentGroup[] {
  const next = nextPayment(blocks, today);
  const byGroup = new Map<PaymentGroupKey, PaymentFlowBlock[]>(GROUP_ORDER.map((key) => [key, []]));
  for (const block of blocks) {
    byGroup.get(groupOf(block, next, today))!.push(block);
  }
  return GROUP_ORDER
    .map((key) => ({
      key,
      label: GROUP_LABELS[key],
      blocks: byGroup.get(key)!.sort((a, b) => (
        key === 'paid' ? b.dueDate.localeCompare(a.dueDate) : a.dueDate.localeCompare(b.dueDate)
      ) || a.cardName.localeCompare(b.cardName, 'ja')),
    }))
    .filter((group) => group.blocks.length > 0);
}

function groupOf(block: PaymentFlowBlock, next: PaymentFlowBlock | null, today: string): PaymentGroupKey {
  if (block.manualStatus === 'paid') return 'paid';
  if (block.id === next?.id) return 'next';
  if (block.dueDate < today) return 'overdue';
  return 'upcoming';
}
