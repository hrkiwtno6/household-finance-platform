import { Component, computed, inject, input, output } from '@angular/core';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { filingIsPossible } from './scope-control';
import { UI_COPY } from './ui-copy';

export type SaveBarCovers = 'filing' | 'filing-and-edits' | 'statement-preview';


@Component({
  selector: 'app-scope-save-bar',
  standalone: true,
  template: `
    @if (drawn()) {
    @if (count() > 0) {
      <span class="scope-save-bar__count" data-testid="pending-count">{{ count() }} {{ copy.ledger.pendingChanges }}</span>
    }
    @if (saving()) {
      <span class="scope-save-bar__status" role="status">保存中…</span>
    }
    <button
      type="button"
      class="save-scope-button"
      [disabled]="count() === 0 || saving() || disabled()"
      (click)="save.emit()"
    >{{ label() }}</button>
    }
  `,
  styles: [`
    :host {
      display: inline-flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: flex-end;
      gap: 10px 14px;
    }

    .scope-save-bar__count {
      color: var(--attention-text);
      font-weight: var(--font-weight-semibold);
    }

    .scope-save-bar__status {
      color: var(--ink-muted);
    }

    .save-scope-button {
      border: 1px solid var(--nav-neutral-border);
      background: var(--color-surface);
      color: var(--action-neutral-text);
      border-radius: 999px;
      padding: 10px 14px;
      font: inherit;
      font-size: 0.84rem;
      font-weight: var(--font-weight-semibold);
      cursor: pointer;
      transition: background-color 160ms ease, border-color 160ms ease, color 160ms ease, transform 160ms ease, box-shadow 160ms ease;
    }

    .save-scope-button:hover:not(:disabled) {
      transform: translateY(-1px);
      background: var(--color-primary);
      border-color: var(--color-primary);
      color: var(--color-on-primary);
      box-shadow: 0 12px 24px var(--color-shadow);
    }

    .save-scope-button:disabled {
      opacity: 0.55;
      cursor: not-allowed;
    }

    .save-scope-button:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }
  `],
})
export class ScopeSaveBarComponent {
  protected readonly copy = UI_COPY;

  private readonly display = inject(GroupDisplaySettingsService);

  readonly covers = input.required<SaveBarCovers>();

  protected readonly drawn = computed(() => (
    this.covers() !== 'filing'
    || filingIsPossible(this.display.writableScopes())
    || this.count() > 0
  ));

  readonly count = input.required<number>();
  readonly saving = input(false);
  readonly disabled = input(false);
  readonly label = input.required<string>();
  readonly save = output<void>();
}
