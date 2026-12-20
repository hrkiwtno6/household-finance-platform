import { ChangeDetectionStrategy, Component, ElementRef, computed, input, output, signal, viewChild } from '@angular/core';

import { UiButtonComponent } from '../shared/ui-button';

@Component({
  selector: 'app-nl-reconciliation-picker',
  standalone: true,
  imports: [UiButtonComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="picker">
      <!-- 対応形式と上限は、取り込み方（#541）で変わる。行の追加は、確定版の CSV ではなくタブ区切りの行を受け取る。 -->
      <p class="picker__source" data-testid="nl-reconciliation-source">
        {{ mode() === 'add' ? '対応形式: NL の明細を 1 行ずつ書いたタブ区切りのファイル（7 列）' : '対応形式: NL（三井住友カード プラチナプリファード）の利用明細 CSV' }}
      </p>
      <div class="picker__row">
        <button
          #chooseButton
          type="button"
          [appUiButton]="primary() ? 'primary' : 'secondary'"
          data-testid="nl-reconciliation-choose"
          [disabled]="disabled()"
          (click)="open()"
        >
          ファイルを選択
        </button>
        <p class="picker__accepts" data-testid="nl-reconciliation-accepts">
          {{ mode() === 'add' ? '1,000 行・4MB まで' : 'CSV（1 か月分の利用明細）・4MB まで' }}
        </p>
      </div>
      <input
        #fileInput
        class="picker__input"
        type="file"
        accept=".csv"
        data-testid="nl-reconciliation-file"
        aria-label="明細ファイル（CSV）を選ぶ"
        tabindex="-1"
        [disabled]="disabled()"
        (change)="changed($event)"
      />
      <div
        class="picker__drop"
        role="group"
        aria-label="CSV ファイルのドロップ先"
        data-testid="nl-reconciliation-drop"
        [attr.data-state]="dropState()"
        (dragenter)="entered($event)"
        (dragover)="hovered($event)"
        (dragleave)="left($event)"
        (drop)="dropped($event)"
      >
        {{ disabled() ? '登録の結果が分かるまでは、ファイルを受け付けません' : 'ここに CSV ファイルをドロップ' }}
      </div>
      @if (fileName(); as name) {
        <div class="picker__chosen">
          <!-- 名前は見せるだけで、送らない。 -->
          <p class="picker__name" data-testid="nl-reconciliation-file-name">選んだファイル: {{ name }}</p>
          @if (fileSize(); as size) {
            <span class="picker__size" data-testid="nl-reconciliation-file-size">{{ size }}</span>
          }
        </div>
      }
      @if (dropProblem(); as problem) {
        <p class="picker__error" role="alert" data-testid="nl-reconciliation-drop-error">{{ problem }}</p>
      }
    </div>
  `,
  styles: [`
    :host {
      display: grid;
      min-width: 0;
    }

    .picker {
      display: grid;
      gap: 10px;
      min-width: 0;
    }

    .picker__source,
    .picker__accepts,
    .picker__name {
      margin: 0;
      min-width: 0;
      overflow-wrap: anywhere;
    }

    .picker__source {
      font-weight: var(--font-weight-semibold);
    }

    .picker__row {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px 14px;
      min-width: 0;
    }

    .picker__accepts,
    .picker__size {
      color: var(--ink-muted);
      font-size: 0.84rem;
    }

    .picker__input {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip: rect(0 0 0 0);
      white-space: nowrap;
      border: 0;
    }

    .picker__drop {
      display: flex;
      align-items: center;
      justify-content: center;
      min-height: 84px;
      padding: 12px 16px;
      border: 1px dashed var(--color-outline);
      border-radius: 12px;
      background-color: var(--color-surface);
      color: var(--ink-muted);
      text-align: center;
      overflow-wrap: anywhere;
    }

    .picker__drop[data-state='over'] {
      border-style: solid;
      border-color: var(--color-primary);
      color: var(--text);
    }

    .picker__drop[data-state='disabled'] {
      opacity: var(--state-disabled-content-opacity);
    }

    .picker__chosen {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 4px 12px;
      min-width: 0;
    }

    .picker__error {
      margin: 0;
      color: var(--color-error);
      overflow-wrap: anywhere;
    }

    @media (max-width: 640px) {
      .picker__drop {
        display: none;
      }
    }
  `],
})
export class NlReconciliationPickerComponent {
  readonly disabled = input(false);
  readonly primary = input(false);
  readonly mode = input<'compare' | 'add'>('compare');
  readonly fileName = input<string | null>(null);
  readonly fileSize = input<string | null>(null);
  readonly dropProblem = input<string | null>(null);

  readonly picked = output<File | null>();
  readonly dropping = output<readonly File[]>({ alias: 'dropped' });

  private readonly fileInput = viewChild.required<ElementRef<HTMLInputElement>>('fileInput');
  private readonly chooseButton = viewChild.required('chooseButton', { read: ElementRef });

  private readonly depth = signal(0);
  protected readonly dropState = computed(() => (this.disabled() ? 'disabled' : this.depth() > 0 ? 'over' : 'idle'));

  focusChoose(): void {
    (this.chooseButton().nativeElement as HTMLButtonElement).focus();
  }

  protected open(): void {
    if (this.disabled()) {
      return;
    }
    this.fileInput().nativeElement.click();
  }

  protected changed(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    input.value = '';
    this.picked.emit(file);
  }

  protected entered(event: DragEvent): void {
    if (!carriesFiles(event)) {
      return;
    }
    event.preventDefault();
    this.depth.update((depth) => depth + 1);
  }

  protected hovered(event: DragEvent): void {
    if (!carriesFiles(event)) {
      return;
    }
    event.preventDefault();
    if (event.dataTransfer) {
      event.dataTransfer.dropEffect = this.disabled() ? 'none' : 'copy';
    }
  }

  protected left(event: DragEvent): void {
    if (!carriesFiles(event)) {
      return;
    }
    this.depth.update((depth) => Math.max(0, depth - 1));
  }

  protected dropped(event: DragEvent): void {
    if (!carriesFiles(event)) {
      return;
    }
    event.preventDefault();
    this.depth.set(0);
    this.dropping.emit(Array.from(event.dataTransfer?.files ?? []));
  }
}

export function carriesFiles(event: DragEvent): boolean {
  return Array.from(event.dataTransfer?.types ?? []).includes('Files');
}
