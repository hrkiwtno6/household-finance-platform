import { Component, input, output } from '@angular/core';

export interface SegmentedOption<Key extends string = string> {
  key: Key;
  label: string;
}

@Component({
  selector: 'app-segmented-choice',
  standalone: true,
  template: `
    <div class="segmented" role="group" [attr.aria-label]="label()">
      @for (option of options(); track option.key) {
        <button
          type="button"
          class="segmented__option"
          [class.segmented__option--selected]="option.key === value()"
          [attr.aria-pressed]="option.key === value()"
          [disabled]="disabled()"
          (click)="choose.emit(option.key)"
        >{{ option.label }}</button>
      }
    </div>
  `,
  styles: [`
    :host {
      display: block;
      min-width: 0;
    }

    .segmented {
      display: grid;
      grid-auto-flow: column;
      grid-auto-columns: minmax(0, 1fr);
      gap: var(--choice-field-gap);
      padding: var(--choice-field-padding);
      border-radius: 999px;
      border: 1px solid var(--color-outline);
      background: var(--color-surface);
    }

    .segmented__option {
      box-sizing: border-box;
      min-width: 0;
      min-height: var(--choice-field-height);
      border: 0;
      border-radius: 999px;
      padding: 0 10px;
      background: transparent;
      color: var(--ink-muted);
      font: inherit;
      font-size: var(--choice-field-font-size);
      font-weight: var(--font-weight-semibold);
      line-height: 1.2;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      cursor: pointer;
      transition: background-color 160ms ease, color 160ms ease;
    }

    .segmented__option:hover:not(:disabled) {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-hover-opacity)),
        rgba(var(--color-primary-rgb), var(--state-hover-opacity))
      );
      box-shadow: inset 0 0 0 1px var(--color-primary);
    }

    .segmented__option:active:not(:disabled) {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity)),
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity))
      );
    }

    .segmented__option:disabled {
      cursor: not-allowed;
      opacity: var(--state-disabled-content-opacity);
    }

    .segmented__option:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }

    .segmented__option--selected {
      background-color: var(--color-primary-container);
      background-image: none;
      color: var(--color-on-primary-container);
      border-left: 3px solid var(--color-primary);
    }
  `],
})
export class SegmentedChoiceComponent<Key extends string = string> {
  readonly options = input.required<readonly SegmentedOption<Key>[]>();
  readonly value = input.required<Key>();
  readonly label = input.required<string>();
  readonly disabled = input(false);
  readonly choose = output<Key>();
}
