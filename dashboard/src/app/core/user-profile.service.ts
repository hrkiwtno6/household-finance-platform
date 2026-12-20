import { Injectable, computed, inject, signal } from '@angular/core';
import { finalize } from 'rxjs';
import { ApiService, UserProfileItem, UserProfileUpsertPayload } from './api';
import { GroupDisplaySettingsService } from './group-display-settings.service';
import { PaymentScheduleParticipants } from './payment-flow-api.service';

interface Person {
  display_name: string;
  avatar_url: string | null;
}

const DEFAULT_PROFILE: UserProfileItem = {
  display_name: '自分',
  group_name: 'default',
  user_name: '自分',
  icon_image_base64: null,
  user_icon_image_base64: null,
  updated_at: null,
};

@Injectable({
  providedIn: 'root',
})
export class UserProfileService {
  private requested = false;
  readonly profile = signal<UserProfileItem>(DEFAULT_PROFILE);
  readonly loading = signal(false);
  readonly saving = signal(false);
  private saveGeneration = 0;
  private rereadAfterSave = false;
  private askSeq = 0;
  private nameFromSeq = 0;
  private saveFailed = false;
  readonly error = signal<string | null>(null);
  readonly avatarSrc = computed(() => this.profile().user_icon_image_base64 || this.profile().icon_image_base64 || '/avatars/man.svg');

  private readonly people = signal<ReadonlyMap<string, Person>>(new Map());

  private readonly scheduleSelfId = signal<string | null>(null);

  private readonly display = inject(GroupDisplaySettingsService);

  constructor(private readonly api: ApiService) {}

  applyScheduleParticipants(participants: PaymentScheduleParticipants, asked: number = this.saveGeneration, order: number = this.readAsked()): void {
    const stale = asked !== this.saveGeneration || this.saving();
    this.scheduleSelfId.set(participants.me.user_id);
    const everyone = stale ? (participants.others ?? []) : [participants.me, ...(participants.others ?? [])];
    this.people.update((current) => {
      const next = new Map(current);
      for (const person of everyone) {
        next.set(person.user_id, {
          display_name: person.display_name,
          avatar_url: person.avatar_url,
        });
      }
      return next;
    });
    if (stale) return;
    if (order <= this.nameFromSeq) return;
    this.nameFromSeq = order;
    this.profile.update((current) => ({
      ...current,
      display_name: participants.me.display_name,
      user_name: participants.me.display_name,
      user_icon_image_base64: participants.me.avatar_url,
    }));
  }

  private readonly directory = computed<ReadonlyMap<string, Person>>(() => {
    const combined = new Map<string, Person>();
    for (const member of this.display.members()) {
      combined.set(member.user_id, { display_name: member.display_name, avatar_url: null });
    }
    const profile = this.profile();
    const selfId = this.display.selfUserId();
    combined.set(selfId, {
      display_name: profile.display_name || profile.user_name,
      avatar_url: profile.user_icon_image_base64 || profile.icon_image_base64 || null,
    });
    for (const [userId, person] of this.people()) {
      const known = combined.get(userId);
      combined.set(userId, {
        display_name: person.display_name || known?.display_name || userId,
        avatar_url: person.avatar_url ?? known?.avatar_url ?? null,
      });
    }
    const own: Person = {
      display_name: profile.display_name || profile.user_name,
      avatar_url: profile.user_icon_image_base64 || profile.icon_image_base64 || null,
    };
    combined.set(selfId, own);
    const scheduleSelf = this.scheduleSelfId();
    if (scheduleSelf !== null) {
      combined.set(scheduleSelf, own);
    }
    return combined;
  });

  ensureLoaded(): void {
    if (this.requested) {
      return;
    }
    this.requested = true;
    this.load();
  }

  readAsked(): number {
    return ++this.askSeq;
  }

  savesAsked(): number {
    return this.saveGeneration;
  }

  private askAgain(): void {
    if (this.saving()) {
      this.rereadAfterSave = true;
      return;
    }
    this.load();
  }

  load(): void {
    if (this.loading()) {
      return;
    }
    this.loading.set(true);
    if (!this.saveFailed) {
      this.error.set(null);
    }
    const generation = this.saveGeneration;
    const order = this.readAsked();
    this.api.getUserProfile().subscribe({
      next: (profile) => {
        this.loading.set(false);
        if (generation !== this.saveGeneration || this.saving()) {
          this.askAgain();
          return;
        }
        if (order > this.nameFromSeq) {
          this.profile.set({ ...DEFAULT_PROFILE, ...profile });
          this.nameFromSeq = order;
        } else {
          this.profile.update((current) => ({
            ...DEFAULT_PROFILE,
            ...profile,
            display_name: current.display_name,
            user_name: current.user_name,
            icon_image_base64: current.icon_image_base64,
            user_icon_image_base64: current.user_icon_image_base64,
          }));
        }
      },
      error: (err) => {
        this.loading.set(false);
        if (generation !== this.saveGeneration || this.saving()) {
          this.askAgain();
          return;
        }
        console.error('Failed to load user profile', err);
        this.saveFailed = false;
        this.error.set('ユーザ情報の取得に失敗しました。');
      },
    });
  }

  save(payload: UserProfileUpsertPayload, onSuccess?: (profile: UserProfileItem) => void): void {
    if (this.saving()) {
      return;
    }
    this.saving.set(true);
    this.error.set(null);
    this.saveFailed = false;
    this.saveGeneration += 1;
    this.api.saveUserProfile(payload)
      .pipe(finalize(() => this.saving.set(false)))
      .subscribe({
        next: (profile) => {
          this.saveGeneration += 1;
          const nextProfile = { ...DEFAULT_PROFILE, ...profile };
          this.profile.set(nextProfile);
          onSuccess?.(nextProfile);
          this.saveAnswered();
        },
        error: (err) => {
          this.saveGeneration += 1;
          console.error('Failed to save user profile', err);
          this.saveFailed = true;
          this.error.set('ユーザ情報の保存に失敗しました。');
          this.saveAnswered();
        },
      });
  }

  private saveAnswered(): void {
    this.saving.set(false);
    if (this.rereadAfterSave) {
      this.rereadAfterSave = false;
      this.load();
    }
  }

  displayName(person: string): string {
    const known = this.directory().get(person);
    if (known?.display_name) {
      return known.display_name;
    }
    return person === this.display.selfUserId()
      ? this.profile().display_name || this.profile().user_name
      : person;
  }

  avatarFor(person: string): string {
    const known = this.directory().get(person);
    if (known?.avatar_url) {
      return known.avatar_url;
    }
    return person === this.display.selfUserId() ? '/avatars/man.svg' : '/avatars/woman.svg';
  }

  slotOf(person: string): number {
    if (person === this.display.selfUserId()) {
      return 0;
    }
    const others = this.display.members().map((member) => member.user_id);
    const index = others.indexOf(person);
    return index < 0 ? others.length + 1 : index + 1;
  }
}
