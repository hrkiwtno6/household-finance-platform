import { Component, input } from '@angular/core';

export type UiButtonVariant = 'primary' | 'secondary';

@Component({
  selector: 'button[appUiButton], a[appUiButton]',
  standalone: true,
  host: {
    class: 'ui-button',
    '[class.ui-button--primary]': "variant() === 'primary'",
  },
  template: '<ng-content />',
  styles: [`
    :host {
      box-sizing: border-box;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      min-width: 0;
      min-height: 44px;
      padding: 9px 16px;
      border: 1px solid var(--color-outline);
      border-radius: 999px;
      background-color: var(--color-surface);
      color: var(--text);
      font: inherit;
      font-size: 0.84rem;
      font-weight: var(--font-weight-semibold);
      line-height: 1.2;
      text-decoration: none;
      white-space: nowrap;
      cursor: pointer;
    }

    :host(:hover:not(:disabled)) {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-hover-opacity)),
        rgba(var(--color-primary-rgb), var(--state-hover-opacity))
      );
      box-shadow: inset 0 0 0 1px var(--control-hover-border);
    }

    :host(:active:not(:disabled)) {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity)),
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity))
      );
    }

    :host(:disabled) {
      cursor: not-allowed;
      opacity: var(--state-disabled-content-opacity);
    }

    :host(:focus-visible) {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }

    :host(.ui-button--primary) {
      border-color: var(--color-primary);
      background-color: var(--color-primary);
      color: var(--color-on-primary);
    }

    :host(.ui-button--primary:hover:not(:disabled)) {
      background-image: none;
      box-shadow: 0 0 0 3px rgba(var(--color-primary-rgb), var(--state-hover-opacity));
    }

    :host(.ui-button--primary:active:not(:disabled)) {
      background-image: none;
      box-shadow: 0 0 0 3px rgba(var(--color-primary-rgb), var(--state-pressed-opacity));
    }
  `],
})
export class UiButtonComponent {
  readonly variant = input<UiButtonVariant, UiButtonVariant | ''>('secondary', {
    alias: 'appUiButton',
    transform: (value) => value || 'secondary',
  });
}
