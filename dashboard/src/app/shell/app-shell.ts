import { CommonModule } from '@angular/common';
import { Component, HostListener, computed, inject, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter, map, startWith } from 'rxjs';
import { AuthService } from '../core/auth.service';
import { DashboardService } from '../core/dashboard.service';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { ThemeService } from '../core/theme.service';
import { UserProfileService } from '../core/user-profile.service';
import { UI_COPY } from '../shared/ui-copy';
import { isDepositReminderWindow as inDepositReminderWindow } from '../shared/calendar';
import { BrandMarkComponent } from './brand-mark';

@Component({
  selector: 'app-shell',
  standalone: true,
  imports: [CommonModule, RouterOutlet, RouterLink, RouterLinkActive, BrandMarkComponent],
  template: `
    <div class="app-frame">
      @if (auth.loading()) {
        <section class="auth-panel" aria-live="polite">
          <div class="auth-card">
            <p class="auth-eyebrow">認証確認</p>
            <h1>ログインユーザを確認しています</h1>
            <p>ローカルではmock認証の選択ユーザ、公開環境ではGoogle IAPの認証情報を確認します。</p>
          </div>
        </section>
      } @else if (auth.needsLocalLogin()) {
        <section class="auth-panel">
          <div class="auth-card">
            <p class="auth-eyebrow">Mock認証</p>
            <h1>利用するユーザを選択してください</h1>
            <p>ローカル環境では本番IAPの代わりに、招待済みユーザを選んでログインします。</p>
            <div class="auth-user-list">
              @for (user of auth.devUsers(); track user.email) {
                <button class="auth-user-button" type="button" (click)="loginAsDevUser(user.email)">
                  <strong>{{ user.display_name }}</strong>
                  <span>{{ user.email }}</span>
                </button>
              }
            </div>
          </div>
        </section>
      } @else if (!auth.currentUser()) {
        <section class="auth-panel">
          <div class="auth-card auth-card--error">
            <p class="auth-eyebrow">認証エラー</p>
            <h1>ログイン状態を確認できません</h1>
            <p>{{ auth.error() || 'IAPまたはmock認証の設定を確認してください。' }}</p>
            @if (!auth.localAuthEnabled) {
              <button class="auth-retry-button" type="button" (click)="auth.retryIapLogin()">
                {{ auth.sessionExpired() ? 'Googleで再ログイン' : 'もう一度確認する' }}
              </button>
            }
          </div>
        </section>
      } @else {
      <header class="site-header">
        <div class="header-inner">
          <a class="brand" routerLink="/" aria-label="支払い予定（トップページ）" (click)="closeMenus()">
            <app-brand-mark class="brand-mark" />
            <span class="brand-copy">
              <strong>共有支払い</strong>
              <small>家計カード管理</small>
            </span>
          </a>

          <nav class="desktop-nav" aria-label="アプリメニュー">
            <a
              class="nav-item"
              routerLink="/"
              [routerLinkActiveOptions]="{ exact: true }"
              routerLinkActive="active"
              (click)="closeMenus()"
            >{{ copy.nav.overview }}</a>
            <a class="nav-item" routerLink="/metrics" routerLinkActive="active" (click)="closeMenus()">
              {{ copy.nav.metrics }}
            </a>
            <div class="manage-menu" routerLinkActive="route-active">
              <button
                class="nav-item"
                type="button"
                aria-controls="manage-menu"
                [attr.aria-expanded]="manageMenuOpen()"
                (click)="toggleManageMenu($event)"
              >
                {{ copy.nav.manage }}
                <span class="nav-chevron" aria-hidden="true"></span>
              </button>
              <div class="dropdown" id="manage-menu" [class.is-open]="manageMenuOpen()" [attr.aria-hidden]="!manageMenuOpen()">
                <p class="dropdown-label">管理メニュー</p>
                <a class="dropdown-link" routerLink="/admin/ai-chat" routerLinkActive="active" (click)="closeMenus()">
                  <strong>{{ copy.nav.aiChat }}</strong>
                  <small>支払いデータや仕分けについて質問</small>
                </a>
                <a class="dropdown-link" routerLink="/admin/categorization" routerLinkActive="active" (click)="closeMenus()">
                  <strong>{{ copy.nav.review }}</strong>
                  <small>未確認の明細と利用区分を確認</small>
                </a>
                <a class="dropdown-link" routerLink="/admin/categories" routerLinkActive="active" (click)="closeMenus()">
                  <strong>{{ copy.nav.categories }}</strong>
                  <small>カテゴリと自動判定ルールを管理</small>
                </a>
                <a class="dropdown-link" routerLink="/admin/users" routerLinkActive="active" (click)="closeMenus()">
                  <strong>{{ copy.nav.users }}</strong>
                  <small>表示名とアイコンを管理</small>
                </a>
              </div>
            </div>
          </nav>

          <div class="header-utility">
            <a class="user-link" routerLink="/admin/users" routerLinkActive="active" (click)="closeMenus()">
              <img class="user-link__avatar" [src]="auth.avatarSrc()" alt="ユーザアイコン" />
              <span class="user-link__copy">
                <strong>{{ auth.currentUser()?.display_name }}</strong>
                <small>{{ copy.nav.users }}</small>
              </span>
            </a>
            @if (auth.localAuthEnabled) {
              <button class="session-button" type="button" (click)="logoutLocalAndReset()">ログアウト</button>
            }
            <button
              class="mobile-toggle"
              type="button"
              aria-controls="mobile-menu"
              [attr.aria-expanded]="mobileMenuOpen()"
              [attr.aria-label]="mobileMenuOpen() ? 'メニューを閉じる' : 'メニューを開く'"
              (click)="toggleMobileMenu($event)"
            >
              <span></span>
            </button>
          </div>
        </div>

        <div class="mobile-panel" id="mobile-menu" [class.is-open]="mobileMenuOpen()">
          <nav class="mobile-nav" aria-label="モバイルメニュー">
            <a routerLink="/" [routerLinkActiveOptions]="{ exact: true }" routerLinkActive="active" (click)="closeMenus()">
              {{ copy.nav.overview }} <span aria-hidden="true">›</span>
            </a>
            <a routerLink="/metrics" routerLinkActive="active" (click)="closeMenus()">
              {{ copy.nav.metrics }} <span aria-hidden="true">›</span>
            </a>
            <a routerLink="/admin/users" routerLinkActive="active" (click)="closeMenus()">
              {{ copy.nav.users }} <span aria-hidden="true">›</span>
            </a>
            @if (auth.localAuthEnabled) {
              <button type="button" class="mobile-logout" (click)="logoutLocalAndReset()">
                ログアウト <span aria-hidden="true">›</span>
              </button>
            }
            <a routerLink="/admin/ai-chat" routerLinkActive="active" (click)="closeMenus()">
              {{ copy.nav.aiChat }} <span aria-hidden="true">›</span>
            </a>
            <a routerLink="/admin/categorization" routerLinkActive="active" (click)="closeMenus()">
              {{ copy.nav.review }} <span aria-hidden="true">›</span>
            </a>
            <a routerLink="/admin/categories" routerLinkActive="active" (click)="closeMenus()">
              {{ copy.nav.categories }} <span aria-hidden="true">›</span>
            </a>
          </nav>
        </div>
      </header>

      <main class="shell-content" [class.shell-content--wide]="isWideRoute()">
        @if (showDepositReminder()) {
          <div class="deposit-banner">
            <span>{{ copy.app.depositReminder }}</span>
            <button type="button" aria-label="入金確認のお知らせを閉じる" (click)="dismissDepositReminder()">×</button>
          </div>
        }

        @if (notice(); as notice) {
          <div class="notice-overlay">
            <div
              class="notice-banner"
              [class.notice-banner--error]="noticeTone() === 'error'"
              role="status"
              aria-live="polite"
            >
              <span class="notice-banner__mark" aria-hidden="true">
                @if (noticeTone() === 'error') {
                  <svg viewBox="0 0 24 24">
                    <path d="M12 7v6" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" />
                    <circle cx="12" cy="16.6" r="1.3" fill="currentColor" />
                  </svg>
                } @else {
                  <svg viewBox="0 0 24 24">
                    <path d="m6.5 12.4 3.6 3.6 7.4-7.8" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />
                  </svg>
                }
              </span>
              <span class="notice-banner__text">{{ notice }}</span>
              <button type="button" title="通知を閉じる" (click)="clearNotice()">×</button>
            </div>
          </div>
        }

        <router-outlet></router-outlet>
      </main>
      }
    </div>
  `,
  styles: [`
    :host {
      display: block;
      min-height: 100vh;
      background: var(--color-background);
    }

    .app-frame {
      min-height: 100vh;
    }

    .auth-panel {
      min-height: 100vh;
      display: grid;
      place-items: center;
      padding: 24px;
    }

    .auth-card {
      width: min(100%, 560px);
      display: grid;
      gap: 16px;
      border-radius: 28px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
      box-shadow: 0 26px 80px var(--color-shadow);
      color: var(--text);
      padding: 28px;
      backdrop-filter: blur(16px);
    }

    .auth-card h1,
    .auth-card p {
      margin: 0;
    }

    .auth-card h1 {
      font-family: var(--font-family-display);
      font-size: clamp(1.55rem, 3vw, 2.2rem);
    }

    .auth-card p {
      color: var(--ink-muted);
      line-height: 1.7;
    }

    .auth-card--error {
      border-color: var(--color-error);
    }

    .auth-eyebrow {
      color: var(--color-primary);
      font-size: 0.72rem;
      font-weight: var(--font-weight-semibold);
      letter-spacing: var(--tracking-eyebrow);
    }

    .auth-user-list {
      display: grid;
      gap: 10px;
    }

    .auth-user-button {
      display: grid;
      gap: 4px;
      border: 1px solid var(--color-outline);
      border-radius: 18px;
      background: var(--color-surface-container);
      color: var(--text);
      padding: 14px 16px;
      text-align: left;
      cursor: pointer;
    }

    .auth-user-button:hover,
    .auth-user-button:focus-visible {
      border-color: var(--color-primary);
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-hover-opacity)),
        rgba(var(--color-primary-rgb), var(--state-hover-opacity))
      );
      outline: none;
    }

    .auth-retry-button {
      justify-self: start;
      border: 0;
      border-radius: 12px;
      background: var(--color-primary);
      color: var(--color-on-primary);
      padding: 11px 18px;
      font: inherit;
      font-weight: var(--font-weight-bold);
      cursor: pointer;
    }

    .auth-retry-button:hover,
    .auth-retry-button:focus-visible {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity)),
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity))
      );
      outline: 2px solid var(--color-focus-ring);
      outline-offset: 2px;
    }

    .auth-user-button span,
    .auth-user-button small {
      color: var(--ink-muted);
      font-size: 0.78rem;
    }

    .site-header {
      position: sticky;
      top: 0;
      z-index: 30;
      border-bottom: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
      box-shadow: 0 10px 30px var(--color-shadow);
      color: var(--color-on-surface);
      backdrop-filter: blur(16px);
    }

    .header-inner {
      display: grid;
      grid-template-columns: auto minmax(0, 1fr) auto;
      align-items: center;
      width: min(100% - 40px, 1180px);
      min-height: 72px;
      margin: 0 auto;
    }

    .brand {
      display: inline-flex;
      align-items: center;
      gap: 11px;
      color: var(--color-on-surface);
      text-decoration: none;
    }

    .brand-mark {
      width: 32px;
      height: 32px;
    }

    .brand-copy {
      display: grid;
      gap: 2px;
    }

    .brand-copy strong {
      font-size: 0.96rem;
      letter-spacing: -0.02em;
    }

    .brand-copy small {
      color: var(--color-on-surface-variant);
      font-size: 0.68rem;
      letter-spacing: 0.08em;
    }

    .desktop-nav {
      display: flex;
      align-items: stretch;
      align-self: stretch;
      gap: 4px;
      margin-left: 46px;
    }

    .nav-item {
      position: relative;
      display: inline-flex;
      align-items: center;
      border: 0;
      background: transparent;
      color: var(--color-on-surface-variant);
      padding: 0 17px;
      font-size: 0.88rem;
      font-weight: var(--font-weight-semibold);
      text-decoration: none;
      cursor: pointer;
    }

    .nav-item::after {
      position: absolute;
      right: 17px;
      bottom: 0;
      left: 17px;
      height: 3px;
      border-radius: 3px 3px 0 0;
      background: var(--color-primary);
      content: '';
      opacity: 0;
      transform: scaleX(0.4);
      transition: opacity 150ms ease, transform 150ms ease;
    }

    .nav-item:hover,
    .nav-item:focus-visible,
    .nav-item.active,
    .nav-item[aria-expanded='true'],
    .manage-menu.route-active > .nav-item {
      color: var(--color-on-surface);
    }

    .nav-item:hover::after,
    .nav-item.active::after,
    .manage-menu.route-active > .nav-item::after {
      opacity: 1;
      transform: scaleX(1);
    }

    .nav-chevron {
      width: 7px;
      height: 7px;
      margin: -3px 0 0 8px;
      border-right: 1.5px solid currentColor;
      border-bottom: 1.5px solid currentColor;
      transform: rotate(45deg);
    }

    .manage-menu {
      position: relative;
      display: flex;
    }

    .dropdown {
      position: absolute;
      top: calc(100% - 6px);
      left: 4px;
      display: grid;
      width: 250px;
      border: 1px solid var(--color-outline-variant);
      border-radius: 14px;
      background: var(--color-surface);
      box-shadow: 0 18px 42px var(--color-shadow);
      padding: 8px;
      opacity: 0;
      visibility: hidden;
      transform: translateY(-5px);
      transition: opacity 140ms ease, transform 140ms ease, visibility 140ms ease;
    }

    .dropdown.is-open {
      opacity: 1;
      visibility: visible;
      transform: translateY(0);
    }

    .dropdown-label {
      margin: 4px 10px 7px;
      color: var(--color-on-surface-variant);
      font-size: 0.68rem;
      font-weight: var(--font-weight-bold);
      letter-spacing: 0.1em;
    }

    .dropdown-link {
      display: grid;
      gap: 3px;
      border-radius: 9px;
      color: var(--color-on-surface);
      padding: 10px;
      text-decoration: none;
    }

    .dropdown-link:hover {
      background: rgba(var(--color-primary-rgb), var(--state-hover-opacity));
    }

    .dropdown-link.active {
      background: var(--color-primary-container);
      color: var(--color-on-primary-container);
      border-left: 3px solid var(--color-primary);
    }

    .dropdown-link strong {
      font-size: 0.84rem;
    }

    .dropdown-link small {
      color: var(--color-on-surface-variant);
      font-size: 0.72rem;
      line-height: 1.45;
    }

    .header-utility {
      display: flex;
      align-items: center;
      gap: 18px;
      width: 100%;
      justify-content: flex-end;
    }

    .user-link {
      order: 3;
      display: inline-flex;
      align-items: center;
      gap: 10px;
      min-width: 0;
      margin-left: auto;
      color: var(--color-on-surface);
      text-decoration: none;
    }

    .user-link__avatar {
      width: 34px;
      height: 34px;
      border-radius: 11px;
      object-fit: cover;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
    }

    .user-link__copy {
      display: grid;
      gap: 2px;
      min-width: 0;
    }

    .user-link__copy strong {
      max-width: 9rem;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      font-size: 0.82rem;
    }

    .user-link__copy small {
      color: var(--color-on-surface-variant);
      font-size: 0.68rem;
    }

    .user-link.active .user-link__copy strong,
    .user-link:hover .user-link__copy strong {
      color: var(--color-primary);
    }

    .session-button {
      order: 2;
      display: inline-flex;
      align-items: center;
      border: 0;
      background: transparent;
      color: var(--color-on-surface-variant);
      padding: 8px 0;
      font-size: 0.76rem;
      font-weight: var(--font-weight-semibold);
      cursor: pointer;
    }

    .session-button:hover {
      color: var(--color-on-surface);
    }

    .mobile-toggle {
      order: 4;
      display: none;
      width: 42px;
      height: 42px;
      border: 0;
      background: transparent;
      color: var(--color-on-surface);
      cursor: pointer;
    }

    .mobile-toggle span,
    .mobile-toggle::before,
    .mobile-toggle::after {
      display: block;
      width: 22px;
      height: 2px;
      margin: 5px auto;
      border-radius: 2px;
      background: currentColor;
      content: '';
      transition: transform 150ms ease, opacity 150ms ease;
    }

    .mobile-toggle[aria-expanded='true'] span {
      opacity: 0;
    }

    .mobile-toggle[aria-expanded='true']::before {
      transform: translateY(7px) rotate(45deg);
    }

    .mobile-toggle[aria-expanded='true']::after {
      transform: translateY(-7px) rotate(-45deg);
    }

    .mobile-panel {
      display: none;
    }

    .shell-content {
      max-width: 1180px;
      margin: 0 auto;
      padding: 16px 20px 40px;
    }

    .shell-content--wide {
      max-width: 1400px;
    }

    .notice-overlay {
      position: fixed;
      inset: 0;
      z-index: 60;
      display: grid;
      place-items: center;
      padding: 24px;
      pointer-events: none;
    }

    .notice-banner {
      display: flex;
      align-items: center;
      gap: 16px;
      width: min(100%, 420px);
      padding: 22px 20px 22px 24px;
      border-radius: 22px;
      border: 1px solid var(--color-outline-variant);
      border-top: 4px solid var(--color-success);
      background-color: var(--color-surface);
      box-shadow: 0 24px 60px var(--color-shadow);
      pointer-events: auto;
      color: var(--color-on-surface);
      animation: notice-card-in 180ms cubic-bezier(0.2, 0.9, 0.3, 1.2);
    }

    .notice-banner--error {
      border-top-color: var(--color-error);
      background-image: linear-gradient(
        rgba(var(--color-error-rgb), var(--state-hover-opacity)),
        rgba(var(--color-error-rgb), var(--state-hover-opacity))
      );
    }

    .notice-banner__mark {
      flex: 0 0 auto;
      display: grid;
      place-items: center;
      width: 40px;
      height: 40px;
      border-radius: 999px;
      background: rgba(var(--color-success-rgb), 0.14);
      color: var(--color-success);
    }

    .notice-banner--error .notice-banner__mark {
      background: rgba(var(--color-error-rgb), 0.12);
      color: var(--color-error);
    }

    .notice-banner__mark svg {
      width: 22px;
      height: 22px;
    }

    .notice-banner__text {
      flex: 1 1 auto;
      font-size: 1rem;
      font-weight: var(--font-weight-semibold);
      line-height: 1.5;
    }

    .notice-banner button {
      flex: 0 0 auto;
      align-self: flex-start;
      width: 28px;
      height: 28px;
      border: 0;
      border-radius: 999px;
      background: transparent;
      color: inherit;
      cursor: pointer;
      font-size: 1.1rem;
      line-height: 1;
    }

    .notice-banner button:hover {
      background: rgba(var(--color-primary-rgb), var(--state-hover-opacity));
    }

    @keyframes notice-card-in {
      from { transform: translateY(10px) scale(0.96); }
      to { transform: translateY(0) scale(1); }
    }

    @media (prefers-reduced-motion: reduce) {
      .notice-banner {
        animation: none;
      }
    }

    .deposit-banner {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 16px;
      margin-bottom: 16px;
      padding: 12px 16px;
      border-radius: 18px;
      border: 1px solid var(--color-warning);
      background-color: var(--color-surface);
      background-image: linear-gradient(
        rgba(var(--color-warning-rgb), var(--state-hover-opacity)),
        rgba(var(--color-warning-rgb), var(--state-hover-opacity))
      );
      color: var(--color-on-surface);
      font-weight: var(--font-weight-semibold);
    }

    .deposit-banner button {
      border: 0;
      background: transparent;
      color: inherit;
      cursor: pointer;
      font-size: 1.1rem;
    }

    .brand:focus-visible,
    .nav-item:focus-visible,
    .dropdown-link:focus-visible,
    .user-link:focus-visible,
    .session-button:focus-visible,
    .mobile-toggle:focus-visible,
    .mobile-nav a:focus-visible,
    .mobile-logout:focus-visible {
      border-radius: 6px;
      outline: 3px solid var(--color-focus-ring);
      outline-offset: 3px;
    }

    @media (max-width: 880px) {
      .header-inner {
        grid-template-columns: auto 1fr auto;
      }

      .desktop-nav {
        display: none;
      }

      .header-utility {
        justify-self: end;
        gap: 8px;
        width: auto;
      }

      .user-link__copy {
        display: none;
      }

      .mobile-toggle {
        display: block;
      }

      .mobile-panel {
        border-top: 1px solid var(--color-outline-variant);
        background: var(--color-surface);
      }

      .mobile-panel.is-open {
        display: block;
      }

      .mobile-nav {
        display: grid;
        width: min(100% - 40px, 1180px);
        margin: 0 auto;
        padding: 10px 0 16px;
      }

      .mobile-nav a {
        display: flex;
        align-items: center;
        justify-content: space-between;
        border-bottom: 1px solid var(--color-outline-variant);
        color: var(--color-on-surface);
        padding: 13px 4px;
        font-size: 0.88rem;
        font-weight: var(--font-weight-semibold);
        text-decoration: none;
      }

      .mobile-nav a.active {
        color: var(--color-primary);
      }

      .mobile-logout {
        display: flex;
        align-items: center;
        justify-content: space-between;
        width: 100%;
        border: 0;
        border-bottom: 1px solid var(--color-outline-variant);
        background: transparent;
        color: var(--color-on-surface);
        padding: 13px 4px;
        font-size: 0.88rem;
        font-weight: var(--font-weight-semibold);
        cursor: pointer;
        text-align: left;
      }
    }

    @media (max-width: 640px) {
      .header-inner,
      .mobile-nav {
        width: min(100% - 28px, 1180px);
      }

      .brand-copy small {
        display: none;
      }

      .shell-content {
        padding-inline: 14px;
      }

      .session-button {
        font-size: 0.72rem;
      }
    }
  `],
})
export class AppShellComponent {
  protected readonly copy = UI_COPY;
  protected readonly auth = inject(AuthService);
  protected readonly dashboard = inject(DashboardService);
  protected readonly profile = inject(UserProfileService);
  protected readonly display = inject(GroupDisplaySettingsService);
  protected readonly router = inject(Router);
  private readonly theme = inject(ThemeService);
  private readonly currentUrl = toSignal(
    this.router.events.pipe(
      filter((event): event is NavigationEnd => event instanceof NavigationEnd),
      map((event) => event.urlAfterRedirects),
      startWith(this.router.url),
    ),
    { initialValue: this.router.url },
  );
  protected readonly isPaymentScheduleRoute = computed(() => {
    const [path] = this.currentUrl().split('?');
    return path === '/' || path === '';
  });
  protected readonly isWideRoute = computed(() => {
    const [path] = this.currentUrl().split('?');
    return this.isPaymentScheduleRoute() || path === '/metrics/daily/import';
  });
  protected readonly notice = this.dashboard.notice;
  protected readonly noticeTone = this.dashboard.noticeTone;
  protected readonly depositReminderDismissed = signal(false);
  protected readonly manageMenuOpen = signal(false);
  protected readonly mobileMenuOpen = signal(false);
  protected readonly showDepositReminder = computed(() => (
    this.isDepositReminderWindow() && !this.depositReminderDismissed()
  ));

