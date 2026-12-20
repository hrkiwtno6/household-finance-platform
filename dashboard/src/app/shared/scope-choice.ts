import { Component, computed, inject, input, output } from '@angular/core';
import { DashboardScopeKey } from '../core/dashboard-model';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { UserProfileService } from '../core/user-profile.service';
import { scopeControlOptions } from './scope-control';

@Component({
  selector: 'app-scope-choice',
  standalone: true,
  host: { '[class.scope-choice--field]': "layout() === 'field'" },
  template: `
    @if (sides().length > 0) {
    <div class="scope-switch" [class.scope-switch--field]="layout() === 'field'" role="group" [attr.aria-label]="label()">
      @for (side of sides(); track side.key) {
        <button
          type="button"
          class="scope-option"
          [class.scope-option--active-share]="side.key === 'share' && value() === 'share'"
          [class.scope-option--active-mine]="side.key === 'mine' && value() === 'mine'"
          [class.scope-option--pending]="pending()"
          [attr.aria-pressed]="value() === side.key"
          (click)="choose.emit(side.key)"
        >{{ side.label }}</button>
      }
    </div>
    }
  `,
  styles: [`
    :host {
      display: inline-block;
    }

    :host(.scope-choice--field) {
      display: block;
      min-width: 0;
    }

    .scope-switch {
      display: inline-flex;
      gap: 6px;
      padding: 4px;
      border-radius: 999px;
      border: 1px solid var(--color-outline);
      background: var(--color-surface);
    }

    .scope-option {
      border: 0;
      background: transparent;
      color: var(--ink-muted);
      border-radius: 999px;
      padding: 7px 10px;
      font: inherit;
      font-size: 0.78rem;
      font-weight: var(--font-weight-semibold);
      cursor: pointer;
      transition: background-color 160ms ease, color 160ms ease;
    }

    .scope-option:hover {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-hover-opacity)),
        rgba(var(--color-primary-rgb), var(--state-hover-opacity))
      );
      box-shadow: inset 0 0 0 1px var(--color-primary);
    }

    .scope-option:active {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity)),
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity))
      );
    }

    .scope-option:disabled {
      cursor: not-allowed;
      opacity: var(--state-disabled-content-opacity);
    }

    .scope-option:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }

    .scope-option--pending {
      box-shadow: inset 0 0 0 1px var(--color-outline);
    }

    .scope-option--active-share {
      background-color: var(--color-shared-container);
      background-image: none;
      color: var(--color-on-shared-container);
      border-left: 3px solid var(--color-shared);
    }

    .scope-option--active-mine {
      background-color: var(--color-personal-a-container);
      background-image: none;
      color: var(--color-on-personal-a-container);
      border-left: 3px solid var(--color-personal-a);
    }

    @media (max-width: 959px) {
      .scope-option {
        padding: 10px 16px;
      }
    }

    .scope-switch--field {
      display: grid;
      grid-auto-flow: column;
      grid-auto-columns: minmax(0, 1fr);
      gap: var(--choice-field-gap);
      padding: var(--choice-field-padding);
    }

    .scope-switch--field .scope-option {
      box-sizing: border-box;
      min-width: 0;
      min-height: var(--choice-field-height);
      padding: 0 10px;
      font-size: var(--choice-field-font-size);
      line-height: 1.2;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
  `],
})
export class ScopeChoiceComponent {
  protected readonly display = inject(GroupDisplaySettingsService);
  private readonly profile = inject(UserProfileService);

  constructor() {
    this.profile.ensureLoaded();
  }

  protected readonly sides = computed<Array<{ key: DashboardScopeKey; label: string }>>(() => (
    scopeControlOptions(
      this.display.writableScopes(),
      (division) => this.profile.displayName(division),
    ).map((option) => ({
      key: (option.key === 'share' ? 'share' : 'mine') as DashboardScopeKey,
      label: option.label,
    }))
  ));

  readonly value = input<DashboardScopeKey | null>(null);
  readonly pending = input(false);
  readonly layout = input<'inline' | 'field'>('inline');
  readonly label = input.required<string>();
  readonly choose = output<DashboardScopeKey>();
}
