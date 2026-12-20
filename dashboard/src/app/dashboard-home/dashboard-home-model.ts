import { ScopeTransactionRow } from '../core/dashboard-model';

export type PaymentScope = 'shared' | 'personal';
export type PaymentPerson = string;
export type PaymentBlockStatus = 'completed' | 'upcoming' | 'soon' | 'overdue' | 'unconfirmed';

export type PaymentGroupKey = 'overdue' | 'next' | 'upcoming' | 'paid';

export interface PaymentFlowTransaction {
  transactionId: string;
  usedAt: string;
  merchant: string;
  signedAmount: number;
  category: string;
  sourceRow: ScopeTransactionRow;
}

export interface PaymentDepositInstruction {
  person: PaymentPerson;
  sharedAmount: number;
  personalAmount: number;
  advanceAmount: number;
  requiredAmount: number;
}

export interface PaymentRentShare {
  person: PaymentPerson;
  ratioBp: number;
  amount: number;
}

export interface PaymentFlowBlock {
  id: string;
  kind: 'card' | 'rent';
  rentShares: PaymentRentShare[];
  cardId: string;
  cardName: string;
  accountName: string;
  dueDate: string;
  status: PaymentBlockStatus;
  manualStatus: 'paid' | 'unpaid';
  amount: number;
  sharedTotal: number;
  personalTotal: number;
  depositInstructions: PaymentDepositInstruction[];
  transactionCount: number;
}

export interface PaymentGroup {
  key: PaymentGroupKey;
  label: string;
  blocks: PaymentFlowBlock[];
}
