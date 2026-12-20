import { Component, computed, inject, input, signal, TemplateRef, ViewChild } from '@angular/core';
import type { AdvanceMemberItem } from '../core/api';
import { UserProfileService } from '../core/user-profile.service';
import { formatYen } from './yen';

export const ADVANCE_PART_LABEL = '立替';

@Component({
  selector: 'app-advance-mark',
  standalone: true,
  template: `
    <span class="advance-identity" [attr.title]="title()">
      @if (avatar(); as src) {
        <img class="advance-identity__avatar" [src]="src" alt="" aria-hidden="true" />
      }
      <span class="advance-identity__payer">{{ payerLabel() }}</span>
      <span class="advance-identity__label">立て替え</span>
    </span>
  `,
  styles: [`
    :host {
      display: block;
      max-width: 100%;
      min-width: 0;
    }
    .advance-identity {
      display: grid;
      grid-template-columns: auto minmax(0, 1fr);
      grid-template-rows: auto auto;
      align-items: center;
      justify-items: start;
      column-gap: 0.35rem;
      row-gap: 0.1rem;
      width: 100%;
      max-width: 100%;
      min-width: 0;
      color: var(--ink-strong);
      line-height: 1.3;
      white-space: normal;
      overflow-wrap: anywhere;
    }
    .advance-identity__avatar {
      grid-column: 1;
      grid-row: 1 / 3;
      width: 1.125rem;
      height: 1.125rem;
      flex: none;
      object-fit: contain;
    }
    .advance-identity__payer {
      grid-column: 2;
      grid-row: 1;
      max-width: 100%;
      min-width: 0;
      font-size: 0.875rem;
      font-weight: 600;
      white-space: normal;
      overflow-wrap: anywhere;
    }
    .advance-identity__label {
      grid-column: 2;
      grid-row: 2;
      color: var(--ink-muted);
      font-size: 0.75rem;
    }
  `],
})
export class AdvanceMarkComponent {
  private readonly profile = inject(UserProfileService);

  readonly payer = input.required<string | null>();
  readonly registeredBy = input<string | null>(null);
  readonly members = input<readonly AdvanceMemberItem[] | null>(null);


  constructor() {
    this.profile.ensureLoaded();
  }

  protected readonly payerLabel = computed(() => {
    const payer = this.payer();
    return payer ? this.profile.displayName(payer) : '';
  });

  protected readonly avatar = computed(() => {
    const payer = this.payer();
    return payer ? this.profile.avatarFor(payer) : null;
  });

  protected readonly title = computed(() => {
    const payer = this.payerLabel();
    const registeredBy = this.registeredBy();
    const registrant = registeredBy ? this.profile.displayName(registeredBy) : '';
    if (!registrant || registrant === payer) {
      return `${payer} が立て替え`;
    }
    return `${payer} が立て替え（${registrant} が登録）`;
  });
}

@Component({
  selector: 'app-advance-lines',
  standalone: true,
  template: `
    @if (members()?.length) {
      <button type="button" class="advance-breakdown__toggle"
        [attr.aria-expanded]="open()"
        [attr.aria-label]="'立て替えの内訳を' + (open() ? '閉じる' : '開く')"
        (click)="open.set(!open())">内訳 <span aria-hidden="true">{{ open() ? '⌃' : '⌄' }}</span></button>
    }
    <ng-template #rows>
      @if (open()) {
        @for (line of members(); track line.user_id) {
          @if (list()) {
            <li class="advance-breakdown__member advance-breakdown__list">
              <span class="advance-breakdown__name"><span class="advance-breakdown__role">{{ roleOf(line) }}</span> {{ nameOf(line) }}</span>
              <span class="advance-breakdown__amount figure">{{ signed(line.amount) }}</span>
              <span class="advance-breakdown__spacer" aria-hidden="true"></span>
            </li>
          } @else {
            <tr class="advance-breakdown__member">
              <td [attr.colspan]="leading()" [style.padding]="padding()"></td>
              <td [attr.colspan]="nameColumns()" [style.padding]="padding()">
                <span class="advance-breakdown__name"><span class="advance-breakdown__role">{{ roleOf(line) }}</span> {{ nameOf(line) }}</span>
              </td>
              <td class="advance-breakdown__amount-cell figure" [style.padding]="padding()"><span class="advance-breakdown__amount">{{ signed(line.amount) }}</span></td>
              @if (trailing()) { <td [attr.colspan]="trailing()" [style.padding]="padding()"></td> }
            </tr>
          }
        }
      }
    </ng-template>
  `,
  styles: [`
    :host { display: inline-block; }
    .advance-breakdown__toggle {
      padding: 0.25rem 0.5rem;
      border: 1px solid var(--action-neutral-border);
      border-radius: 999px;
      background: var(--action-neutral-fill);
      color: var(--action-neutral-text);
      font: inherit;
      font-size: 0.75rem;
      white-space: nowrap;
      cursor: pointer;
    }
    .advance-breakdown__toggle:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
    .advance-breakdown__member { background: var(--color-surface-container); color: var(--ink-strong); font-size: 0.8125rem; }
    .advance-breakdown__name { display: block; border-left: 2px solid var(--color-outline-variant); padding-left: 0.6rem; overflow-wrap: anywhere; }
    .advance-breakdown__role { color: var(--ink-muted); font-size: 0.75rem; }
    .advance-breakdown__amount-cell, .advance-breakdown__amount { text-align: right; white-space: nowrap; }
    .advance-breakdown__list { display: grid; grid-template-columns: minmax(0, 1fr) auto 9rem; gap: 12px; padding: 8px; align-items: baseline; }
    @media (max-width: 959px) {
      .advance-breakdown__list { grid-template-columns: minmax(0, 1fr) auto; }
      .advance-breakdown__spacer { display: none; }
    }
  `],
})
export class AdvanceLinesComponent {
  private readonly profile = inject(UserProfileService);
  readonly payer = input.required<string | null>();
  readonly members = input.required<readonly AdvanceMemberItem[] | null>();
  readonly leading = input(4);
  readonly nameColumns = input(3);
  readonly trailing = input(0);
  readonly padding = input('11px 8px');
  readonly list = input(false);
  protected readonly open = signal(false);
  @ViewChild('rows', { static: true }) rows!: TemplateRef<unknown>;

  constructor() { this.profile.ensureLoaded(); }
  protected roleOf(line: AdvanceMemberItem): string {
    return line.user_id === this.payer() ? '立替えた人' : '立替えられた人';
  }

  protected nameOf(line: AdvanceMemberItem): string {
    return this.profile.displayName(line.user_id);
  }

  protected signed(amount: number): string {
    return amount > 0 ? `+${formatYen(amount)}` : formatYen(amount);
  }

}
