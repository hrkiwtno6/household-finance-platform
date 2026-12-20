import { Injectable, signal } from '@angular/core';
import { map, switchMap, tap } from 'rxjs';
import {
  ApiService,
  CategoryFeedbackPayload,
  MerchantCategoryFeedbackPayload,
  TransactionItem,
  TransactionUpsertPayload,
} from './api';
import { today } from '../shared/calendar';

@Injectable({
  providedIn: 'root',
})
export class TransactionsStore {
  private readonly loaded = signal(false);
  readonly items = signal<TransactionItem[]>([]);
  readonly loading = signal(false);
  readonly error = signal<string | null>(null);

  constructor(private api: ApiService) {}

  loadOnce() {
    if (this.loaded() || this.loading()) return;
    this.load();
  }

  load(force = false) {
    if (this.loading()) return;
    if (!force && this.loaded()) return;
    this.loading.set(true);
    this.error.set(null);
    this.api.getTransactions().subscribe({
      next: (summary) => {
        this.items.set(summary.items ?? []);
        this.loaded.set(true);
        this.loading.set(false);
      },
      error: (err) => {
        console.error('Failed to fetch transactions', err);
        this.error.set('Failed to load data');
        this.loading.set(false);
      },
    });
  }

  createTransaction(payload: TransactionUpsertPayload) {
    return this.api.createTransaction(payload).pipe(
      tap((created) => {
        this.items.update((items) => [created, ...items]);
      }),
    );
  }

  updateTransaction(id: number, payload: TransactionUpsertPayload) {
    return this.api.updateTransaction(id, payload).pipe(
      tap((updated) => {
        this.items.update((items) => items.map((item) => (item.id === id ? updated : item)));
      }),
    );
  }

  deleteTransaction(id: number) {
    return this.api.deleteTransaction(id).pipe(
      tap(() => {
        this.items.update((items) => items.filter((item) => item.id !== id));
      }),
    );
  }

  reclassifyCategorization() {
    return this.api.reclassifyCategorization().pipe(
      switchMap((result) =>
        this.api.getTransactions().pipe(
          tap((summary) => {
            this.items.set(summary.items ?? []);
                this.loaded.set(true);
          }),
          map(() => result),
        ),
      ),
    );
  }

  submitCategoryFeedback(id: number, payload: CategoryFeedbackPayload) {
    return this.api.submitCategoryFeedback(id, payload).pipe(
      tap((updated) => {
        this.items.update((items) => items.map((item) => (item.id === id ? updated : item)));
      }),
    );
  }

  submitMerchantCategoryFeedback(payload: MerchantCategoryFeedbackPayload) {
    return this.api.submitMerchantCategoryFeedback(payload).pipe(
      tap((response) => {
        const updatedById = new Map(response.items.map((item) => [item.id, item]));
        this.items.update((items) => items.map((item) => updatedById.get(item.id) ?? item));
      }),
    );
  }
}
