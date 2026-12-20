import { CommonModule } from '@angular/common';
import { Component, computed, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CategoryCatalogStore } from '../../core/category-presentation';
import { CategoryCatalogItem } from '../../core/api';

interface CategoryFormState {
  key: string;
  label: string;
  emoji: string;
  cashflow_group: string;
  active: boolean;
}

@Component({
  selector: 'app-category-management',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <section class="management-section">
      <div class="section-head">
        <div>
          <p class="eyebrow">Category Catalog</p>
          <h2>カテゴリ管理</h2>
          <p class="description">カテゴリの一覧確認、追加、修正、削除をここに集約します。</p>
        </div>
      </div>

      @if (message()) {
        <p class="info-text">{{ message() }}</p>
      }
      @if (error()) {
        <p class="error-text">{{ error() }}</p>
      }

      <form class="create-card" (ngSubmit)="createCategory()">
        <div class="create-grid">
          <label class="field">
            <span>キー</span>
            <input class="cell-input" type="text" [(ngModel)]="createForm.key" name="create_key" placeholder="groceries" />
          </label>
          <label class="field">
            <span>表示名</span>
            <input class="cell-input" type="text" [(ngModel)]="createForm.label" name="create_label" placeholder="groceries" />
          </label>
          <label class="field">
            <span>絵文字</span>
            <input class="cell-input" type="text" [(ngModel)]="createForm.emoji" name="create_emoji" placeholder="🛒" />
          </label>
          <label class="field">
            <span>cashflow_group</span>
            <select class="cell-input" [(ngModel)]="createForm.cashflow_group" name="create_cashflow_group">
              <option value="variable_expense">variable_expense</option>
              <option value="fixed_expense">fixed_expense</option>
              <option value="income">income</option>
            </select>
          </label>
          <label class="field checkbox-field">
            <input type="checkbox" [(ngModel)]="createForm.active" name="create_active" />
            <span>有効</span>
          </label>
        </div>
        <button class="primary-button" type="submit" [disabled]="isMutating()">カテゴリを追加</button>
      </form>

      <div class="table-wrapper">
        <table class="category-table">
          <thead>
            <tr>
              <th class="table-header">キー</th>
              <th class="table-header">表示名</th>
              <th class="table-header">絵文字</th>
              <th class="table-header">cashflow_group</th>
              <th class="table-header">状態</th>
              <th class="table-header action-column">操作</th>
            </tr>
          </thead>
          <tbody>
            @for (item of categories(); track item.key) {
              @if (editingKey() === item.key) {
                <tr class="editing-row">
                  <td class="table-cell key-cell">{{ item.key }}</td>
                  <td class="table-cell"><input class="cell-input" type="text" [(ngModel)]="editForm.label" name="edit_label_{{ item.key }}" /></td>
                  <td class="table-cell"><input class="cell-input" type="text" [(ngModel)]="editForm.emoji" name="edit_emoji_{{ item.key }}" /></td>
                  <td class="table-cell">
                    <select class="cell-input" [(ngModel)]="editForm.cashflow_group" name="edit_cashflow_{{ item.key }}">
                      <option value="variable_expense">variable_expense</option>
                      <option value="fixed_expense">fixed_expense</option>
                      <option value="income">income</option>
                    </select>
                  </td>
                  <td class="table-cell">
                    <label class="checkbox-field inline-checkbox">
                      <input type="checkbox" [(ngModel)]="editForm.active" name="edit_active_{{ item.key }}" />
                      <span>{{ editForm.active ? '有効' : '無効' }}</span>
                    </label>
                  </td>
                  <td class="table-cell action-cell">
                    <button class="table-action primary" type="button" (click)="saveEdit(item.key)" [disabled]="isMutating()">保存</button>
                    <button class="table-action" type="button" (click)="cancelEdit()" [disabled]="isMutating()">キャンセル</button>
                  </td>
                </tr>
              } @else {
                <tr>
                  <td class="table-cell key-cell">{{ item.key }}</td>
                  <td class="table-cell">{{ item.label }}</td>
                  <td class="table-cell emoji-cell">{{ item.emoji || '—' }}</td>
                  <td class="table-cell">{{ item.cashflow_group }}</td>
                  <td class="table-cell">{{ item.active ? '有効' : '無効' }}</td>
                  <td class="table-cell action-cell">
                    <button class="table-action" type="button" (click)="startEdit(item)" [disabled]="isMutating()">編集</button>
                    <button class="table-action danger" type="button" (click)="deleteCategory(item.key)" [disabled]="isMutating()">削除</button>
                  </td>
                </tr>
              }
            }
            @if (categories().length === 0) {
              <tr>
                <td colspan="6" class="empty-state">カテゴリがありません</td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    </section>
  `,
  styles: [`
    .management-section {
      background-color: var(--surface);
      box-shadow: 0 12px 30px rgba(2, 6, 23, 0.45);
      padding: 1rem;
      border-radius: 0.5rem;
      border: 1px solid var(--border);
    }

    .section-head {
      margin-bottom: 1rem;
    }

    .eyebrow {
      margin: 0 0 0.2rem;
      font-size: 0.72rem;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--muted);
    }

    h2 {
      margin: 0;
      color: var(--text);
    }

    .description {
      margin: 0.35rem 0 0;
      color: var(--muted);
      font-size: 0.9rem;
    }

    .create-card {
      margin-bottom: 1rem;
      padding: 1rem;
      border: 1px solid var(--border);
      border-radius: 0.75rem;
      background: rgba(148, 163, 184, 0.06);
    }

    .create-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
      gap: 0.75rem;
      margin-bottom: 0.75rem;
    }

    .field {
      display: grid;
      gap: 0.35rem;
      color: var(--muted);
      font-size: 0.82rem;
    }

    .checkbox-field {
      display: flex;
      align-items: center;
      gap: 0.5rem;
      color: var(--text);
    }

    .inline-checkbox {
      justify-content: flex-start;
    }

    .primary-button {
      padding: 0.55rem 1rem;
      border-radius: 0.375rem;
      border: none;
      background: var(--accent-strong);
      color: #e2e8f0;
      cursor: pointer;
    }

    .table-wrapper {
      overflow-x: auto;
    }

    .category-table {
      width: 100%;
      border-collapse: collapse;
    }

    .table-header {
      padding: 0.65rem 1rem;
      border-bottom: 1px solid var(--border);
      text-align: left;
      font-size: 0.875rem;
      color: var(--muted);
    }

    .table-cell {
      padding: 0.75rem 1rem;
      border-bottom: 1px solid var(--border);
      color: var(--text);
      vertical-align: middle;
    }

    .cell-input {
      width: 100%;
      padding: 0.5rem;
      border: 1px solid var(--border);
      border-radius: 0.375rem;
      background: var(--surface-2);
      color: var(--text);
      box-sizing: border-box;
    }

    .action-column {
      width: 180px;
    }

    .action-cell {
      white-space: nowrap;
    }

    .key-cell {
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 0.82rem;
    }

    .emoji-cell {
      font-size: 1.1rem;
    }

    .table-action {
      padding: 0.4rem 0.7rem;
      border-radius: 0.375rem;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      cursor: pointer;
      margin-right: 0.5rem;
    }

    .table-action:last-child {
      margin-right: 0;
    }

    .table-action.primary {
      background: var(--accent-strong);
      border-color: var(--accent-strong);
      color: #e2e8f0;
    }

    .table-action.danger {
      background: rgba(220, 38, 38, 0.14);
      border-color: rgba(220, 38, 38, 0.35);
      color: #fecaca;
    }

    .editing-row {
      background: rgba(148, 163, 184, 0.08);
    }

    .info-text {
      color: var(--muted);
    }

    .error-text {
      color: var(--danger);
    }

    .empty-state {
      text-align: center;
      color: var(--muted);
      padding: 1.25rem;
    }
  `],
})
export class CategoryManagement {
  protected readonly categories = computed(() => this.categoryCatalogStore.items());
  protected readonly isMutating = signal(false);
  protected readonly message = signal<string | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly editingKey = signal<string | null>(null);

  protected createForm: CategoryFormState = this.emptyForm();
  protected editForm: CategoryFormState = this.emptyForm();

  constructor(private readonly categoryCatalogStore: CategoryCatalogStore) {
    this.categoryCatalogStore.loadOnce();
  }

  protected createCategory() {
    const key = this.createForm.key.trim();
    if (!key) {
      this.error.set('カテゴリキーを入力してください。');
      return;
    }

    this.startMutation();
    this.categoryCatalogStore.createCategory(key).subscribe({
      next: () => {
        if (this.createForm.label.trim() || this.createForm.emoji.trim() || this.createForm.cashflow_group !== 'variable_expense' || !this.createForm.active) {
          this.categoryCatalogStore.updateCategory(key, {
            label: this.createForm.label.trim() || key,
            emoji: this.createForm.emoji.trim(),
            cashflow_group: this.createForm.cashflow_group,
            active: this.createForm.active,
          }).subscribe({
            next: () => this.finishCreate(`カテゴリ ${key} を追加しました。`),
            error: (err) => this.failMutation('カテゴリの追加後更新に失敗しました。', err),
          });
          return;
        }
        this.finishCreate(`カテゴリ ${key} を追加しました。`);
      },
      error: (err) => this.failMutation('カテゴリの追加に失敗しました。', err),
    });
  }

  protected startEdit(item: CategoryCatalogItem) {
    this.message.set(null);
    this.error.set(null);
    this.editingKey.set(item.key);
    this.editForm = {
      key: item.key,
      label: item.label,
      emoji: item.emoji,
      cashflow_group: item.cashflow_group,
      active: item.active,
    };
  }

  protected cancelEdit() {
    this.editingKey.set(null);
    this.error.set(null);
  }

  protected saveEdit(key: string) {
    this.startMutation();
    this.categoryCatalogStore.updateCategory(key, {
      label: this.editForm.label.trim() || key,
      emoji: this.editForm.emoji.trim(),
      cashflow_group: this.editForm.cashflow_group,
      active: this.editForm.active,
    }).subscribe({
      next: () => {
        this.isMutating.set(false);
        this.message.set(`カテゴリ ${key} を更新しました。`);
        this.editingKey.set(null);
      },
      error: (err) => this.failMutation('カテゴリの更新に失敗しました。', err),
    });
  }

  protected deleteCategory(key: string) {
    this.startMutation();
    this.categoryCatalogStore.deleteCategory(key).subscribe({
      next: () => {
        this.isMutating.set(false);
        this.message.set(`カテゴリ ${key} を削除しました。`);
        if (this.editingKey() === key) {
          this.editingKey.set(null);
        }
      },
      error: (err) => this.failMutation('カテゴリの削除に失敗しました。', err),
    });
  }

  private startMutation() {
    this.isMutating.set(true);
    this.message.set(null);
    this.error.set(null);
  }

  private finishCreate(message: string) {
    this.isMutating.set(false);
    this.createForm = this.emptyForm();
    this.message.set(message);
  }

  private failMutation(message: string, err: unknown) {
    console.error(message, err);
    this.error.set(message);
    this.isMutating.set(false);
  }

  private emptyForm(): CategoryFormState {
    return {
      key: '',
      label: '',
      emoji: '',
      cashflow_group: 'variable_expense',
      active: true,
    };
  }
}
