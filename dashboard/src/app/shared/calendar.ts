
export function today(): Date {
  return new Date();
}

function four(year: number): string {
  return String(year).padStart(4, '0');
}

function two(value: number): string {
  return String(value).padStart(2, '0');
}

export function dateKey(value: Date = today()): string {
  return `${four(value.getFullYear())}-${two(value.getMonth() + 1)}-${two(value.getDate())}`;
}

export function monthKey(value: Date = today()): string {
  return `${four(value.getFullYear())}-${two(value.getMonth() + 1)}`;
}

export function shiftMonth(key: string, offset: number): string {
  const [year, month] = key.split('-').map(Number);
  const index = year * 12 + (month - 1) + offset;
  const shiftedYear = Math.floor(index / 12);
  return `${four(shiftedYear)}-${two(index - shiftedYear * 12 + 1)}`;
}

export function daysInMonth(key: string): number {
  const [year, month] = key.split('-').map(Number);
  if (month === 2) {
    const leap = (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
    return leap ? 29 : 28;
  }
  return month === 4 || month === 6 || month === 9 || month === 11 ? 30 : 31;
}

export function firstDayOf(key: string): Date {
  const [year, month] = key.split('-').map(Number);
  const value = new Date(2000, 0, 1);
  value.setFullYear(year, month - 1, 1);
  return value;
}

export function monthsBefore(key: string, count: number): string[] {
  const months: string[] = [];
  for (let step = count; step >= 1; step -= 1) {
    months.push(shiftMonth(key, -step));
  }
  return months;
}

export const WEEKDAY_LABELS = ['日', '月', '火', '水', '木', '金', '土'] as const;

export function weekdayLabel(key: string): string {
  return WEEKDAY_LABELS[new Date(`${key}T00:00:00`).getDay()];
}

export function isDepositReminderWindow(reference: Date = today()): boolean {
  const day = reference.getDate();
  return day >= 5 && day <= 10;
}
