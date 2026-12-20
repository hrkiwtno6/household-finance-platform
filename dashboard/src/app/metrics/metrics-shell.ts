import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  HostListener,
  Injector,
  OnDestroy,
  afterNextRender,
  computed,
  effect,
  inject,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter, map, startWith } from 'rxjs';

import { DashboardService } from '../core/dashboard.service';
import { ScopeFilterComponent } from '../shared/scope-filter';
import { isSecondPress } from '../shared/second-press';
import { UI_COPY } from '../shared/ui-copy';
import { MetricsConditionsService, monthLabel } from './metrics-conditions';
import { LedgerUnsaved, hasLedgerUnsaved, ledgerLeaveNotice, ledgerUnsaved, sameLedgerUnsaved } from './metrics-leave';
import { MetricsUnsavedWork } from './metrics-unsaved-work';

@Component({
  selector: 'app-metrics-shell',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [CommonModule, FormsModule, RouterLink, RouterLinkActive, RouterOutlet, ScopeFilterComponent],
  providers: [MetricsUnsavedWork],
  template: `
    <main class="detail-shell metrics-shell" [class.metrics-shell--entry-screen]="entryScreen()">
      <a class="back-link" routerLink="/">{{ copy.nav.backToOverview }}</a>

      @if (leaveNotice(); as message) {
        <!-- 利用分析から出ようとして、止められたとき。未保存の仕分けは、出ると捨てられる。 -->
        <p #leaveNoticeElement class="leave-notice" role="alert" data-testid="metrics-leave-notice">{{ message }}</p>
      }

      @if (dashboard.error(); as loadError) {
        <p class="load-error" role="alert">{{ loadError }}</p>
      }

      @if (conditions.memberSettingsFailed()) {
        <!-- メンバーを指す URL は、世帯の表示設定が無いと誰の明細か分からない。自分の明細には落とさない（#493）。 -->
        <p class="load-error" role="alert" data-testid="metrics-settings-error">表示設定の取得に失敗しました。メンバーの明細を表示できません。</p>
      }

      <header class="metrics-head">
        <div>
          <h1>利用分析</h1>
          <p class="metrics-lede">今月は普段より使っているか、使っていないかを確認できます。</p>
        </div>
      </header>

      <div class="metrics-controls">
        <nav
          class="metrics-tabs"
          role="tablist"
          aria-label="利用分析のサブ画面"
          (keydown)="onTabKeydown($event)"
        >
          @for (tab of tabs; track tab.path) {
            <a
              class="metrics-tab"
              role="tab"
              [id]="'metrics-tab-' + tab.path"
              [attr.aria-controls]="'metrics-panel'"
              [routerLink]="['/metrics', tab.path]"
              [queryParams]="tabParams(tab.path)"
              routerLinkActive="active"
              #active="routerLinkActive"
              [routerLinkActiveOptions]="tabMatch"
              [attr.aria-selected]="active.isActive"
              [attr.aria-current]="active.isActive ? 'page' : null"
              [attr.tabindex]="active.isActive ? 0 : -1"
            >{{ tab.label }}</a>
          }
        </nav>

        <div class="metrics-conditions">
          <div class="month-stepper">
            <button type="button" class="month-step" (click)="conditions.stepMonth(-1)" aria-label="前の月">‹</button>
            <!-- The month itself is the control: the select sits over the
                 label so the reader picks the month by clicking the month,
                 rather than a second widget beside it. -->
            <span class="month-picker">
              <span class="month-current" aria-hidden="true">{{ monthText() }}</span>
              <span class="month-caret" aria-hidden="true">▾</span>
              <select
                class="month-select"
                aria-label="対象月を選択"
                [ngModel]="conditions.month()"
                (ngModelChange)="conditions.selectMonth($event)"
              >
                @for (option of conditions.monthOptions(); track option) {
                  <option [value]="option">{{ label(option) }}</option>
                }
              </select>
            </span>
            <button
              type="button"
              class="month-step"
              (click)="conditions.stepMonth(1)"
              [disabled]="!conditions.canStepForward()"
              aria-label="次の月"
            >›</button>
          </div>

          <!-- サマリーでは凡例そのものが系列の操作子なので、ここには出さない
               (#262 ラウンド3)。残る2タブにはグラフの凡例が無く、ここが表示対象
               を選ぶ唯一の場所なので残す。そちらは「どの行を並べるか」なので
               #181 以来の単一選択のまま -- 系列のチェックボックスを持ち込むと、
               既定の全チェックから 自分 を押すと個人だけが消える、という絞り込み
               とは逆の操作になる。 -->
          @if (activeTab() !== 'summary') {
            <app-scope-filter
              label="表示対象"
              [value]="conditions.viewedMemberId() ?? conditions.displayScope()"
              (valueChange)="conditions.patch({ scope: $event })"
            />
          }
        </div>
      </div>

      <div
        id="metrics-panel"
        role="tabpanel"
        [attr.aria-labelledby]="'metrics-tab-' + activeTab()"
        tabindex="0"
      >
        <router-outlet />
      </div>
    </main>
  `,
  styles: [`
    :host {
      display: block;
      min-height: 100vh;
      background:
        var(--color-background);
      color: var(--text);
    }
    .detail-shell {
      max-width: 3000px;
      margin: 0 auto;
      padding: 28px 20px 48px;
    }
    .load-error,
    .leave-notice {
      margin: 0 0 16px;
      padding: 12px 16px;
      border-radius: 10px;
      background: var(--color-surface-container);
      color: var(--danger);
    }
    .back-link {
      display: inline-flex;
      align-items: center;
      margin-bottom: 16px;
      color: var(--muted);
      text-decoration: none;
    }
    .back-link:hover { color: var(--text); }
    .back-link:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
    .metrics-head {
      display: flex;
      flex-wrap: wrap;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 18px;
    }
    .metrics-head h1 { margin: 0; font-size: clamp(1.9rem, 4vw, 2.6rem); }
    .metrics-lede { margin: 6px 0 0; color: var(--muted); }
    .metrics-controls {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      margin-bottom: 20px;
    }
    .metrics-tabs { display: flex; gap: 4px; }
    .metrics-tab {
      padding: 10px 18px;
      border-bottom: 2px solid transparent;
      color: var(--muted);
      text-decoration: none;
      font-weight: var(--font-weight-medium);
    }
    .metrics-tab.active {
      background-color: var(--color-primary-container);
      background-image: none;
      color: var(--color-on-primary-container);
      border-top: 3px solid var(--color-primary);
      border-bottom-color: var(--color-primary);
    }

    .metrics-tab:hover {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-hover-opacity)),
        rgba(var(--color-primary-rgb), var(--state-hover-opacity))
      );
    }

    .metrics-tab:active {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity)),
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity))
      );
    }

    .metrics-tab:disabled {
      cursor: not-allowed;
      opacity: var(--state-disabled-content-opacity);
    }
    .metrics-tab:hover { color: var(--text); border-bottom-color: var(--control-hover-border); }
    .metrics-tab:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
    #metrics-panel:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 4px; }
    .metrics-conditions { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
    .month-stepper {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 2px 6px;
    }
    .month-step {
      min-width: 32px;
      min-height: 32px;
      border: none;
      background: none;
      color: var(--text);
      font-size: 1.1rem;
      cursor: pointer;
      border-radius: 999px;
    }
    .month-step:hover:not(:disabled) {
      background: var(--control-hover-surface);
      box-shadow: inset 0 0 0 1px var(--control-hover-border);
    }
    .month-picker {
      position: relative;
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 0 6px;
      border-radius: 999px;
    }
    .month-picker:hover {
      background: var(--control-hover-surface);
      box-shadow: inset 0 0 0 1px var(--control-hover-border);
    }
    .month-picker:focus-within { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
    .month-current { min-width: 8.5em; text-align: center; font-variant-numeric: tabular-nums; }
    .month-caret { color: var(--muted); font-size: 0.75rem; }
    .month-select {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      opacity: 0;
      cursor: pointer;
      border: none;
    }
    .month-step:disabled { opacity: 0.35; cursor: default; }
    .month-step:disabled:hover { background: none; }
    .month-step:focus-visible {
      outline: 2px solid var(--focus-ring);
      outline-offset: 2px;
    }
    @media (max-width: 1179px) {
      .metrics-shell--entry-screen > .back-link,
      .metrics-shell--entry-screen > .metrics-head,
      .metrics-shell--entry-screen > .metrics-controls {
        display: none;
      }
    }

    @media (max-width: 720px) {
      .metrics-controls { flex-direction: column; align-items: stretch; }
      .metrics-tabs { overflow-x: auto; }
      .metrics-tab { flex: 1 0 auto; text-align: center; }
    }
  `],
})
export class MetricsShellComponent implements OnDestroy {
  protected readonly copy = UI_COPY;
  protected readonly conditions = inject(MetricsConditionsService);
  protected readonly dashboard = inject(DashboardService);
  private readonly router = inject(Router);

