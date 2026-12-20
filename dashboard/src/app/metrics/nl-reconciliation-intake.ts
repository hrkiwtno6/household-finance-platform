export type ImportStep = 'choose' | 'review' | 'register';

export interface ImportState {
  applied: boolean;
  confirming: boolean;
  applying: boolean;
  uncertain: boolean;
  planShown: boolean;
  formatShown: boolean;
  working: boolean;
  planDead: boolean;
}

export function importStep(state: Partial<ImportState> | null | undefined): ImportStep {
  const on = (key: keyof ImportState) => state?.[key] === true;
  if (on('applied') || on('confirming') || on('applying') || on('uncertain')) {
    return 'register';
  }
  if (on('planShown') || on('formatShown') || on('working') || on('planDead')) {
    return 'review';
  }
  return 'choose';
}

const KIB = 1024;
const MIB = 1024 * 1024;

export function fileSizeLabel(bytes: unknown): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) {
    return '';
  }
  const whole = Math.floor(bytes);
  if (whole < KIB) {
    return `${whole} バイト`;
  }
  if (whole < MIB) {
    return `${roundUp(whole / KIB)} KB`;
  }
  return `${roundUp(whole / MIB)} MB`;
}

function roundUp(value: number): string {
  return (Math.ceil(value * 10 - 1e-9) / 10).toFixed(1);
}

export const DROP_ONE_AT_A_TIME = 'ファイルは 1 つずつドロップしてください。';
export const DROP_CSV_ONLY = 'CSV ファイル（.csv）をドロップしてください。';

export type DropOutcome =
  | { kind: 'ignore' }
  | { kind: 'problem'; message: string }
  | { kind: 'file'; file: File };

export function droppedFile(files: ArrayLike<File> | null | undefined): DropOutcome {
  if (!files || files.length === 0) {
    return { kind: 'ignore' };
  }
  if (files.length > 1) {
    return { kind: 'problem', message: DROP_ONE_AT_A_TIME };
  }
  const file = files[0];
  if (!file || !/\.csv$/i.test(file.name ?? '')) {
    return { kind: 'problem', message: DROP_CSV_ONLY };
  }
  return { kind: 'file', file };
}
