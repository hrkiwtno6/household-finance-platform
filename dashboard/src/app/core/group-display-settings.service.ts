import { DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { finalize } from 'rxjs';
import { today } from '../shared/calendar';
import {
  ApiService,
  GroupDisplaySettingsItem,
  GroupPartnerPersonalAction,
} from './api';

export type VisibleScope = 'share' | (string & {});

export function grantedMemberIdsIn(settings: GroupDisplaySettingsItem): readonly string[] {
  return (settings.members ?? []).map((member) => member.user_id);
}

export function viewerDivisionOf(settings: GroupDisplaySettingsItem): VisibleScope {
  return settings.self_user_id || 'mine';
}

export function visibleScopesFor(settings: GroupDisplaySettingsItem): readonly VisibleScope[] {
  const divisions: VisibleScope[] = [];
  if (settings.show_shared) {
    divisions.push('share');
  }
  divisions.push(viewerDivisionOf(settings));
  divisions.push(...grantedMemberIdsIn(settings));
  return divisions;
}

export function writableScopesFor(settings: GroupDisplaySettingsItem): readonly VisibleScope[] {
  return ownLedgerDivisionsFor(settings);
}

export function ownLedgerDivisionsFor(settings: GroupDisplaySettingsItem): readonly VisibleScope[] {
  const divisions: VisibleScope[] = [];
  if (settings.show_shared) {
    divisions.push('share');
  }
  divisions.push(viewerDivisionOf(settings));
  return divisions;
}

export function ledgerScopeOf(division: VisibleScope): 'share' | 'mine' {
  return division === 'share' ? 'share' : 'mine';
}

export function fingerprintOf(settings: GroupDisplaySettingsItem): string {
  return [
    settings.show_shared ? 'shared' : 'no-shared',
    settings.self_user_id,
    [...grantedMemberIdsIn(settings)].sort().join(','),
  ].join('|');
}

const VISIBILITY_REFETCH_INTERVAL_MS = 5_000;

const DEFAULT_SETTINGS: GroupDisplaySettingsItem = {
  show_shared: true,
  self_user_id: '',
  members: [],
};

@Injectable({
  providedIn: 'root',
})
export class GroupDisplaySettingsService {
  private readonly api = inject(ApiService);

  readonly settings = signal<GroupDisplaySettingsItem>(DEFAULT_SETTINGS);
  readonly loaded = signal(false);
  readonly loading = signal(false);
  readonly saving = signal(false);
  private writeGeneration = 0;
  private rereadAfterWrite = false;
  private writeFailed = false;
  readonly error = signal<string | null>(null);

  readonly showShared = computed(() => this.settings().show_shared);
  readonly grantedMemberIds = computed(() => grantedMemberIdsIn(this.settings()));
  readonly members = computed(() => this.settings().members ?? []);
  readonly selfUserId = computed(() => viewerDivisionOf(this.settings()));
  readonly visibleScopes = computed(() => visibleScopesFor(this.settings()));
  readonly writableScopes = computed(() => writableScopesFor(this.settings()));
  readonly ownLedgerDivisions = computed(() => ownLedgerDivisionsFor(this.settings()));
  readonly settingsFingerprint = computed(() => fingerprintOf(this.settings()));

  private lastVisibilityRefetchAt: number | null = null;

  constructor() {
    if (typeof document === 'undefined') {
      return;
    }
    const onReturn = () => this.refetchOnReturn();
    document.addEventListener('visibilitychange', onReturn);
    window.addEventListener('focus', onReturn);
    inject(DestroyRef).onDestroy(() => {
      document.removeEventListener('visibilitychange', onReturn);
      window.removeEventListener('focus', onReturn);
    });
  }

  private refetchOnReturn(): void {
    if (document.visibilityState !== 'visible') {
      return;
    }
    const now = today().getTime();
    if (this.lastVisibilityRefetchAt !== null && now - this.lastVisibilityRefetchAt < VISIBILITY_REFETCH_INTERVAL_MS) {
      return;
    }
    if (this.loading()) {
      return;
    }
    this.lastVisibilityRefetchAt = now;
    this.load(true);
  }

  load(force = false): void {
    if (this.loading() || (this.loaded() && !force)) {
      return;
    }
    this.loading.set(true);
    if (!this.writeFailed) {
      this.error.set(null);
    }
    const generation = this.writeGeneration;
    this.api.getGroupDisplaySettings().subscribe({
      next: (settings) => {
        this.loading.set(false);
        if (generation !== this.writeGeneration || this.saving()) {
          this.askAgain();
          return;
        }
        this.settings.set({ ...DEFAULT_SETTINGS, ...settings });
        this.loaded.set(true);
      },
      error: (err) => {
        this.loading.set(false);
        if (generation !== this.writeGeneration || this.saving()) {
          this.askAgain();
          return;
        }
        console.error('Failed to load group display settings', err);
        this.writeFailed = false;
        this.error.set('表示設定の取得に失敗しました。');
      },
    });
  }

  private askAgain(): void {
    if (this.saving()) {
      this.rereadAfterWrite = true;
      return;
    }
    this.load(true);
  }

  setShowShared(showShared: boolean, onSuccess?: () => void): void {
    this.save(this.api.saveGroupShowShared(showShared), onSuccess);
  }

  act(targetUserId: string, action: GroupPartnerPersonalAction, onSuccess?: () => void): void {
    this.save(this.api.actOnPersonalLedgerGrant(targetUserId, action), onSuccess);
  }

  private save(request: ReturnType<ApiService['saveGroupShowShared']>, onSuccess?: () => void): void {
    if (this.saving()) {
      return;
    }
    this.saving.set(true);
    this.error.set(null);
    this.writeFailed = false;
    this.writeGeneration += 1;
    request
      .pipe(finalize(() => this.saving.set(false)))
      .subscribe({
        next: (settings) => {
          this.writeGeneration += 1;
          this.settings.set({ ...DEFAULT_SETTINGS, ...settings });
          this.loaded.set(true);
          onSuccess?.();
          this.writeAnswered();
        },
        error: (err) => {
          this.writeGeneration += 1;
          console.error('Failed to change group display settings', err);
          this.writeFailed = true;
          this.error.set(err?.status === 409
            ? '表示設定が変更されています。最新の状態を読み込みました。'
            : err?.status === 403
              ? 'この操作はパートナーの承認が必要です。'
              : '表示設定の変更に失敗しました。');
          this.rereadAfterWrite = false;
          this.saving.set(false);
          this.load(true);
        },
      });
  }

  private writeAnswered(): void {
    this.saving.set(false);
    if (this.rereadAfterWrite) {
      this.rereadAfterWrite = false;
      this.load(true);
    }
  }
}
