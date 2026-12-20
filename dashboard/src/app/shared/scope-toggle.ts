import { Component, computed, inject, input } from '@angular/core';
import { RowDivision, ScopeTransactionRow } from '../core/dashboard-model';
import { DashboardService } from '../core/dashboard.service';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { UserProfileService } from '../core/user-profile.service';
import { AdvanceMarkComponent } from './advance-mark';
import { scopeControlOptions } from './scope-control';

type ScopedRow = Pick<
  ScopeTransactionRow,
  'transactionId' | 'scope' | 'apiScope' | 'advanceGroupId' | 'advancePayerUserId' | 'advanceRegisteredBy' | 'advanceMembers' | 'ownerUserId'
>;

interface RowDivisionOption {
  key: RowDivision;
  label: string;
}

@Component({
  selector: 'app-scope-toggle',
  standalone: true,
  imports: [AdvanceMarkComponent],
  template: `
    @if (row().advanceGroupId) {
      <app-advance-mark
        [payer]="row().advancePayerUserId"
        [registeredBy]="row().advanceRegisteredBy"
        [members]="row().advanceMembers"
      />
    } @else if (options().length > 0) {
      <select
        class="row-division"
        [class.row-division--pending]="pending()"
        [attr.aria-label]="label() + ' の利用区分'"
        (change)="stage($any($event.target).value)"
      >
        @if (shown() === null) {
          <option value="" disabled selected>未仕分け</option>
        }
        @for (option of options(); track option.key) {
          <option [value]="option.key" [selected]="shown() === option.key">{{ option.label }}</option>
        }
      </select>
    }
  `,
  styles: [`
    :host {
      display: inline-block;
      max-width: 100%;
    }

    .row-division {
      max-width: 100%;
      min-height: 32px;
      padding: 0 6px;
      border: 1px solid var(--color-outline);
      border-radius: 8px;
      background-color: var(--color-surface);
      color: var(--text);
      font: inherit;
      font-size: 0.82rem;
      cursor: pointer;
    }

    .row-division:hover {
      border-color: var(--color-primary);
    }

    .row-division:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }

    .row-division--pending {
      border-color: var(--color-primary);
      box-shadow: inset 0 0 0 1px var(--color-primary);
    }
  `],
})
export class ScopeToggleComponent {
  private readonly dashboard = inject(DashboardService);
  private readonly display = inject(GroupDisplaySettingsService);
  private readonly profile = inject(UserProfileService);

  constructor() {
    this.profile.ensureLoaded();
  }

  readonly row = input.required<ScopedRow>();
  readonly label = input.required<string>();

  protected readonly pending = computed(() => this.dashboard.hasPendingScopeChange(this.row()));
  protected readonly shown = computed<RowDivision | null>(() => {
    const row = this.row();
    const sorted = row.apiScope !== null || this.pending();
    return sorted ? this.dashboard.getDisplayedScope(row) : null;
  });

  protected readonly options = computed<RowDivisionOption[]>(() => {
    const self = this.display.selfUserId();
    const divisions = scopeControlOptions(this.display.visibleScopes(), (division) => this.profile.displayName(division));
    const rank = (key: string) => (key === 'share' ? 0 : key === self ? 1 : 2);
    return [...divisions]
      .sort((a, b) => rank(a.key) - rank(b.key) || a.label.localeCompare(b.label, 'ja'))
      .map((option) => ({
        key: option.key === self ? 'mine' : option.key,
        label: option.key === self ? this.profile.displayName(self) : option.label,
      }));
  });

  protected stage(next: RowDivision): void {
    const row = this.row();
    this.dashboard.stageTransactionScope(row.transactionId, row.apiScope ? this.dashboard.divisionOf(row) : null, next);
  }
}
