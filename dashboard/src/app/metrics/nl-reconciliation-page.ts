import {
  Component,
  DestroyRef,
  ElementRef,
  HostListener,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import { DashboardService } from '../core/dashboard.service';
import { isSecondPress } from '../shared/second-press';
import { MetricsConditionsService } from './metrics-conditions';
import { leaveNotice, leaveReason, leaveVerdict } from './nl-reconciliation-leave';
import type { LeaveReason, LeaveState } from './nl-reconciliation-leave';
import { NlReconciliationPanelComponent } from './nl-reconciliation-panel';
import type { NlReconciliationApplied } from './nl-reconciliation-panel';

const NOTHING_TO_LOSE: LeaveState = { applying: false, uncertain: false, unsaved: 0 };

@Component({
  selector: 'app-nl-reconciliation-page',
  standalone: true,
  imports: [NlReconciliationPanelComponent, RouterLink],
  template: `
    <main class="nl-import-page" data-testid="nl-import-page">
      <a class="back-link" data-testid="nl-import-back" routerLink="/metrics/daily" [queryParams]="back()">利用明細に戻る</a>
      @if (notice(); as message) {
        <!-- 離れようとして、止められたとき。戻るリンクの隣で言う（押した場所で読めるように）。 -->
        <p #noticeElement class="nl-import-page__notice" role="alert" data-testid="nl-import-leave">{{ message }}</p>
      }
      <app-nl-reconciliation-panel (applied)="reread($event)" />
    </main>
  `,
  styles: [`
    .nl-import-page {
      display: grid;
      gap: 12px;
      min-width: 0;
    }

    .back-link {
      display: inline-flex;
      align-items: center;
      justify-self: start;
      color: var(--muted);
      text-decoration: none;
    }

    .back-link:hover { color: var(--text); }
    .back-link:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }

    .nl-import-page__notice {
      margin: 0;
      padding: 12px 16px;
      border-radius: 10px;
      background: var(--color-surface-container);
      color: var(--danger);
      overflow-wrap: anywhere;
    }
  `],
})
export class NlReconciliationPageComponent {
  private readonly conditions = inject(MetricsConditionsService);
  private readonly dashboard = inject(DashboardService);
  private readonly injector = inject(Injector);
  private readonly panel = viewChild(NlReconciliationPanelComponent);
  private readonly noticeElement = viewChild<ElementRef<HTMLElement>>('noticeElement');

  readonly back = computed(() => this.conditions.linkParams());

  private readonly state = computed<LeaveState>(() => {
    const panel = this.panel();
    if (!panel) {
      return NOTHING_TO_LOSE;
    }
    return {
      applying: panel.applyInFlight(),
      uncertain: panel.applyUncertain(),
      unsaved: panel.leaveCount(),
    };
  });

  private readonly asked = signal<{ reason: LeaveReason; unsaved: number; at: number; last: number } | null>(null);

  readonly notice = computed(() => {
    const asked = this.asked();
    return asked ? leaveNotice(asked.reason, asked.unsaved) : '';
  });

  constructor() {
    const guard = (event: DragEvent) => {
      if (event.defaultPrevented) {
        return;
      }
      const types = Array.from(event.dataTransfer?.types ?? []);
      const carriesLink = types.includes('text/uri-list') && !isEditable(event.target);
      if (!types.includes('Files') && !carriesLink) {
        return;
      }
      event.preventDefault();
      if (event.dataTransfer) {
        event.dataTransfer.dropEffect = 'none';
      }
    };
    window.addEventListener('dragover', guard);
    window.addEventListener('drop', guard);
    inject(DestroyRef).onDestroy(() => {
      window.removeEventListener('dragover', guard);
      window.removeEventListener('drop', guard);
    });

    effect(() => {
      const state = this.state();
      const reason = leaveReason(state);
      untracked(() => {
        const asked = this.asked();
        if (asked && (asked.reason !== reason || asked.unsaved !== state.unsaved)) {
          this.asked.set(null);
        }
      });
    });
  }

  confirmLeave(): boolean {
    const state = this.state();
    const now = performance.now();
    const before = this.asked();
    const told = before && before.reason === leaveReason(state) && before.unsaved === state.unsaved ? before : null;
    const verdict = leaveVerdict(state, told && isSecondPress(told.at, told.last, now) ? told.reason : null);
    if (verdict.ask === null) {
      this.asked.set(null);
      return verdict.leave;
    }
    this.asked.set({ reason: verdict.ask, unsaved: state.unsaved, at: told ? told.at : now, last: now });
    this.bringNoticeIntoView();
    return verdict.leave;
  }

  @HostListener('window:popstate')
  historyRestored(): void {
    if (this.asked() !== null) {
      this.bringNoticeIntoView();
    }
  }

  private bringNoticeIntoView(): void {
    afterNextRender(
      () => this.noticeElement()?.nativeElement.scrollIntoView({ block: 'center' }),
      { injector: this.injector },
    );
  }

  @HostListener('window:beforeunload', ['$event'])
  beforeUnload(event: BeforeUnloadEvent): void {
    if (leaveReason(this.state()) !== null) {
      event.preventDefault();
    }
  }

  reread(event: NlReconciliationApplied): void {
    const month = this.conditions.month();
    if (!event.usageMonths.includes(month)) {
      this.dashboard.refreshDashboardMonths([month]);
    }
  }
}

const TEXT_FIELDS = new Set(['text', 'search', 'url', 'email', 'tel', 'password']);

function isEditable(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) {
    return false;
  }
  const field = target.closest('input, textarea');
  if (field instanceof HTMLTextAreaElement) {
    return !field.disabled && !field.readOnly;
  }
  if (field instanceof HTMLInputElement) {
    return !field.disabled && !field.readOnly && TEXT_FIELDS.has(field.type);
  }
  return target instanceof HTMLElement && target.isContentEditable;
}