  protected readonly tabMatch = {
    paths: 'subset',
    queryParams: 'ignored',
    fragment: 'ignored',
    matrixParams: 'ignored',
  } as const;

  protected readonly tabs = [
    { path: 'summary', label: 'サマリー' },
    { path: 'factors', label: '増減要因' },
    { path: 'daily', label: '日別・明細' },
  ];

  protected readonly monthText = computed(() => monthLabel(this.conditions.month()));

  private readonly injector = inject(Injector);
  private readonly leaveNoticeElement = viewChild<ElementRef<HTMLElement>>('leaveNoticeElement');
  private readonly work = inject(MetricsUnsavedWork);
  private readonly unsaved = computed(() => ledgerUnsaved(
    this.dashboard.stagedScopeTransactionIds(),
    this.work.editedRowIds(),
    this.work.typedEntry(),
    this.work.receipt(),
    this.work.writing(),
  ));
  private readonly leaveAsked = signal<{ unsaved: LedgerUnsaved; at: number; last: number } | null>(null);
  protected readonly leaveNotice = computed(() => {
    const asked = this.leaveAsked();
    return asked === null ? '' : ledgerLeaveNotice(asked.unsaved);
  });
  private readonly forgetLeaveAsked = effect(() => {
    const unsaved = this.unsaved();
    untracked(() => {
      const asked = this.leaveAsked();
      if (asked !== null && !sameLedgerUnsaved(asked.unsaved, unsaved)) {
        this.leaveAsked.set(null);
      }
    });
  });
  protected readonly label = monthLabel;

