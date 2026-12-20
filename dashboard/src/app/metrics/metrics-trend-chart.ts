import { ChangeDetectionStrategy, Component, computed, input, output, signal } from '@angular/core';
import { CommonModule } from '@angular/common';

import { monthLabel } from './metrics-conditions';
import { formatManYen } from '../shared/yen';

export interface TrendChartPoint {
  readonly month: string;
  readonly amount: number | null;
  readonly forecast: boolean;
}

export type TrendSeriesTone = 'total' | 'shared' | 'personal';

export interface TrendChartSeries {
  readonly key: string;
  readonly label: string;
  readonly tone: TrendSeriesTone;
  readonly primary: boolean;
  readonly points: readonly TrendChartPoint[];
  readonly drawn?: boolean;
  readonly togglable?: boolean;
}

const VIEW_WIDTH = 960;
const VIEW_HEIGHT = 280;
const PAD_LEFT = 72;
const PAD_RIGHT = 24;
const PAD_TOP = 24;
const PAD_BOTTOM = 44;
const PLOT_MIDDLE = (PAD_TOP + VIEW_HEIGHT - PAD_BOTTOM) / 2;

@Component({
  selector: 'app-metrics-trend-chart',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [CommonModule],
  template: `
    <figure class="trend-chart">
      <figcaption class="trend-chart-caption">
        <span
          >過去{{ monthCount() }}か月の月末利用額と、平常月の目安・平常範囲を表示しています。横軸は月、縦軸は金額です。各月にカーソルを合わせると、その月の金額が出ます。</span
        >
      </figcaption>

      <!--
        The legend is the control (#262 round 3). A chart's legend already says
        which line is which, so putting the switch anywhere else asks a reader
        to look in two places -- which is what round 2 did, and what the
        production check sent back. The entries that describe the drawing
        rather than a series (the median, the band, the forecast dot) stay as
        text: there is nothing to switch off about them.
      -->
      <div class="trend-chart-legend" data-testid="series-legend">
        @for (item of series(); track item.key) {
          @if (item.togglable) {
            <label class="legend-item legend-item--toggle">
              <input
                type="checkbox"
                [checked]="item.drawn !== false"
                [attr.data-series]="item.key"
                (change)="seriesToggle.emit(item.key)"
              />
              <span class="legend-line" [attr.data-tone]="item.tone" [class.legend-line--faint]="!item.primary"></span>
              {{ item.label }}
            </label>
          } @else {
            <span class="legend-item">
              <span class="legend-line" [attr.data-tone]="item.tone" [class.legend-line--faint]="!item.primary"></span>
              {{ item.label }}
            </span>
          }
        }
        <span class="legend-item"><span class="legend-line legend-line--median"></span>平常月の目安（中央値）</span>
        @if (band()) {
          <span class="legend-item"><span class="legend-band"></span>平常範囲</span>
        }
        <span class="legend-item"><span class="legend-dot legend-dot--forecast"></span>今月（予測）</span>
      </div>

      <!--
        The month labels, the hover card and the hit areas are HTML on top of
        the SVG rather than more <text> and <rect> inside it. The SVG is drawn
        with preserveAspectRatio="none", so anything inside it is stretched
        horizontally with the container and text comes out squeezed; an overlay
        keeps the type at its real size. The mapping is exact in both
        directions: a viewBox x is (x / 960) of the width because the stretch is
        linear, and a viewBox y is the same number of pixels because the SVG is
        280 units tall and 280px high.
      -->
      <div class="trend-chart-plot" (mouseleave)="hovered.set(null)">
        <svg
          class="trend-chart-svg"
          [attr.viewBox]="viewBox"
          preserveAspectRatio="none"
          role="img"
          [attr.aria-label]="summaryText()"
        >
          @if (bandRect(); as rect) {
            <rect class="band" [attr.x]="rect.x" [attr.y]="rect.y" [attr.width]="rect.width" [attr.height]="rect.height" />
          }
          @if (medianY(); as y) {
            <line class="median" [attr.x1]="padLeft" [attr.x2]="plotRight" [attr.y1]="y" [attr.y2]="y" />
          }
          @for (tick of ticks(); track tick.value) {
            <line class="grid" [attr.x1]="padLeft" [attr.x2]="plotRight" [attr.y1]="tick.y" [attr.y2]="tick.y" />
            <text class="tick" [attr.x]="padLeft - 10" [attr.y]="tick.y + 4" text-anchor="end">{{ tick.label }}</text>
          }
          @if (hoverX() !== null) {
            <line
              class="hover-guide"
              [attr.x1]="hoverX()"
              [attr.x2]="hoverX()"
              [attr.y1]="padTop"
              [attr.y2]="plotBottom"
            />
          }
          @for (line of lines(); track line.key) {
            <polyline
              class="series"
              [class.series--faint]="!line.primary"
              [attr.data-tone]="line.tone"
              [attr.points]="line.path"
            />
            @for (marker of line.markers; track marker.month) {
              <circle
                class="marker"
                [class.marker--forecast]="marker.forecast"
                [class.marker--faint]="!line.primary"
                [class.marker--hovered]="marker.month === hovered()"
                [attr.data-tone]="line.tone"
                [attr.cx]="marker.x"
                [attr.cy]="marker.y"
                [attr.r]="(line.primary ? 5 : 3.5) + (marker.month === hovered() ? 1.5 : 0)"
              />
            }
          }
        </svg>
        <div class="trend-chart-hits" aria-hidden="true">
          @for (hit of hits(); track hit.month) {
            <div
              class="trend-chart-hit"
              [style.left.%]="hit.left"
              [style.width.%]="hit.width"
              (mouseenter)="hovered.set(hit.month)"
              (mouseleave)="leave(hit.month)"
            ></div>
          }
        </div>

        @if (tooltip(); as card) {
          <div
            class="trend-tooltip"
            aria-hidden="true"
            [style.left.%]="card.left"
            [style.top.px]="card.top"
            [style.--tooltip-shift-x]="card.shiftX"
            [style.--tooltip-shift-y]="card.shiftY"
          >
            <p class="trend-tooltip-month">
              {{ label(card.month) }}
              @if (card.forecast) { <span class="trend-tooltip-tag">月末予測</span> }
            </p>
            <dl class="trend-tooltip-rows">
              @for (row of card.rows; track row.key) {
                <div class="trend-tooltip-row">
                  <dt>
                    <span class="legend-line" [attr.data-tone]="row.tone"></span>
                    {{ row.label }}
                  </dt>
                  <dd>{{ row.amount === null ? '—' : (row.amount | currency: 'JPY' : 'symbol' : '1.0-0') }}</dd>
                </div>
              }
            </dl>
          </div>
        }

        <div class="trend-chart-months" aria-hidden="true">
          @for (tick of monthTicks(); track tick.month) {
            <span class="month-tick" [style.left.%]="tick.left">
              <span class="month-tick-month">{{ tick.monthText }}</span>
              @if (tick.yearText) { <span class="month-tick-year">{{ tick.yearText }}</span> }
            </span>
          }
        </div>
      </div>

      <table class="visually-hidden">
        <caption>月別の利用額推移</caption>
        <thead>
          <tr>
            <th scope="col">月</th>
            @for (item of drawnSeries(); track item.key) { <th scope="col">{{ item.label }}</th> }
            <th scope="col">種別</th>
          </tr>
        </thead>
        <tbody>
          @for (row of tableRows(); track row.month) {
            <tr>
              <th scope="row">{{ label(row.month) }}</th>
              @for (cell of row.cells; track cell.key) {
                <td>{{ cell.amount === null ? '—' : (cell.amount | currency:'JPY':'symbol':'1.0-0') }}</td>
              }
              <td>{{ row.forecast ? '月末予測' : '確定' }}</td>
            </tr>
          }
        </tbody>
      </table>
    </figure>
  `,
  styles: [`
    :host { display: block; }
    .trend-chart { margin: 0; }
    .trend-chart-caption { margin-bottom: 8px; }
    .trend-chart-caption span { color: var(--muted); font-size: 0.85rem; }
    .trend-chart-legend { display: flex; flex-wrap: wrap; gap: 16px; margin-bottom: 8px; font-size: 0.8rem; color: var(--muted); }
    .legend-item--toggle { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; }
    .legend-item--toggle input { margin: 0; cursor: pointer; }
    .legend-item--toggle:focus-within { outline: 2px solid var(--focus-ring); outline-offset: 2px; border-radius: 4px; }
    .legend-item { display: inline-flex; align-items: center; gap: 6px; }
    .legend-line { width: 18px; height: 2px; background: var(--color-primary); }
    .legend-line[data-tone='shared'] { background: var(--scope-shared-text); }
    .legend-line[data-tone='personal'] { background: var(--scope-personal-text); }
    .legend-line--faint { opacity: 0.75; }
    .legend-line--median { background: var(--muted); border-top: 1px dashed var(--muted); height: 0; }
    .legend-band { width: 18px; height: 10px; background: var(--scope-all-surface); }
    .legend-dot--forecast { width: 10px; height: 10px; border-radius: 50%; border: 2px solid var(--scope-all-text); }
    .trend-chart-plot { position: relative; }
    .trend-chart-svg { display: block; width: 100%; height: 280px; overflow: visible; }

    .trend-chart-hits { position: absolute; inset: 0; }
    .trend-chart-hit { position: absolute; top: 0; bottom: 0; }

    .trend-chart-months { position: absolute; left: 0; right: 0; bottom: 0; height: 44px; pointer-events: none; }
    .month-tick {
      position: absolute;
      top: 8px;
      display: grid;
      justify-items: center;
      transform: translateX(-50%);
      white-space: nowrap;
      line-height: 1.25;
      color: var(--muted);
      font-size: 0.74rem;
      font-variant-numeric: tabular-nums lining-nums;
    }
    .month-tick-year { font-size: 0.68rem; opacity: 0.85; }

    .trend-tooltip {
      position: absolute;
      transform: translate(var(--tooltip-shift-x, -50%), var(--tooltip-shift-y, -100%));
      min-width: 9.5rem;
      padding: 8px 10px;
      border-radius: 12px;
      border: 1px solid var(--color-outline);
      background: var(--color-surface);
      box-shadow: 0 8px 20px var(--color-shadow);
      pointer-events: none;
      z-index: 2;
    }
    .trend-tooltip-month {
      margin: 0 0 6px;
      color: var(--text);
      font-size: 0.78rem;
      font-weight: 600;
    }
    .trend-tooltip-tag {
      margin-left: 6px;
      padding: 1px 6px;
      border-radius: 999px;
      border: 1px solid var(--color-outline);
      color: var(--muted);
      font-size: 0.68rem;
      font-weight: 400;
    }
    .trend-tooltip-rows { margin: 0; display: grid; gap: 4px; }
    .trend-tooltip-row { display: flex; align-items: center; justify-content: space-between; gap: 14px; }
    .trend-tooltip-row dt { display: inline-flex; align-items: center; gap: 6px; color: var(--muted); font-size: 0.74rem; }
    .trend-tooltip-row dd {
      margin: 0;
      color: var(--text);
      font-size: 0.78rem;
      font-variant-numeric: tabular-nums lining-nums;
    }
    .hover-guide { stroke: var(--muted); stroke-width: 1; stroke-dasharray: 3 3; opacity: 0.7; }
    .band { fill: var(--scope-all-surface); }
    .median { stroke: var(--muted); stroke-width: 1; stroke-dasharray: 6 4; }
    .grid { stroke: var(--border); stroke-width: 1; }
    .tick { fill: var(--muted); font-size: 11px; }
    .series { fill: none; stroke: var(--color-primary); stroke-width: 2.4; }
    .series[data-tone='shared'] { stroke: var(--scope-shared-text); }
    .series[data-tone='personal'] { stroke: var(--scope-personal-text); }
    .series--faint { stroke-width: 1.4; opacity: 0.85; }
    .marker { fill: var(--scope-all-text); }
    .marker[data-tone='shared'] { fill: var(--scope-shared-text); }
    .marker[data-tone='personal'] { fill: var(--scope-personal-text); }
    .marker--faint { opacity: 0.85; }
    .marker--hovered { opacity: 1; }
    .marker--forecast { fill: var(--bg); stroke: var(--color-primary); stroke-width: 2; }
    .marker--forecast[data-tone='shared'] { stroke: var(--scope-shared-text); }
    .marker--forecast[data-tone='personal'] { stroke: var(--scope-personal-text); }
    .visually-hidden {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip: rect(0 0 0 0);
      white-space: nowrap;
    }
  `],
})
export class MetricsTrendChartComponent {
  readonly series = input<readonly TrendChartSeries[]>([]);
  readonly seriesToggle = output<string>();
  readonly median = input<number | null>(null);
  readonly band = input<{ low: number; high: number } | null>(null);

