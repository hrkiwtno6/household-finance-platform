import { CommonModule } from '@angular/common';
import { ActivatedRoute } from '@angular/router';
import { Component, computed, effect, inject, signal } from '@angular/core';
import { ApiService, TransactionItem } from '../core/api';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { UserProfileService } from '../core/user-profile.service';
import { advanceAmountShown } from '../shared/advance-fold';
import { AdvanceLinesComponent, AdvanceMarkComponent } from '../shared/advance-mark';
import { monthKey, shiftMonth as shiftMonthKey } from '../shared/calendar';

@Component({
  selector: 'app-partner-ledger',
  standalone: true,
  imports: [AdvanceLinesComponent, AdvanceMarkComponent, CommonModule],
  template: `
    <section class="detail-card">
      <div class="section-head">
        <div>
          <p class="eyebrow">パートナーの明細</p>
          <h1>{{ partnerName() }}の個人明細</h1>
          <p class="lead">
            同じグループのメンバーの明細です。この画面からは変更できません。
          </p>
        </div>
        <div class="month-picker">
          <button type="button" (click)="shiftMonth(-1)" aria-label="前の月">‹</button>
          <strong>{{ monthLabel() }}</strong>
          <button type="button" (click)="shiftMonth(1)" aria-label="次の月">›</button>
        </div>
      </div>

      @if (refused()) {
        <p class="load-error" role="alert">
          この人の個人明細は表示できません。同じグループのメンバーか確かめてください。
        </p>
      } @else {
        <div class="summary-row">
          <div class="stat-box">
            <p>{{ monthLabel() }}の合計</p>
            <strong>{{ total() | currency:'JPY':'symbol':'1.0-0' }}</strong>
            <span>{{ count() }} 件</span>
          </div>
        </div>

        @if (loading()) {
          <p class="hint">読み込み中...</p>
        } @else if (rows().length === 0) {
          <p class="hint">この月の明細はありません。</p>
        } @else {
          <table class="ledger">
            <thead>
              <tr>
                <th>利用日</th>
                <th>利用先</th>
                <th>カテゴリ</th>
                <th class="amount">金額</th>
              </tr>
            </thead>
            <tbody>
              <ng-container *ngFor="let row of rows()">
              <tr>
                <td>{{ row.usage_date | date:'yyyy-MM-dd' }}</td>
                <td class="wrap-name">
                  {{ row.merchant }}
                  @if (row.advance_group_id) {
                    <app-advance-mark
                      [payer]="row.advance_payer_user_id ?? null"
                      [registeredBy]="row.advance_registered_by ?? null"
                      [members]="row.advance_members ?? null"
                    />
                  }
                </td>
                <td>{{ row.category || '未分類' }}</td>
                <td class="amount"><app-advance-lines #breakdown [payer]="row.advance_payer_user_id ?? null" [members]="row.advance_members ?? null" [leading]="1" [nameColumns]="2" padding="10px 12px" /> <span class="advance-parent-amount">{{ amountShown(row) | currency:'JPY':'symbol':'1.0-0' }}</span></td>
              </tr>
              <ng-container [ngTemplateOutlet]="breakdown.rows" />
              </ng-container>
            </tbody>
          </table>
        }
      }
    </section>
  `,
  styles: [`
    :host {
      display: block;
    }

    .detail-card {
      display: grid;
      gap: 18px;
      border-radius: 28px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
      box-shadow: 0 24px 60px var(--color-shadow);
      padding: 24px;
      color: var(--text);
    }

    .section-head {
      display: flex;
      justify-content: space-between;
      gap: 18px;
      align-items: flex-start;
      flex-wrap: wrap;
    }

    .eyebrow {
      margin: 0 0 8px;
      color: var(--ink-muted);
      font-size: 0.72rem;
      font-weight: var(--font-weight-semibold);
      letter-spacing: var(--tracking-eyebrow);
    }

    h1, p {
      margin: 0;
    }

    h1 {
      font-size: 1.6rem;
      font-family: var(--font-family-display);
    }

    .lead {
      margin-top: 10px;
      color: var(--ink-muted);
      line-height: 1.7;
    }

    .month-picker {
      display: flex;
      align-items: center;
      gap: 10px;
    }

    .month-picker button {
      border: 1px solid var(--color-outline);
      border-radius: 999px;
      background: var(--color-surface);
      color: var(--text);
      width: 34px;
      height: 34px;
      font-size: 1rem;
      cursor: pointer;
    }

    .stat-box {
      display: grid;
      gap: 6px;
      padding: 16px 18px;
      border-radius: 18px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface-container);
    }

    .stat-box strong {
      font-size: 1.6rem;
    }

    .stat-box span, .hint {
      color: var(--ink-muted);
      font-size: 0.82rem;
    }

    .ledger {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.9rem;
    }

    .ledger th, .ledger td {
      text-align: left;
      padding: 10px 12px;
      border-bottom: 1px solid var(--color-outline-variant);
    }

    .ledger .amount {
      text-align: right;
      white-space: nowrap;
    }

    .load-error {
      color: var(--color-error);
      font-weight: var(--font-weight-semibold);
    }
  `],
})
export class PartnerLedgerComponent {
  protected amountShown(row: TransactionItem): number {
    return advanceAmountShown(row.amount, row.advance_total, row.advance_members);
  }

  private readonly api = inject(ApiService);
  private readonly profile = inject(UserProfileService);
  protected readonly display = inject(GroupDisplaySettingsService);
  private readonly route = inject(ActivatedRoute);

  protected readonly month = signal(this.currentMonthKey());
  protected readonly rows = signal<TransactionItem[]>([]);
  protected readonly total = signal(0);
  protected readonly count = signal(0);
  protected readonly loading = signal(false);
  protected readonly refused = signal(false);

  protected readonly targetUserId = computed(() => (
    this.route.snapshot.paramMap.get('userId') ?? this.display.grantedMemberIds()[0] ?? ''
  ));
  private readonly grantedMember = computed(() => (
    this.display.members().find((member) => member.user_id === this.targetUserId())
  ));

  protected readonly partnerName = computed(() => (
    this.profile.displayName(this.targetUserId() || this.grantedMember()?.user_id || '')
  ));
  protected readonly monthLabel = computed(() => {
    const [year, month] = this.month().split('-');
    return `${year}年${Number(month)}月`;
  });

  private asked = 0;

  constructor() {
    this.profile.ensureLoaded();
    this.display.load();
    effect(() => {
      const monthKey = this.month();
      this.load(monthKey);
    }, { allowSignalWrites: true });
  }

  protected shiftMonth(offset: number): void {
    this.month.set(shiftMonthKey(this.month(), offset));
  }

  private load(monthKey: string): void {
    this.loading.set(true);
    this.refused.set(false);
    this.asked += 1;
    const asked = this.asked;
    this.api.getScopedTransactions('personal', monthKey, this.targetUserId()).subscribe({
      next: (summary) => {
        if (asked !== this.asked) return;
        this.rows.set(summary.items ?? []);
        this.total.set(summary.total ?? 0);
        this.count.set(summary.count ?? 0);
        this.loading.set(false);
      },
      error: (err) => {
        if (asked !== this.asked) return;
        console.error('Failed to load the partner ledger', err);
        this.rows.set([]);
        this.total.set(0);
        this.count.set(0);
        this.refused.set(err?.status === 403);
        this.loading.set(false);
      },
    });
  }

  private currentMonthKey(): string {
    return monthKey();
  }
}
