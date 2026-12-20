import { Component, computed, inject, input, output } from '@angular/core';
import { DashboardScopeKey } from '../core/dashboard-model';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { UserProfileService } from '../core/user-profile.service';
import { scopeControlOptions } from './scope-control';

@Component({
  selector: 'app-scope-select',
  standalone: true,
  template: `
    @if (sides().length > 0) {
    <select
      class="scope-select"
      [class.scope-select--pending]="pending()"
      [attr.aria-label]="label()"
      [disabled]="disabled()"
      (change)="picked($event)"
    >
      @if (value() === null) {
        <option value="" disabled selected>{{ placeholder() }}</option>
      }
      @for (side of sides(); track side.key) {
        <option [value]="side.key" [selected]="side.key === value()">{{ side.label }}</option>
      }
    </select>
    }
  `,
  styles: [`
    :host {
      display: inline-block;
      max-width: 100%;
    }

    .scope-select {
      box-sizing: border-box;
      max-width: min(100%, 14rem);
      min-width: 0;
      border: 1px solid var(--color-outline);
      border-radius: 8px;
      background: var(--color-surface);
      color: inherit;
      padding: 6px 8px;
      font: inherit;
    }

    .scope-select--pending {
      border-color: var(--attention-text);
    }

    .scope-select:disabled {
      opacity: 0.55;
      cursor: not-allowed;
    }

    .scope-select:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }

    @media (max-width: 959px) {
      .scope-select {
        padding: 10px 12px;
      }
    }
  `],
})
export class ScopeSelectComponent {
  private readonly display = inject(GroupDisplaySettingsService);
  private readonly profile = inject(UserProfileService);

  constructor() {
    this.profile.ensureLoaded();
  }

  protected readonly sides = computed<Array<{ key: DashboardScopeKey; label: string }>>(() => (
    scopeControlOptions(
      this.display.writableScopes(),
      (division) => this.profile.displayName(division),
    ).map((option) => (
      option.key === 'share'
        ? { key: 'share' as DashboardScopeKey, label: option.label }
        : { key: 'mine' as DashboardScopeKey, label: `個人（${option.label}）` }
    ))
  ));

  readonly value = input<DashboardScopeKey | null>(null);
  readonly pending = input(false);
  readonly disabled = input(false);
  readonly placeholder = input('—');
  readonly label = input.required<string>();
  readonly choose = output<DashboardScopeKey>();

  protected picked(event: Event): void {
    const select = event.target as HTMLSelectElement;
    const chosen = select.value;
    select.value = this.value() ?? '';
    if (chosen === 'share' || chosen === 'mine') {
      this.choose.emit(chosen);
    }
  }
}