  protected readonly hovered = signal<string | null>(null);

  protected readonly viewBox = `0 0 ${VIEW_WIDTH} ${VIEW_HEIGHT}`;
  protected readonly padLeft = PAD_LEFT;
  protected readonly padTop = PAD_TOP;
  protected readonly plotRight = VIEW_WIDTH - PAD_RIGHT;
  protected readonly plotBottom = VIEW_HEIGHT - PAD_BOTTOM;
  protected readonly label = monthLabel;

  protected readonly drawnSeries = computed(() => this.series().filter((item) => item.drawn !== false));

  private readonly months = computed(() => this.series()[0]?.points.map((point) => point.month) ?? []);

  protected readonly monthCount = computed(() => this.months().length);

  private readonly scale = computed(() => {
    const values = this.drawnSeries()
      .flatMap((item) => item.points.map((point) => point.amount))
      .filter((value): value is number => value !== null);
    const band = this.band();
    const candidates = [...values, 0];
    if (band) candidates.push(band.low, band.high);
    const median = this.median();
    if (median !== null) candidates.push(median);
    const max = Math.max(...candidates, 1);
    const min = Math.min(...candidates, 0);
    const span = max - min || 1;
    const plotHeight = VIEW_HEIGHT - PAD_TOP - PAD_BOTTOM;
    return { min, max, y: (value: number) => PAD_TOP + plotHeight - ((value - min) / span) * plotHeight };
  });

