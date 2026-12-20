import { Injectable, computed, signal } from '@angular/core';
import { of, tap } from 'rxjs';
import { ApiService, CategoryCatalogItem, UpdateCategoryPayload } from './api';

@Injectable({
  providedIn: 'root',
})
export class CategoryCatalogStore {
  private readonly loaded = signal(false);
  readonly items = signal<CategoryCatalogItem[]>([]);
  readonly byKey = computed(() => new Map(this.items().map((item) => [item.key, item])));

  constructor(private api: ApiService) {}

  loadOnce() {
    if (this.loaded()) return;
    this.api.getCategories().subscribe({
      next: (items) => {
        this.items.set(this.sortedItems(items));
        this.loaded.set(true);
      },
      error: (err) => {
        console.error('Failed to load category catalog', err);
      },
    });
  }

  optionKeys(): string[] {
    return this.items()
      .filter((item) => item.active !== false)
      .map((item) => item.key);
  }

  formatCategoryLabel(category: string | null | undefined): string {
    const key = category ?? 'uncategorized';
    const item = this.byKey().get(key);
    const label = item?.label || key;
    const emoji = item?.emoji || '';
    return emoji ? `${emoji} ${label}` : label;
  }

  createCategory(key: string) {
    const normalized = key.trim();
    const existing = this.byKey().get(normalized);
    if (existing) {
      return of(existing);
    }
    return this.api.createCategory({
      key: normalized,
      label: normalized,
      emoji: '',
      cashflow_group: 'variable_expense',
      active: true,
    }).pipe(
      tap((created) => {
        this.items.update((items) => this.sortedItems([...items.filter((item) => item.key !== created.key), created]));
        this.loaded.set(true);
      }),
    );
  }

  updateCategory(key: string, payload: UpdateCategoryPayload) {
    return this.api.updateCategory(key, payload).pipe(
      tap((updated) => {
        this.items.update((items) => this.sortedItems(items.map((item) => (item.key === key ? updated : item))));
      }),
    );
  }

  deleteCategory(key: string) {
    return this.api.deleteCategory(key).pipe(
      tap(() => {
        this.items.update((items) => items.filter((item) => item.key !== key));
      }),
    );
  }

  private sortedItems(items: CategoryCatalogItem[]): CategoryCatalogItem[] {
    return [...items].sort((a, b) => a.key.localeCompare(b.key, 'ja'));
  }
}
