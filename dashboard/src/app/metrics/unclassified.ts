export interface UnclassifiedJudged {
  apiCategory: string | null;
  categorySource: string;
  needsReview: boolean;
}

export function isUnclassified(row: UnclassifiedJudged): boolean {
  if (row.apiCategory == null || row.apiCategory === 'uncategorized') return true;
  return row.needsReview && row.categorySource !== 'manual';
}

export function filterUnclassified<T extends UnclassifiedJudged>(rows: readonly T[], on: boolean): T[] {
  return on ? rows.filter(isUnclassified) : [...rows];
}
