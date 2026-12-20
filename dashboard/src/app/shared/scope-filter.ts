import { Component, computed, inject, input, output } from '@angular/core';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { UserProfileService } from '../core/user-profile.service';
import { scopeControlOptions } from './scope-control';

export type ScopeFilterKey = 'all' | 'share' | 'mine' | (string & {});

interface ScopeFilterOption {
  key: ScopeFilterKey;
  label: string;
}

@Component({
  selector: 'app-scope-filter',
  standalone: true,
  template: `
    @if (options().length > 0) {
    <label class="scope-select">
      <span class="scope-select__label">{{ label() }}</span>
      <select
        class="scope-select__control"
        [attr.aria-label]="label()"
        [value]="value()"
        (change)="valueChange.emit($any($event.target).value)"
      >
        @for (option of options(); track option.key) {
          <option [value]="option.key" [selected]="value() === option.key">{{ option.label }}</option>
        }
      </select>
    </label>
    }
  `,
  styles: [`
    :host {
      display: inline-block;
      max-width: 100%;
    }

    .scope-select {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      max-width: 100%;
    }

    .scope-select__label {
      color: var(--ink-muted);
      font-size: 0.82rem;
      white-space: nowrap;
    }

    .scope-select__control {
      min-height: 36px;
      max-width: 100%;
      padding: 0 12px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background-color: var(--surface-2);
      color: var(--text);
      font: inherit;
      cursor: pointer;
    }

    .scope-select__control:hover {
      border-color: var(--color-primary);
    }

    .scope-select__control:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }
  `],
})
export class ScopeFilterComponent {
  private readonly display = inject(GroupDisplaySettingsService);
  private readonly profile = inject(UserProfileService);

  constructor() {
    this.profile.ensureLoaded();
  }

  readonly value = input.required<ScopeFilterKey>();
  readonly label = input.required<string>();
  readonly valueChange = output<ScopeFilterKey>();

  protected readonly options = computed<ScopeFilterOption[]>(() => {
    const divisions = scopeControlOptions(
      this.display.visibleScopes(),
      (division) => this.profile.displayName(division),
    );
    if (divisions.length === 0) {
      return [];
    }
    const self = this.display.selfUserId();
    const rank = (key: string) => (key === 'share' ? 0 : key === self ? 1 : 2);
    divisions.sort((a, b) => rank(a.key) - rank(b.key) || a.label.localeCompare(b.label, 'ja'));
    return [
      { key: 'all' as ScopeFilterKey, label: 'すべて' },
      ...divisions.map((option) => ({
        key: (option.key === 'share' ? 'share' : option.key === self ? 'mine' : option.key) as ScopeFilterKey,
        label: option.key === self ? this.profile.displayName(self) : option.label,
      })),
    ];
  });
}