  constructor() {
    this.display.load();
  }

  protected toggleManageMenu(event: Event): void {
    event.stopPropagation();
    this.manageMenuOpen.update((open) => !open);
    this.mobileMenuOpen.set(false);
  }

  protected toggleMobileMenu(event: Event): void {
    event.stopPropagation();
    this.mobileMenuOpen.update((open) => !open);
    this.manageMenuOpen.set(false);
  }

  protected closeMenus(): void {
    this.manageMenuOpen.set(false);
    this.mobileMenuOpen.set(false);
  }

  @HostListener('document:click', ['$event'])
  protected closeMenusFromOutside(event: MouseEvent): void {
    const target = event.target instanceof Element ? event.target : null;
    if (!target?.closest('.manage-menu')) {
      this.manageMenuOpen.set(false);
    }
    if (!target?.closest('.site-header')) {
      this.mobileMenuOpen.set(false);
    }
  }

  @HostListener('document:keydown', ['$event'])
  protected ignoreHeldEnterOnLinks(event: KeyboardEvent): void {
    if (event.repeat && event.key === 'Enter' && event.target instanceof Element && event.target.closest('a') !== null) {
      event.preventDefault();
    }
  }

  @HostListener('document:keydown.escape')
  protected dismissOnEscape(): void {
    this.closeMenus();
    this.clearNotice();
  }

  protected dismissDepositReminder(): void {
    this.depositReminderDismissed.set(true);
  }

  protected clearNotice(): void {
    this.dashboard.clearNotice();
  }

  protected loginAsDevUser(email: string): void {
    this.auth.loginAsDevUser(email);
  }

  protected logoutLocalAndReset(): void {
    this.closeMenus();
    this.router.navigateByUrl('/');
    this.auth.logoutLocal();
  }

  private isDepositReminderWindow(): boolean {
    return inDepositReminderWindow();
  }
}
