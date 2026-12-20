import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { ImportStep } from './nl-reconciliation-intake';

const STEPS: readonly { key: ImportStep; label: string }[] = [
  { key: 'choose', label: 'ファイル選択' },
  { key: 'review', label: '内容を確認' },
  { key: 'register', label: '登録' },
];

@Component({
  selector: 'app-nl-reconciliation-steps',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <ol class="steps" data-testid="nl-reconciliation-steps" aria-label="取込の進み">
      @for (item of items(); track item.key) {
        <li class="steps__item" [attr.data-state]="item.state" [attr.aria-current]="item.state === 'current' ? 'step' : null">
          <span class="steps__number" aria-hidden="true">{{ $index + 1 }}</span>
          <span class="steps__label">{{ item.label }}</span>
        </li>
      }
    </ol>
  `,
  styles: [`
    :host {
      display: block;
      min-width: 0;
    }

    .steps {
      display: flex;
      flex-wrap: wrap;
      gap: 6px 16px;
      margin: 0;
      padding: 0;
      list-style: none;
    }

    .steps__item {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      min-width: 0;
      color: var(--ink-muted);
      font-size: 0.84rem;
    }

    .steps__number {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 22px;
      height: 22px;
      border: 1px solid var(--color-outline-variant);
      border-radius: 999px;
      font-size: 0.76rem;
      font-weight: var(--font-weight-semibold);
    }

    .steps__item[data-state='current'] {
      color: var(--text);
      font-weight: var(--font-weight-semibold);
    }

    .steps__item[data-state='current'] .steps__number {
      border-color: var(--color-primary);
      background-color: var(--color-primary);
      color: var(--color-on-primary);
    }

    .steps__item[data-state='done'] .steps__number {
      border-color: var(--color-primary);
      color: var(--color-primary);
    }
  `],
})
export class NlReconciliationStepsComponent {
  readonly step = input.required<ImportStep>();

  protected readonly items = computed(() => {
    const current = STEPS.findIndex((item) => item.key === this.step());
    return STEPS.map((item, index) => ({
      ...item,
      state: index < current ? 'done' : index === current ? 'current' : 'upcoming',
    }));
  });
}