  private readonly xFor = computed(() => {
    const count = Math.max(this.months().length - 1, 1);
    const plotWidth = VIEW_WIDTH - PAD_LEFT - PAD_RIGHT;
    return (index: number) => PAD_LEFT + (plotWidth * index) / count;
  });

  protected readonly medianY = computed(() => {
    const median = this.median();
    return median === null ? null : this.scale().y(median);
  });

  protected readonly bandRect = computed(() => {
    const band = this.band();
    if (!band) return null;
    const scale = this.scale();
    const top = scale.y(band.high);
    const bottom = scale.y(band.low);
    return { x: PAD_LEFT, y: top, width: VIEW_WIDTH - PAD_LEFT - PAD_RIGHT, height: Math.max(bottom - top, 1) };
  });

  protected readonly lines = computed(() => {
    const scale = this.scale();
    const xFor = this.xFor();
    return this.drawnSeries().map((item) => {
      const markers = item.points
        .map((point, index) => ({ ...point, index }))
        .filter((point) => point.amount !== null)
        .map((point) => ({
          month: point.month,
          forecast: point.forecast,
          x: xFor(point.index),
          y: scale.y(point.amount as number),
        }));
      return {
        key: item.key,
        tone: item.tone,
        primary: item.primary,
        markers,
        path: markers.map((marker) => `${marker.x},${marker.y}`).join(' '),
      };
    });
  });

