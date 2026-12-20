import { Injectable, computed, signal } from '@angular/core';
import { finalize } from 'rxjs';
import { ApiService, AuthenticatedUserItem, DevAuthUserItem } from './api';
import { environment } from '../../environments/environment';

export const DEV_AUTH_EMAIL_STORAGE_KEY = 'shared-payments.dev-auth-email';

@Injectable({
  providedIn: 'root',
})
export class AuthService {
  readonly currentUser = signal<AuthenticatedUserItem | null>(null);
  readonly devUsers = signal<DevAuthUserItem[]>([]);
  readonly loading = signal(false);
  readonly error = signal<string | null>(null);
  readonly sessionExpired = signal(false);
  readonly localAuthEnabled = environment.localAuthEnabled;
  readonly isAuthenticated = computed(() => this.currentUser() !== null);
  readonly canManageAll = this.isAuthenticated;
  readonly needsLocalLogin = computed(() => !this.loading() && !this.currentUser() && this.devUsers().length > 0);
  readonly avatarSrc = computed(() => this.currentUser()?.avatar_image_base64 || '/avatars/man.svg');

  constructor(private readonly api: ApiService) {
    this.loadCurrentUser();
  }

  loadCurrentUser(): void {
    if (this.loading()) {
      return;
    }
    const shouldShowLoading = this.currentUser() === null;
    if (shouldShowLoading) {
      this.loading.set(true);
    }
    this.error.set(null);
    this.sessionExpired.set(false);
    this.api.getCurrentUser()
      .pipe(finalize(() => {
        if (shouldShowLoading) {
          this.loading.set(false);
        }
      }))
      .subscribe({
        next: (user) => {
          this.currentUser.set(user);
          this.devUsers.set([]);
        },
        error: (err) => {
          this.currentUser.set(null);
          if (this.localAuthEnabled) {
            this.error.set(err?.status === 401 ? null : 'ログインユーザの確認に失敗しました。');
            this.loadDevUsers();
            return;
          }
          this.devUsers.set([]);
          if (err?.status === 401 || err?.status === 0) {
            this.sessionExpired.set(true);
            this.error.set('Googleログインの有効期限が切れた可能性があります。');
          } else if (err?.status === 403) {
            this.error.set('このGoogleアカウントは利用を許可されていません。');
          } else {
            this.error.set('ログインユーザの確認に失敗しました。時間をおいて再試行してください。');
          }
        },
      });
  }

  loginAsDevUser(email: string): void {
    if (!this.localAuthEnabled) {
      return;
    }
    window.localStorage.setItem(DEV_AUTH_EMAIL_STORAGE_KEY, email);
    this.loadCurrentUser();
  }

  updateCurrentUserProfile(displayName: string, avatarImageBase64: string | null): void {
    const current = this.currentUser();
    if (!current) {
      return;
    }
    this.currentUser.set({
      ...current,
      display_name: displayName,
      avatar_image_base64: avatarImageBase64,
    });
  }

  logoutLocal(): void {
    if (!this.localAuthEnabled) {
      return;
    }
    window.localStorage.removeItem(DEV_AUTH_EMAIL_STORAGE_KEY);
    this.currentUser.set(null);
    this.loadDevUsers();
  }

  retryIapLogin(): void {
    window.location.reload();
  }

  private loadDevUsers(): void {
    this.api.getDevAuthUsers().subscribe({
      next: (users) => {
        this.devUsers.set(users);
        if (users.length > 0) {
          this.error.set(null);
        }
      },
      error: () => {
        this.devUsers.set([]);
      },
    });
  }
}