  private readonly currentUrl = toSignal(
    this.router.events.pipe(
      filter((event): event is NavigationEnd => event instanceof NavigationEnd),
      map((event) => event.urlAfterRedirects),
      startWith(this.router.url),
    ),
    { initialValue: this.router.url },
  );

  protected tabParams(path: string): Record<string, string> {
    const params = this.conditions.linkParams();
    if (path === 'summary' && this.conditions.viewedMemberId() !== null) {
      delete params['scope'];
    }
    return params;
  }

  protected readonly activeTab = computed(() => {
    const segments = this.currentUrl().split('?')[0].split('/').filter(Boolean);
    const segment = segments[segments.indexOf('metrics') + 1];
    return this.tabs.some((tab) => tab.path === segment) ? segment! : 'summary';
  });

  protected readonly entryScreen = computed(() => {
    this.currentUrl();
    let route = this.router.routerState.snapshot.root;
    while (route.firstChild) {
      route = route.firstChild;
    }
    return route.data['entryScreen'] === true;
  });

  protected onTabKeydown(event: KeyboardEvent): void {
    const step = { ArrowRight: 1, ArrowLeft: -1, Home: 'first', End: 'last' }[event.key];
    if (step === undefined) {
      return;
    }
    event.preventDefault();
    const links = Array.from(
      (event.currentTarget as HTMLElement).querySelectorAll<HTMLAnchorElement>('[role="tab"]'),
    );
    if (links.length === 0) {
      return;
    }
    const pressed = links.findIndex((link) => link.contains(event.target as Node));
    const current =
      pressed >= 0 ? pressed : links.findIndex((link) => link.getAttribute('aria-selected') === 'true');
    const next =
      step === 'first' ? 0
      : step === 'last' ? links.length - 1
      : (Math.max(current, 0) + (step as number) + links.length) % links.length;
    links[next].focus();
    links[next].click();
  }

  confirmLeave(): boolean {
    const unsaved = this.unsaved();
    if (!hasLedgerUnsaved(unsaved)) {
      this.leaveAsked.set(null);
      return true;
    }
    const now = performance.now();
    const before = this.leaveAsked();
    const told = before !== null && sameLedgerUnsaved(before.unsaved, unsaved) ? before : null;
    if (told !== null && isSecondPress(told.at, told.last, now)) {
      this.leaveAsked.set(null);
      return true;
    }
    this.leaveAsked.set({ unsaved, at: told !== null ? told.at : now, last: now });
    this.bringLeaveNoticeIntoView();
    return false;
  }

  @HostListener('window:beforeunload', ['$event'])
  protected beforeUnload(event: BeforeUnloadEvent): void {
    if (hasLedgerUnsaved(this.unsaved())) {
      event.preventDefault();
    }
  }

  @HostListener('window:popstate')
  protected historyRestored(): void {
    if (this.leaveAsked() !== null) {
      this.bringLeaveNoticeIntoView();
    }
  }

  private bringLeaveNoticeIntoView(): void {
    afterNextRender(
      () => this.leaveNoticeElement()?.nativeElement.scrollIntoView({ block: 'center' }),
      { injector: this.injector },
    );
  }

  ngOnDestroy(): void {
    this.dashboard.discardPendingScopeChanges();
  }
}