  protected readonly ticks = computed(() => {
    const scale = this.scale();
    const steps = 4;
    return Array.from({ length: steps + 1 }, (_, index) => {
      const value = scale.min + ((scale.max - scale.min) * index) / steps;
      return { value, y: scale.y(value), label: formatManYen(value) };
    });
  });

  protected readonly tableRows = computed(() =>
    this.months().map((month, index) => ({
      month,
      forecast: this.drawnSeries().some((item) => item.points[index]?.forecast),
      cells: this.drawnSeries().map((item) => ({ key: item.key, amount: item.points[index]?.amount ?? null })),
    })),
  );

  protected leave(month: string): void {
    if (this.hovered() === month) this.hovered.set(null);
  }

  private readonly hoverIndex = computed(() => {
    const month = this.hovered();
    return month === null ? -1 : this.months().indexOf(month);
  });

  protected readonly hoverX = computed(() => {
    const index = this.hoverIndex();
    return index < 0 ? null : this.xFor()(index);
  });

  protected readonly hits = computed(() => {
    const months = this.months();
    const xFor = this.xFor();
    const step = (VIEW_WIDTH - PAD_LEFT - PAD_RIGHT) / Math.max(months.length - 1, 1);
    return months.map((month, index) => {
      const x = xFor(index);
      const from = index === 0 ? 0 : x - step / 2;
      const to = index === months.length - 1 ? VIEW_WIDTH : x + step / 2;
      return { month, left: (from / VIEW_WIDTH) * 100, width: ((to - from) / VIEW_WIDTH) * 100 };
    });
  });

