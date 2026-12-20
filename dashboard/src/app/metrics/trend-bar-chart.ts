import { ChangeDetectionStrategy, Component, computed, inject, input, linkedSignal, output } from '@angular/core';
import { DashboardScopeKey, TrendPoint } from '../core/dashboard-model';
import { ledgerScopeOf, GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { trendTotalFor } from '../shared/scope-amounts';
import { UI_COPY } from '../shared/ui-copy';
import { formatAxisYen, formatYen } from '../shared/yen';

export interface TrendSelection {
  key: string;
  scope: DashboardScopeKey;
}

interface BarView {
  scope: DashboardScopeKey | 'unsorted';
  amount: number;
  ratio: number;
  active: boolean;
  ariaLabel: string;
  amountLabel: string;
}

interface MonthView {
  key: string;
  label: string;
  shortLabel: string;
  bars: BarView[];
}

interface AxisTick {
  ratio: number;
  label: string;
}

const AXIS_DIVISIONS = 4;
const AXIS_RATIOS = [1, 0.75, 0.5, 0.25, 0];

@Component({
  selector: 'app-trend-bar-chart',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="trend-window-controls" aria-label="月別推移の表示期間">
      <button
        type="button"
        class="trend-window-button"
        aria-label="前の月を表示"
        [disabled]="!canMoveOlder()"
        (click)="moveWindow(-1)"
      >
        ◀
      </button>
      <span class="trend-window-label">{{ windowLabel() }}</span>
      <button
        type="button"
        class="trend-window-button"
        aria-label="次の月を表示"
        [disabled]="!canMoveNewer()"
        (click)="moveWindow(1)"
      >
        ▶
      </button>
    </div>
    <div class="trend-chart" [style.--trend-months]="months().length">
      <div class="trend-axis" aria-hidden="true">
        @for (tick of axisTicks(); track tick.ratio) {
          <span [style.--tick]="tick.ratio">{{ tick.label }}</span>
        }
      </div>
      <div class="trend-plot">
        @for (month of months(); track $index) {
          <div class="month-group" [attr.data-month-key]="month.key">
            <div class="bars">
              @for (bar of month.bars; track bar.scope) {
                <button
                  type="button"
                  class="bar-button"
                  [class.bar-button--share]="bar.scope === 'share'"
                  [class.bar-button--mine]="bar.scope === 'mine'"
                  [class.bar-button--unsorted]="bar.scope === 'unsorted'"
                  [disabled]="bar.scope === 'unsorted'"
                  [class.bar-button--active-share]="bar.active && bar.scope === 'share'"
                  [class.bar-button--active-mine]="bar.active && bar.scope === 'mine'"
                  [style.--ratio]="bar.ratio"
                  [attr.aria-pressed]="bar.active"
                  [attr.aria-label]="bar.ariaLabel"
                  (click)="select(month.key, bar.scope)"
                >
                  <span
                    class="bar"
                    [class.share-bar]="bar.scope === 'share'"
                    [class.mine-bar]="bar.scope === 'mine'"
                    [class.unsorted-bar]="bar.scope === 'unsorted'"
                    [class.bar--empty]="bar.amount <= 0"
                  ></span>
                  <span class="bar-value">{{ bar.amountLabel }}</span>
                </button>
              }
            </div>
            <span class="month">
              <span class="month-label--full">{{ month.label }}</span>
              <span class="month-label--short">{{ month.shortLabel }}</span>
            </span>
          </div>
        }
      </div>
    </div>
  `,
  styles: [`
    :host {
      display: grid;
      gap: 16px;
    }

    .trend-window-controls {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 12px;
      justify-self: center;
      padding: 6px;
      border-radius: 999px;
      border: 1px solid var(--color-outline);
      background: var(--color-surface);
    }

    .trend-window-button {
      width: 38px;
      height: 38px;
      display: inline-grid;
      place-items: center;
      border: 1px solid var(--nav-neutral-border);
      border-radius: 999px;
      background: var(--color-surface);
      color: var(--action-neutral-text);
      font-size: 0.88rem;
      font-weight: var(--font-weight-semibold);
      cursor: pointer;
      transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease, transform 150ms ease;
    }

    .trend-window-button:hover:not(:disabled),
    .trend-window-button:focus-visible:not(:disabled) {
      transform: translateY(-1px);
      background: var(--color-primary);
      border-color: var(--color-primary);
      color: var(--color-on-primary);
    }

    .trend-window-button:disabled {
      cursor: not-allowed;
      opacity: 0.42;
    }

    .trend-window-label {
      min-width: 13rem;
      text-align: center;
      color: var(--text);
      font-size: 0.86rem;
      font-weight: var(--font-weight-semibold);
      font-variant-numeric: tabular-nums lining-nums;
    }

    .trend-chart {
      --plot-height: 220px;
      --month-gap: 10px;
      --bar-gap: 6px;
      display: grid;
      grid-template-columns: auto minmax(0, 1fr);
      align-items: start;
      column-gap: 12px;
      padding: 28px 16px 12px;
      border-radius: 22px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
    }

    .trend-axis {
      position: relative;
      height: var(--plot-height);
      width: 3.4rem;
      color: var(--ink-muted);
      font-size: 0.72rem;
      font-family: var(--font-family-data);
      font-variant-numeric: tabular-nums lining-nums;
    }

    .trend-axis span {
      position: absolute;
      right: 0;
      bottom: calc(var(--tick) * 100%);
      transform: translateY(50%);
      line-height: 1;
      white-space: nowrap;
    }

    .trend-plot {
      position: relative;
      display: grid;
      grid-template-columns: repeat(var(--trend-months, 6), minmax(0, 1fr));
      gap: var(--month-gap);
    }

    .trend-plot::before {
      content: '';
      position: absolute;
      inset: 0 0 auto 0;
      height: var(--plot-height);
      background: repeating-linear-gradient(
        to top,
        var(--color-outline-variant) 0 1px,
        transparent 1px 25%
      );
      pointer-events: none;
    }

    .month-group {
      display: grid;
      grid-template-rows: var(--plot-height) auto;
      gap: 10px;
      justify-items: center;
      min-width: 0;
    }

    .bars {
      position: relative;
      width: 100%;
      height: var(--plot-height);
      display: flex;
      align-items: flex-end;
      justify-content: center;
      gap: var(--bar-gap);
    }

    .bar-button {
      position: relative;
      width: calc(50% - var(--bar-gap) / 2);
      height: 100%;
      display: flex;
      align-items: flex-end;
      padding: 0;
      border: 0;
      background: transparent;
      border-radius: 18px;
      cursor: pointer;
      outline: 1px solid transparent;
      transition: transform 140ms ease, box-shadow 140ms ease, background-color 140ms ease, outline-color 140ms ease;
    }

    .bar-button:hover {
      transform: translateY(-2px);
    }

    .bar-button--active-share {
      background: var(--color-shared-container);
      box-shadow: inset 3px 0 0 var(--color-shared);
    }

    .bar-button--active-mine {
      background: var(--color-personal-a-container);
      box-shadow: inset 3px 0 0 var(--color-personal-a);
    }

    .bar-button--share:hover,
    .bar-button--share:focus-visible {
      outline-color: var(--color-shared);
    }

    .bar-button--mine:hover,
    .bar-button--mine:focus-visible {
      outline-color: var(--color-personal-a);
    }

    .bar-button:focus-visible {
      border-color: var(--action-neutral-border);
      box-shadow: 0 0 0 4px var(--action-neutral-focus);
    }

    .bar {
      width: 100%;
      height: calc(var(--plot-height) * var(--ratio, 0));
      min-height: 6px;
      border-radius: 18px 18px 10px 10px;
      transition: height 300ms ease;
    }

    .bar--empty {
      min-height: 0;
    }

    .share-bar {
      background: linear-gradient(
        180deg,
        rgba(var(--scope-shared-rgb), 1) 0%,
        rgba(var(--scope-shared-rgb), 0.72) 100%
      );
    }

    .mine-bar {
      background: linear-gradient(
        180deg,
        rgba(var(--scope-personal-rgb), 1) 0%,
        rgba(var(--scope-personal-rgb), 0.72) 100%
      );
    }

    .unsorted-bar {
      background: var(--color-on-surface-variant);
    }

    .bar-button--unsorted {
      cursor: default;
    }

    .bar-value {
      position: absolute;
      left: 50%;
      bottom: calc(var(--plot-height) * var(--ratio, 0) + 8px);
      transform: translateX(-50%);
      padding: 4px 8px;
      border-radius: 10px;
      border: 1px solid var(--color-outline);
      background: var(--color-surface);
      color: var(--text);
      font-size: 0.74rem;
      font-family: var(--font-family-data);
      font-variant-numeric: tabular-nums lining-nums;
      white-space: nowrap;
      pointer-events: none;
      visibility: hidden;
      z-index: 2;
    }

    .bar-button:hover .bar-value,
    .bar-button:focus-visible .bar-value,
    .bar-button[aria-pressed='true'] .bar-value {
      visibility: visible;
    }

    .month-group:first-child .bar-value {
      left: 0;
      transform: none;
    }

    .month-group:last-child .bar-value {
      left: auto;
      right: 0;
      transform: none;
    }

    .month {
      font-size: 0.76rem;
      color: var(--ink-muted);
      white-space: nowrap;
      text-align: center;
    }

    .month-label--short {
      display: none;
    }

    @media (max-width: 640px) {
      .trend-chart {
        --month-gap: 6px;
        --bar-gap: 4px;
        padding-inline: 8px;
        column-gap: 8px;
      }

      .trend-axis {
        width: 3rem;
      }

      .month-label--full {
        display: none;
      }

      .month-label--short {
        display: inline;
      }
    }
  `],
})
export class TrendBarChartComponent {
  private readonly display = inject(GroupDisplaySettingsService);

  private readonly barScopes = computed<DashboardScopeKey[]>(() => (
    this.display.ownLedgerDivisions().map(ledgerScopeOf)
  ));

  readonly rows = input.required<TrendPoint[]>();
  readonly selectedKey = input('');
  readonly selectedScope = input<DashboardScopeKey>('share');
  readonly windowSize = input(6);
  readonly selectionChange = output<TrendSelection>();

  protected readonly copy = UI_COPY;

  private readonly latestStart = computed(() => Math.max(this.rows().length - this.windowSize(), 0));

  protected readonly windowStart = linkedSignal<number, number>({
    source: this.latestStart,
    computation: (latest, previous) => (previous === undefined ? latest : Math.min(previous.value, latest)),
  });

  protected readonly canMoveOlder = computed(() => this.windowStart() > 0);
  protected readonly canMoveNewer = computed(() => this.windowStart() < this.latestStart());

  private readonly visibleRows = computed(() => {
    const start = this.windowStart();
    return this.rows().slice(start, start + this.windowSize());
  });

  private readonly axisMax = computed(() => {
    const scopes = this.barScopes();
    const max = Math.max(0, ...this.visibleRows().flatMap(
      (row) => scopes.map((scope) => trendTotalFor(row, scope)),
    ));
    return niceStep(max / AXIS_DIVISIONS) * AXIS_DIVISIONS;
  });

  protected readonly axisTicks = computed<AxisTick[]>(() => {
    const axisMax = this.axisMax();
    return AXIS_RATIOS.map((ratio) => ({ ratio, label: formatAxisYen(axisMax * ratio) }));
  });

  protected readonly months = computed<MonthView[]>(() => {
    const axisMax = this.axisMax();
    const selectedKey = this.selectedKey();
    const selectedScope = this.selectedScope();
    return this.visibleRows().map((row) => ({
      key: row.key,
      label: row.label,
      shortLabel: shortMonthLabel(row.key),
      bars: [
        ...this.barScopes().map((scope) => this.bar(
          row,
          scope,
          trendTotalFor(row, scope),
          axisMax,
          selectedKey === row.key && selectedScope === scope,
        )),
        ...(row.unsortedTotal ? [this.bar(row, 'unsorted', trendTotalFor(row, 'unsorted'), axisMax, false)] : []),
      ],
    }));
  });

  protected readonly windowLabel = computed(() => {
    const rows = this.visibleRows();
    if (rows.length === 0) {
      return '';
    }
    return `${rows[0].label} - ${rows[rows.length - 1].label}`;
  });

  protected moveWindow(step: -1 | 1): void {
    this.windowStart.update((start) => Math.min(Math.max(start + step, 0), this.latestStart()));
  }

  protected select(key: string, scope: DashboardScopeKey | 'unsorted'): void {
    if (scope === 'unsorted') return;
    this.selectionChange.emit({ key, scope });
  }

  private bar(
    row: TrendPoint,
    scope: DashboardScopeKey | 'unsorted',
    amount: number,
    axisMax: number,
    active: boolean,
  ): BarView {
    const scopeLabel =
      scope === 'unsorted' ? '未仕分け' : scope === 'share' ? this.copy.nav.shared : this.copy.nav.personal;
    const amountLabel = formatYen(amount);
    return {
      scope,
      amount,
      ratio: amount > 0 ? Math.min(amount / axisMax, 1) : 0,
      active,
      ariaLabel: `${row.label} ${scopeLabel} ${amountLabel}`,
      amountLabel,
    };
  }
}

function niceStep(rawStep: number): number {
  if (rawStep <= 0) {
    return 1000;
  }
  const magnitude = 10 ** Math.floor(Math.log10(rawStep));
  const fraction = rawStep / magnitude;
  const factor = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 2.5 ? 2.5 : fraction <= 5 ? 5 : 10;
  return factor * magnitude;
}


function shortMonthLabel(monthKey: string): string {
  const month = Number(monthKey.slice(5, 7));
  return Number.isFinite(month) && month > 0 ? `${month}月` : monthKey;
}
