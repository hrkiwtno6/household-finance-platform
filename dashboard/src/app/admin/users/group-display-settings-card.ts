import { CommonModule } from '@angular/common';
import { Component, computed, inject } from '@angular/core';
import { GroupDisplaySettingsService } from '../../core/group-display-settings.service';
import { UserProfileService } from '../../core/user-profile.service';

@Component({
  selector: 'app-group-display-settings-card',
  standalone: true,
  imports: [CommonModule],
  template: `
    <section class="settings-card">
      <div class="section-head">
        <div>
          <p class="eyebrow">ユーザ管理</p>
          <h2>グループの表示設定</h2>
          <p class="lead">
            いま所属しているグループ「{{ groupName() }}」の画面に出す明細を選びます。
            同じグループのメンバーの個人明細は、承認なしで、表示対象から選べます。
          </p>
        </div>
      </div>

      <ul class="rows">
        <li class="row">
          <div class="row-label">
            <strong>自分</strong>
            <small>自分の個人明細と合計</small>
          </div>
          <span class="state state--on">表示</span>
          <span class="row-note">常に表示します。</span>
        </li>

        <li class="row">
          <div class="row-label">
            <strong>共用</strong>
            <small>グループの共有明細と合計</small>
          </div>
          <span class="state" [class.state--on]="settings.showShared()">
            {{ settings.showShared() ? '表示' : '非表示' }}
          </span>
          <div class="row-actions">
            <button type="button" (click)="toggleShared()" [disabled]="settings.saving()">
              {{ settings.showShared() ? '非表示にする' : '表示にする' }}
            </button>
            <span class="row-note">すぐに反映されます。</span>
          </div>
        </li>
      </ul>

      <p class="status error" *ngIf="settings.error()">{{ settings.error() }}</p>
      <p class="status" *ngIf="settings.loading()">読み込み中...</p>
    </section>
  `,
  styles: [`
    :host {
      display: block;
    }

    .settings-card {
      display: grid;
      gap: 18px;
      border-radius: 28px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
      box-shadow: 0 24px 60px var(--color-shadow);
      padding: 24px;
      color: var(--text);
      backdrop-filter: blur(16px);
    }

    .eyebrow {
      margin: 0 0 8px;
      color: var(--ink-muted);
      font-size: 0.72rem;
      font-weight: var(--font-weight-semibold);
      letter-spacing: var(--tracking-eyebrow);
    }

    h2, p {
      margin: 0;
    }

    h2 {
      font-size: 1.5rem;
      font-family: var(--font-family-display);
    }

    .lead {
      margin-top: 10px;
      color: var(--ink-muted);
      line-height: 1.7;
    }

    .rows {
      list-style: none;
      margin: 0;
      padding: 0;
      display: grid;
      gap: 12px;
    }

    .row {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto minmax(0, 1.2fr);
      align-items: center;
      gap: 14px;
      padding: 14px 16px;
      border-radius: 18px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface-container);
    }

    .row-label {
      display: grid;
      gap: 4px;
    }

    .row-label small {
      color: var(--ink-muted);
    }

    .state {
      border-radius: 999px;
      padding: 6px 12px;
      font-size: 0.8rem;
      font-weight: var(--font-weight-semibold);
      border: 1px solid var(--color-outline);
      color: var(--ink-muted);
      white-space: nowrap;
    }

    .state--on {
      border-color: var(--color-success);
      background: var(--color-surface-container);
      color: var(--color-success);
    }

    .state--pending {
      border-color: var(--color-warning);
      background: var(--color-surface-container);
      color: var(--color-warning);
    }

    .row-actions {
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
      justify-content: flex-end;
    }

    .row-actions button {
      border: 1px solid var(--color-outline);
      border-radius: 999px;
      background: var(--color-surface);
      color: var(--text);
      padding: 8px 14px;
      font-size: 0.86rem;
      font-weight: var(--font-weight-semibold);
      cursor: pointer;
    }

    .row-actions button.primary {
      border-color: var(--color-primary);
      background: var(--color-primary);
      color: var(--color-on-primary);
    }

    .row-actions button:disabled {
      cursor: not-allowed;
      opacity: 0.6;
    }

    .row-note {
      color: var(--ink-muted);
      font-size: 0.78rem;
    }

    .status {
      font-size: 0.82rem;
      font-weight: var(--font-weight-semibold);
    }

    .status.error {
      color: var(--color-error);
    }

    @media (max-width: 720px) {
      .row {
        grid-template-columns: 1fr;
      }

      .row-actions {
        justify-content: flex-start;
      }
    }
  `],
})
export class GroupDisplaySettingsCardComponent {
  protected readonly settings = inject(GroupDisplaySettingsService);
  private readonly profile = inject(UserProfileService);

  protected readonly groupName = computed(() => this.profile.profile().group_name);
  constructor() {
    this.settings.load();
  }

  protected toggleShared(): void {
    this.settings.setShowShared(!this.settings.showShared());
  }
}
