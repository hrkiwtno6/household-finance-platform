import { CommonModule } from '@angular/common';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AuthService } from '../../core/auth.service';
import { UserProfileService } from '../../core/user-profile.service';
import { shrinkAvatar } from './avatar-image';
import { GroupDisplaySettingsCardComponent } from './group-display-settings-card';
import { ThemePreferenceCardComponent } from './theme-preference-card';

@Component({
  selector: 'app-admin-users-page',
  standalone: true,
  imports: [CommonModule, FormsModule, GroupDisplaySettingsCardComponent, ThemePreferenceCardComponent],
  template: `
    <section class="users-card">
      <div class="section-head">
        <div>
          <p class="eyebrow">ユーザ管理</p>
          <h1>ユーザ情報</h1>
          <p class="lead">表示名とアイコン画像を登録します。保存先は PostgreSQL のみです。</p>
        </div>
        <div class="profile-preview">
          <img [src]="previewAvatar()" alt="ユーザアイコンのプレビュー" />
          <div>
            <strong>{{ userName() || '自分' }}</strong>
            <small>{{ partnerName() || 'パートナー' }}</small>
          </div>
        </div>
      </div>

      <div class="form-grid">
        <label class="field">
          <span>表示名</span>
          <input
            type="text"
            [ngModel]="userName()"
            (ngModelChange)="updateUserName($event)"
            [disabled]="!canEditUserName()"
            maxlength="40"
            placeholder="ログインユーザの表示名"
          />
        </label>

        <label class="field">
          <span>共有グループ名</span>
          <input
            type="text"
            [ngModel]="partnerName()"
            (ngModelChange)="updatePartnerName($event)"
            [disabled]="!canEditPartnerName()"
            maxlength="40"
            placeholder="共有グループの表示名"
          />
        </label>

        <label class="field field--full">
          <span>アイコン画像</span>
          <input type="file" accept="image/png,image/jpeg,image/webp,image/svg+xml" (change)="handleFileSelect($event)" />
          <small>アップロードした画像は PostgreSQL に保存します。</small>
        </label>
      </div>

      <div class="actions">
        <button type="button" class="save-button" (click)="save()" [disabled]="saveDisabled()">
          {{ profile.saving() ? '保存中...' : '保存' }}
        </button>
        <span class="status success" *ngIf="savedMessage()">{{ savedMessage() }}</span>
        <span class="status error" *ngIf="profile.error()">{{ profile.error() }}</span>
      </div>
    </section>

    <app-group-display-settings-card />

    <app-theme-preference-card />
  `,
  styles: [`
    :host {
      display: grid;
      gap: 20px;
    }

    .users-card {
      display: grid;
      gap: 20px;
      border-radius: 28px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
      box-shadow: 0 24px 60px var(--color-shadow);
      padding: 24px;
      color: var(--text);
      backdrop-filter: blur(16px);
    }

    .section-head {
      display: flex;
      justify-content: space-between;
      gap: 18px;
      align-items: flex-start;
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
      font-size: 1.8rem;
      font-family: var(--font-family-display);
    }

    .lead {
      margin-top: 10px;
      color: var(--ink-muted);
      line-height: 1.7;
    }

    .profile-preview {
      display: flex;
      align-items: center;
      gap: 14px;
      padding: 14px 16px;
      border-radius: 18px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface-container);
      min-width: 220px;
    }

    .profile-preview img {
      width: 52px;
      height: 52px;
      border-radius: 14px;
      object-fit: cover;
      background: var(--color-surface-container);
    }

    .profile-preview div {
      display: grid;
      gap: 4px;
    }

    .profile-preview strong {
      font-size: 0.96rem;
    }

    .profile-preview small {
      color: var(--ink-muted);
    }

    .form-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 16px;
    }

    .field {
      display: grid;
      gap: 8px;
    }

    .field--full {
      grid-column: 1 / -1;
    }

    .field span {
      font-size: 0.82rem;
      font-weight: var(--font-weight-semibold);
    }

    .field input[type='text'],
    .field input[type='file'] {
      border: 1px solid var(--color-outline);
      border-radius: 14px;
      background: var(--color-surface);
      color: var(--text);
      padding: 12px 14px;
      font: inherit;
    }

    .field input:disabled {
      cursor: not-allowed;
      opacity: 0.58;
    }

    .field small {
      color: var(--ink-muted);
      font-size: 0.76rem;
    }

    .actions {
      display: flex;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }

    .save-button {
      border: 1px solid var(--color-primary);
      border-radius: 999px;
      background: var(--color-primary);
      color: var(--color-on-primary);
      padding: 10px 16px;
      font-size: 0.9rem;
      font-weight: var(--font-weight-semibold);
      cursor: pointer;
    }

    .save-button:disabled {
      cursor: not-allowed;
      opacity: 0.6;
    }

    .status {
      font-size: 0.82rem;
      font-weight: var(--font-weight-semibold);
    }

    .status.success {
      color: var(--color-success);
    }

    .status.error {
      color: var(--color-error);
    }

    @media (max-width: 720px) {
      .section-head {
        flex-direction: column;
      }

      .profile-preview {
        min-width: 0;
        width: 100%;
      }

      .form-grid {
        grid-template-columns: 1fr;
      }
    }
  `],
})
export class AdminUsersPageComponent {
  protected readonly auth = inject(AuthService);
  protected readonly profile = inject(UserProfileService);
  protected readonly userName = signal(this.profile.profile().display_name);
  protected readonly partnerName = signal(this.profile.profile().group_name);
  protected readonly iconImageBase64 = signal<string | null>(this.initialOwnAvatar());
  protected readonly savedMessage = signal('');
  protected readonly localDirty = signal(false);
  private baseline = {
    name: this.profile.profile().display_name,
    partner: this.profile.profile().group_name,
    avatar: this.initialOwnAvatar(),
  };
  private avatarPick = 0;
  protected readonly previewAvatar = computed(() => this.iconImageBase64() || '/avatars/man.svg');
  protected readonly canEditUserName = computed(() => true);
  protected readonly canEditPartnerName = computed(() => true);
  protected readonly saveDisabled = computed(() => (
    this.profile.saving()
    || !this.userName().trim()
    || !this.partnerName().trim()
  ));

