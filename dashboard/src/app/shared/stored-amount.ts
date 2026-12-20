export const MAX_STORED_AMOUNT = 2_147_483_647;

export type StoredAmountProblem = 'empty' | 'zero' | 'not-integer' | 'too-large';

export function storedAmountProblem(amount: number | null | undefined): StoredAmountProblem | null {
  if (amount === null || amount === undefined) return 'empty';
  if (!Number.isInteger(amount)) return 'not-integer';
  if (amount === 0) return 'zero';
  if (amount > MAX_STORED_AMOUNT || amount < -MAX_STORED_AMOUNT) return 'too-large';
  return null;
}

export function storedAmountMessage(problem: StoredAmountProblem | null): string {
  switch (problem) {
    case 'empty': return '金額を入力してください';
    case 'zero': return '0円では保存できません';
    case 'not-integer': return '金額は整数で入力してください';
    case 'too-large': return `金額は${MAX_STORED_AMOUNT.toLocaleString('ja-JP')}円以内で入力してください`;
    default: return '';
  }
}
