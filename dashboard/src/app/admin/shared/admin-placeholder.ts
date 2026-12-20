import { CommonModule } from '@angular/common';
import { Component, computed, input } from '@angular/core';
import { UI_COPY } from '../../shared/ui-copy';

@Component({
  selector: 'app-admin-placeholder',
  standalone: true,
  imports: [CommonModule],
  template: `
    <section class="placeholder-card">
      <p class="eyebrow">{{ eyebrow() }}</p>
      <h2>{{ title() }}</h2>
      <p>{{ description() }}</p>
    </section>
  `,
  styles: [`
    .placeholder-card {
      border-radius: 28px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
      box-shadow: 0 24px 60px var(--color-shadow);
      padding: 24px;
      color: var(--ink-strong);
    }

    .eyebrow {
      margin: 0 0 8px;
      text-transform: uppercase;
      letter-spacing: var(--tracking-eyebrow);
      font-size: 0.72rem;
      font-weight: var(--font-weight-semibold);
      color: var(--ink-muted);
    }

    h2,
    p {
      margin: 0;
    }

    h2 {
      margin-bottom: 10px;
      font-size: 1.5rem;
      font-family: var(--font-family-display);
      font-weight: var(--font-weight-semibold);
    }

    p:last-child {
      color: var(--ink-muted);
      line-height: 1.7;
    }
  `],
})
export class AdminPlaceholderComponent {
  protected readonly copy = UI_COPY;
  readonly section = input<'categorization' | 'categories'>('categorization');

  protected readonly title = computed(() => {
    return this.section() === 'categories' ? this.copy.categories.title : this.copy.review.title;
  });

  protected readonly eyebrow = computed(() => {
    return this.section() === 'categories' ? this.copy.categories.eyebrow : this.copy.review.eyebrow;
  });

  protected readonly description = computed(() => {
    return this.section() === 'categories' ? this.copy.categories.description : this.copy.review.description;
  });
}
