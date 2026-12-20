import { Injectable, inject, signal } from '@angular/core';

import { DashboardService } from '../core/dashboard.service';

export interface TrendEditDraft {
  merchant: string;
  cardId: string | null;
  category: string;
  amount: number | null;
}

export function sameDraft(left: TrendEditDraft, right: TrendEditDraft): boolean {
  return left.merchant === right.merchant
    && left.cardId === right.cardId
    && left.category === right.category
    && left.amount === right.amount;
}

export function writtenMonths(usageDates: ReadonlyArray<string | null | undefined>): string[] {
  return [...new Set(usageDates.filter((usageDate): usageDate is string => !!usageDate).map((usageDate) => usageDate.slice(0, 7)))];
}

@Injectable()
export class LedgerWrites {
  private readonly dashboard = inject(DashboardService);

  readonly trendEditDrafts = signal<Record<string, TrendEditDraft>>({});
  readonly trendEditingRows = signal<Record<string, true>>({});

  toggleEditing(transactionId: string): void {
    this.trendEditingRows.update(({ [transactionId]: open, ...rows }) => (open ? rows : { ...rows, [transactionId]: true }));
  }

  edit(transactionId: string, draft: TrendEditDraft): void {
    this.trendEditDrafts.update((drafts) => ({ ...drafts, [transactionId]: draft }));
  }

  land(months: string[], replacedRows: ReadonlyArray<string | null | undefined> = []): void {
    this.dropReplaced(replacedRows);
    this.dashboard.notifyChangesSaved();
    this.reread(months);
  }

  reread(months: string[]): void {
    this.dashboard.refreshDashboardMonths(months);
  }

  dropReplaced(replacedRows: ReadonlyArray<string | null | undefined>): void {
    const gone = new Set(replacedRows.filter((id): id is string => !!id));
    if (gone.size === 0) return;
    this.trendEditDrafts.update((drafts) => Object.fromEntries(Object.entries(drafts).filter(([id]) => !gone.has(id))));
    this.trendEditingRows.update((rows) => Object.fromEntries(Object.entries(rows).filter(([id]) => !gone.has(id))));
  }

  settleSent(sentRows: ReadonlySet<string>, sentDrafts: Record<string, TrendEditDraft>): void {
    const drafts = this.trendEditDrafts();
    const settled = (id: string) => sentRows.has(id)
      && id in sentDrafts
      && (!(id in drafts) || sameDraft(drafts[id], sentDrafts[id]));
    this.trendEditDrafts.set(Object.fromEntries(Object.entries(drafts).filter(([id]) => !settled(id))));
    this.trendEditingRows.set(Object.fromEntries(Object.entries(this.trendEditingRows()).filter(([id]) => !settled(id))));
  }

  rebaseCategory(transactionId: string, sentFrom: string, saved: string): void {
    const draft = this.trendEditDrafts()[transactionId];
    if (!draft || draft.category !== sentFrom) return;
    this.edit(transactionId, { ...draft, category: saved });
  }
}
