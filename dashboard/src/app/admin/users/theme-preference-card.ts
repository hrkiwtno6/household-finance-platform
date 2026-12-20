import { Component, inject } from '@angular/core';
import { ThemePreference, ThemeService } from '../../core/theme.service';

interface Choice {
  readonly value: ThemePreference;
  readonly label: string;
  readonly note: string;
}

@Component({
  selector: 'app-theme-preference-card',
  standalone: true,
  template: `
    <section class="settings-card" data-testid="theme-card">
      <div class="section-head">
        <div>
          <p class="eyebrow">ユーザ管理</p>
          <h2>カラーテーマ</h2>
          <p class="lead">
            画面の配色を選びます。「端末設定」はお使いの端末のライト／ダーク設定に合わせます。
            選んだ内容はこのブラウザに保存され、次に開いたときも同じ配色になります。
          </p>
        </div>
      </div>

      <div class="choices" role="radiogroup" aria-label="カラーテーマ">
        @for (choice of choices; track choice.value) {
          <label
            class="choice"
            data-testid="theme-choice"
            [attr.data-value]="choice.value"
            [class.choice--active]="theme.preference() === choice.value"
          >
            <input
              type="radio"
              name="theme-preference"
              [attr.aria-label]="choice.label"
              [value]="choice.value"
              [checked]="theme.preference() === choice.value"
              (change)="theme.choose(choice.value)"
            />
            <span class="choice-copy">
              <strong aria-hidden="true">{{ choice.label }}</strong>
              <small aria-hidden="true">{{ choice.note }}</small>
            </span>
          </label>
        }
      </div>

      <p class="status" data-testid="theme-resolved">
        いま表示しているのは{{ theme.resolved() === 'dark' ? 'ダーク' : 'ライト' }}です。
      </p>
    </section>
  `,
  styles: [`
    :host {
      display: block;
    }

    .settings-card {
      display: grid;
      gap: 18px;
      border-radius: 28px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
      padding: 24px;
      color: var(--color-on-surface);
    }

    .eyebrow {
      margin: 0 0 8px;
      color: var(--color-on-surface-variant);
      font-size: 0.72rem;
      font-weight: var(--font-weight-semibold);
      letter-spacing: var(--tracking-eyebrow);
    }

    h2, p {
      margin: 0;
    }

    h2 {
      font-size: 1.5rem;
      font-family: var(--font-family-display);
    }

    .lead {
      margin-top: 10px;
      color: var(--color-on-surface-variant);
      font-size: 0.9rem;
      line-height: 1.7;
    }

    .choices {
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
    }

    .choice {
      flex: 1 1 180px;
      display: flex;
      align-items: flex-start;
      gap: 10px;
      text-align: left;
      padding: 14px 16px;
      border-radius: 18px;
      border: 1px solid var(--color-outline);
      border-left-width: 4px;
      border-left-color: transparent;
      background-color: var(--color-surface-container);
      color: var(--color-on-surface);
      cursor: pointer;
    }

    .choice input {
      margin: 2px 0 0;
      accent-color: var(--color-primary);
    }

    .choice-copy {
      display: grid;
      gap: 4px;
    }

    .choice small {
      color: var(--color-on-surface-variant);
      font-size: 0.78rem;
    }

    .choice:hover {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-hover-opacity)),
        rgba(var(--color-primary-rgb), var(--state-hover-opacity))
      );
    }

    .choice:active {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity)),
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity))
      );
    }

    .choice--active {
      background-color: var(--color-primary-container);
      background-image: none;
      color: var(--color-on-primary-container);
      border-left-color: var(--color-primary);
    }

    .choice--active small {
      color: var(--color-on-primary-container);
    }

    .choice:has(input:focus-visible) {
      outline: 2px solid var(--color-focus-ring);
      outline-offset: 2px;
    }

    .status {
      color: var(--color-on-surface-variant);
      font-size: 0.82rem;
    }
  `],
})
export class ThemePreferenceCardComponent {
  protected readonly theme = inject(ThemeService);

  protected readonly choices: readonly Choice[] = [
    { value: 'system', label: '端末設定', note: '端末のライト／ダーク設定に合わせます' },
    { value: 'light', label: 'ライト', note: '明るい配色で固定します' },
    { value: 'dark', label: 'ダーク', note: '暗い配色で固定します' },
  ];
}
