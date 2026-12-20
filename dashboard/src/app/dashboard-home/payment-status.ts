import { PaymentFlowBlock } from './dashboard-home-model';

export function hasBilledRows(block: Pick<PaymentFlowBlock, 'transactionCount' | 'kind'>): boolean {
  return block.kind === 'rent' || block.transactionCount > 0;
}
