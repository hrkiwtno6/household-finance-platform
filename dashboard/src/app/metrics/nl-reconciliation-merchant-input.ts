import { Component, ElementRef, afterNextRender, effect, input, output, viewChild } from '@angular/core';

@Component({
  selector: 'app-nl-reconciliation-merchant-input',
  standalone: true,
  template: `
    <input
      #field
      type="text"
      class="merchant-input__field"
      autocomplete="off"
      autocapitalize="off"
      autocorrect="off"
      spellcheck="false"
      maxlength="202"
      [attr.aria-label]="label()"
      [attr.aria-invalid]="problem() ? 'true' : null"
      [disabled]="disabled()"
      (input)="typed.emit(field.value)"
    />
    <span class="merchant-input__actions">
      <button
        type="button"
        data-testid="nl-reconciliation-merchant-commit"
        [disabled]="disabled()"
        (click)="commit.emit(field.value)"
      >
        決定
      </button>
      <button type="button" data-testid="nl-reconciliation-merchant-cancel" (click)="cancel.emit()">やめる</button>
    </span>
    @if (problem(); as message) {
      <span class="merchant-input__error" role="alert" data-testid="nl-reconciliation-merchant-error">{{ message }}</span>
    }
  `,
  styles: [`
    :host {
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 0.25rem;
      min-width: 0;
      margin-top: 0.25rem;
    }

    .merchant-input__field {
      box-sizing: border-box;
      width: 100%;
      min-width: 0;
      border: 1px solid var(--color-outline);
      border-radius: 8px;
      background: var(--color-surface);
      color: inherit;
      padding: 6px 8px;
      font: inherit;
    }

    .merchant-input__field:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }

    .merchant-input__field:disabled {
      opacity: 0.55;
      cursor: not-allowed;
    }

    .merchant-input__actions {
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
    }

    .merchant-input__error {
      color: var(--attention-text);
      font-size: 0.75rem;
      overflow-wrap: anywhere;
    }

    @media (max-width: 959px) {
      .merchant-input__field {
        padding: 10px 12px;
      }
    }
  `],
})
export class NlReconciliationMerchantInputComponent {
  readonly label = input.required<string>();
  readonly text = input.required<string>();
  readonly problem = input('');
  readonly disabled = input(false);
  readonly focused = input(false);

  readonly typed = output<string>();
  readonly commit = output<string>();
  readonly cancel = output<void>();
  readonly focusTaken = output<void>();

  private readonly field = viewChild.required<ElementRef<HTMLInputElement>>('field');

  constructor() {
    effect(() => {
      const text = this.text();
      const element = this.field().nativeElement;
      if (element.ownerDocument.activeElement !== element && element.value !== text) {
        element.value = text;
      }
    });
    afterNextRender(() => {
      if (this.focused()) {
        this.field().nativeElement.focus();
        this.focusTaken.emit();
      }
    });
  }
}
