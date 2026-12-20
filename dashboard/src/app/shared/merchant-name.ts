export const MAX_MERCHANT_LENGTH = 100;

export type MerchantProblem = 'malformed' | 'control' | 'blank' | 'too-long';

const CONTROL_CHARACTER = /[\u0000-\u001f\u007f-\u009f]/;
const LONE_SURROGATE = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?:^|[^\uD800-\uDBFF])[\uDC00-\uDFFF]/;

export function normalizedMerchant(text: string): string {
  return text.trim();
}

export function merchantProblem(text: string): MerchantProblem | null {
  if (LONE_SURROGATE.test(text)) {
    return 'malformed';
  }
  if (CONTROL_CHARACTER.test(text)) {
    return 'control';
  }
  const normalized = normalizedMerchant(text);
  if (normalized === '') {
    return 'blank';
  }
  return [...normalized].length > MAX_MERCHANT_LENGTH ? 'too-long' : null;
}