  constructor() {
    this.profile.load();
    effect(() => {
      const current = this.profile.profile();
      untracked(() => {
        const next = { name: current.display_name, partner: current.group_name, avatar: this.initialOwnAvatar() };
        if (this.userName() === this.baseline.name) this.userName.set(next.name);
        if (this.partnerName() === this.baseline.partner) this.partnerName.set(next.partner);
        if (this.iconImageBase64() === this.baseline.avatar) this.iconImageBase64.set(next.avatar);
        this.baseline = next;
      });
    }, { allowSignalWrites: true });
  }

  protected handleFileSelect(event: Event): void {
    const input = event.target as HTMLInputElement | null;
    const file = input?.files?.[0];
    if (!file) {
      return;
    }
    const pick = ++this.avatarPick;
    void shrinkAvatar(file).then((result) => {
      if (result === null || pick !== this.avatarPick) {
        return;
      }
      this.iconImageBase64.set(result);
      this.savedMessage.set('');
      this.localDirty.set(true);
    });
  }

  protected updateUserName(value: string): void {
    if (!this.canEditUserName()) {
      return;
    }
    this.userName.set(value);
    this.savedMessage.set('');
    this.localDirty.set(true);
  }

  protected updatePartnerName(value: string): void {
    if (!this.canEditPartnerName()) {
      return;
    }
    this.partnerName.set(value);
    this.savedMessage.set('');
    this.localDirty.set(true);
  }

  protected save(): void {
    this.savedMessage.set('');
    const current = this.profile.profile();
    const payload: {
      display_name?: string;
      group_name?: string;
      icon_image_base64?: string | null;
    } = {};
    const nextDisplayName = this.userName().trim();
    const nextGroupName = this.partnerName().trim();
    const nextAvatar = this.iconImageBase64();
    const currentAvatar = current.user_icon_image_base64 ?? current.icon_image_base64 ?? null;

    if (nextDisplayName !== current.display_name) {
      payload.display_name = nextDisplayName;
    }
    if (nextGroupName !== current.group_name) {
      payload.group_name = nextGroupName;
    }
    if (nextAvatar !== currentAvatar) {
      payload.icon_image_base64 = nextAvatar;
    }
    if (Object.keys(payload).length === 0) {
      this.localDirty.set(false);
      this.savedMessage.set('変更はありません。');
      return;
    }

    const sentName = this.userName();
    const sentPartner = this.partnerName();
    this.profile.save(payload, (saved) => {
      const savedAvatar = saved.user_icon_image_base64 ?? saved.icon_image_base64 ?? null;
      const nameChanged = this.userName() !== sentName;
      const partnerChanged = this.partnerName() !== sentPartner;
      const avatarChanged = this.iconImageBase64() !== nextAvatar;
      if (!nameChanged) this.userName.set(saved.display_name);
      if (!partnerChanged) this.partnerName.set(saved.group_name);
      if (!avatarChanged) this.iconImageBase64.set(savedAvatar);
      const changedSince = nameChanged || partnerChanged || avatarChanged;
      this.localDirty.set(changedSince);
      this.savedMessage.set(changedSince
        ? 'ユーザ情報を保存しました。そのあとの変更は、まだ保存していません。'
        : 'ユーザ情報を保存しました。');
      this.auth.updateCurrentUserProfile(saved.display_name, savedAvatar);
    });
  }

  private initialOwnAvatar(): string | null {
    const profile = this.profile.profile();
    return profile.user_icon_image_base64 ?? profile.icon_image_base64 ?? null;
  }
}
