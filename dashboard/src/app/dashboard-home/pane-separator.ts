import { Component, ElementRef, HostListener, inject, input, linkedSignal, output, signal } from '@angular/core';

const STEP = 10;
const SHIFT_STEP = 50;

@Component({
  selector: 'app-pane-separator',
  standalone: true,
  template: `
    <div
      class="pane-separator"
      data-testid="pane-separator"
      role="separator"
      tabindex="0"
      aria-orientation="vertical"
      aria-label="一覧と作業領域の境界"
      [class.pane-separator--dragging]="dragging()"
      [attr.aria-valuenow]="current()"
      [attr.aria-valuemin]="min()"
      [attr.aria-valuemax]="max()"
      (pointerdown)="startDrag($event)"
      (dblclick)="reset.emit()"
      (keydown)="onKeydown($event)"
    ><span class="pane-separator__line" aria-hidden="true"></span></div>
  `,
  styles: [`
    :host {
      display: block;
      height: 100%;
    }

    .pane-separator {
      display: flex;
      justify-content: center;
      width: 12px;
      height: 100%;
      min-height: 120px;
      padding: 0;
      border: 0;
      background: transparent;
      cursor: col-resize;
      touch-action: none;
    }

    .pane-separator__line {
      width: 1px;
      height: 100%;
      background: var(--border);
    }

    .pane-separator:hover,
    .pane-separator--dragging {
      background: var(--accent-soft);
    }

    .pane-separator:hover .pane-separator__line,
    .pane-separator--dragging .pane-separator__line {
      width: 3px;
      background: var(--accent);
    }

    .pane-separator:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }
  `],
})
export class PaneSeparatorComponent {
  private readonly host = inject(ElementRef<HTMLElement>);

  readonly value = input.required<number>();
  readonly min = input.required<number>();
  readonly max = input.required<number>();
  readonly valueChange = output<number>();
  readonly reset = output<void>();

  protected readonly dragging = signal(false);
  protected readonly current = linkedSignal(() => this.value());
  private dragStartX = 0;
  private dragStartValue = 0;

  protected startDrag(event: PointerEvent): void {
    event.preventDefault();
    this.dragStartX = event.clientX;
    this.dragStartValue = this.current();
    this.dragging.set(true);
    this.host.nativeElement.ownerDocument?.defaultView?.addEventListener('pointermove', this.onPointerMove);
    this.host.nativeElement.ownerDocument?.defaultView?.addEventListener('pointerup', this.endDrag);
  }

  private readonly onPointerMove = (event: PointerEvent): void => {
    if (!this.dragging()) {
      return;
    }
    this.emitClamped(this.dragStartValue + (event.clientX - this.dragStartX));
  };

  private readonly endDrag = (): void => {
    this.dragging.set(false);
    const view = this.host.nativeElement.ownerDocument?.defaultView;
    view?.removeEventListener('pointermove', this.onPointerMove);
    view?.removeEventListener('pointerup', this.endDrag);
  };

  @HostListener('window:blur')
  protected onWindowBlur(): void {
    if (this.dragging()) {
      this.endDrag();
    }
  }

  protected onKeydown(event: KeyboardEvent): void {
    const direction = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0;
    if (direction === 0) {
      return;
    }
    event.preventDefault();
    this.emitClamped(this.current() + direction * (event.shiftKey ? SHIFT_STEP : STEP));
  }

  private emitClamped(next: number): void {
    const clamped = Math.round(Math.min(this.max(), Math.max(this.min(), next)));
    if (clamped !== this.current()) {
      this.current.set(clamped);
      this.valueChange.emit(clamped);
    }
  }
}