  protected readonly monthTicks = computed(() => {
    const months = this.months();
    const xFor = this.xFor();
    return months.map((month, index) => {
      const year = month.slice(0, 4);
      return {
        month,
        left: (xFor(index) / VIEW_WIDTH) * 100,
        monthText: `${Number(month.slice(5, 7))}月`,
        yearText: index === 0 || months[index - 1].slice(0, 4) !== year ? `${year}年` : '',
      };
    });
  });

  protected readonly tooltip = computed(() => {
    const index = this.hoverIndex();
    if (index < 0) return null;
    const series = this.drawnSeries();
    const scale = this.scale();
    const left = (this.xFor()(index) / VIEW_WIDTH) * 100;
    const anchor =
      series.find((item) => item.primary && item.points[index]?.amount != null) ??
      series.find((item) => item.points[index]?.amount != null);
    const anchorAmount = anchor?.points[index]?.amount ?? null;
    const anchorY = anchorAmount === null ? PLOT_MIDDLE : scale.y(anchorAmount);
    const above = anchorY > PLOT_MIDDLE;
    return {
      month: this.months()[index],
      forecast: series.some((item) => item.points[index]?.forecast),
      rows: series.map((item) => ({
        key: item.key,
        label: item.label,
        tone: item.tone,
        amount: item.points[index]?.amount ?? null,
      })),
      left,
      top: above ? anchorY - 14 : anchorY + 14,
      shiftX: left < 14 ? '0' : left > 86 ? '-100%' : '-50%',
      shiftY: above ? '-100%' : '0',
    };
  });

  protected readonly summaryText = computed(() => {
    const months = this.months();
    if (months.length === 0) return '表示できる月がありません。';
    const names = this.drawnSeries().map((item) => item.label).join('、');
    return `${monthLabel(months[0])}から${monthLabel(months[months.length - 1])}までの${names}の推移。詳細は下の表を参照してください。`;
  });
}
