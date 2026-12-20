import { formatCurrency } from '@angular/common';


export function formatYen(amount: number): string {
  return formatCurrency(amount, 'en-US', '¥', 'JPY', '1.0-0');
}

export function formatShortYen(amount: number): string {
  if (amount < 0) {
    return `-${formatShortYen(-amount)}`;
  }
  if (amount >= 10000) {
    return `¥${(amount / 10000).toFixed(1)}万`;
  }
  return `¥${Math.round(amount / 1000)}千`;
}

export function formatAxisYen(amount: number): string {
  if (amount < 0) {
    return `-${formatAxisYen(-amount)}`;
  }
  if (amount === 0) {
    return '¥0';
  }
  const [value, unit] = amount >= 10000 ? [amount / 10000, '万'] : [amount / 1000, '千'];
  return `¥${Number.isInteger(value) ? value : value.toFixed(1)}${unit}`;
}

export function formatManYen(amount: number): string {
  const man = Math.round(amount / 10000);
  return man < 0 ? `-¥${-man}万` : `¥${man}万`;
}

export function formatYenDifference(difference: number | null): string {
  if (difference === null) return '—';
  const sign = difference > 0 ? '+' : difference < 0 ? '−' : '±';
  return `${sign}¥${Math.abs(Math.round(difference)).toLocaleString('ja-JP')}`;
}
