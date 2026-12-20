import { Injectable, computed, effect, inject, signal, untracked } from '@angular/core';
import { finalize } from 'rxjs';

import { ApiService } from '../core/api';
import { CardOptionsService } from '../core/card-options.service';
import { DashboardScopeKey } from '../core/dashboard-model';
import { DashboardService } from '../core/dashboard.service';
import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { today as currentDate } from '../shared/calendar';
import { merchantProblem } from '../shared/merchant-name';
import { LedgerWrites, writtenMonths } from './ledger-writes';
import { MetricsConditionsService } from './metrics-conditions';
import {
  ManualEntry,
  afterRegistered,
  amountMessage,
  amountProblem,
  canRegister,
  createPayload,
  followConditions,
  initialEntry,
  localDateTimeValue,
  merchantMessage,
  onAnOfferedCard,
  onOfferedCard,
  refusedText,
  registeredText,
  stillAsSent,
  withoutSharedLedger,
} from './manual-entry-rules';

export interface ManualEntryOutcome {
  text: string;
  failed: boolean;
}

type TouchableField = 'merchant' | 'amount';

@Injectable()
export class ManualEntryDraft {
  private readonly api = inject(ApiService);
  private readonly dashboard = inject(DashboardService);
  private readonly conditions = inject(MetricsConditionsService);
  private readonly display = inject(GroupDisplaySettingsService);
  private readonly ledger = inject(LedgerWrites);
  private readonly cards = inject(CardOptionsService);

  private readonly state = signal<ManualEntry>(
    initialEntry(this.conditions.month(), this.conditions.displayScope()),
  );
  private readonly touched = signal<Record<TouchableField, boolean>>({ merchant: false, amount: false });
  private readonly submitAttempted = signal(false);
  private readonly inFlight = signal(false);
  private readonly lastOutcome = signal<ManualEntryOutcome | null>(null);
  private readonly idempotencyKey = signal(newIdempotencyKey());

  readonly entry = this.state.asReadonly();
  readonly sending = this.inFlight.asReadonly();
  readonly outcome = this.lastOutcome.asReadonly();
  readonly typed = computed(() => {
    const entry = this.state();
    return entry.merchant.trim() !== '' || entry.amount !== 0;
  });

  readonly cardsReady = computed(() => onAnOfferedCard(this.state(), this.cards.options()));

  readonly merchantError = computed(() => (
    this.touched().merchant || this.submitAttempted() ? merchantMessage(merchantProblem(this.state().merchant)) : ''
  ));
  readonly amountError = computed(() => (
    this.touched().amount || this.submitAttempted() ? amountMessage(amountProblem(this.state().amount)) : ''
  ));

  constructor() {
    effect(() => {
      const month = this.conditions.month();
      const displayScope = this.conditions.displayScope();
      this.state.update((entry) => followConditions(entry, month, displayScope));
    }, { allowSignalWrites: true });

    effect(() => {
      const cards = this.cards.options();
      if (cards !== null) {
        this.state.update((entry) => onOfferedCard(entry, cards));
      }
    }, { allowSignalWrites: true });

    effect(() => {
      if (!this.display.showShared()) {
        const entry = untracked(() => this.state());
        if (entry.scope === 'share' && entry.scopeChosen) {
          this.lastOutcome.set({ text: '共有を表示しない設定になったため、選んでいた共有は自分へ動かしました。', failed: false });
        }
        this.state.update(withoutSharedLedger);
      }
    }, { allowSignalWrites: true });
  }

  setField<Field extends 'merchant' | 'cardId' | 'category'>(field: Field, value: ManualEntry[Field]): void {
    this.edit((entry) => ({ ...entry, [field]: value }));
  }

  setUsageDate(value: string): void {
    this.edit((entry) => ({ ...entry, usageDate: value, dateChosen: true }));
  }

  setAmount(value: string | number): void {
    this.edit((entry) => ({ ...entry, amount: Number(value) }));
  }

  chooseScope(scope: DashboardScopeKey): void {
    this.edit((entry) => ({ ...entry, scope, scopeChosen: true }));
  }

  setAdvance(advance: boolean): void {
    this.edit((entry) => ({
      ...entry,
      advance,
      payerUserId: advance && !entry.payerUserId ? this.display.selfUserId() : entry.payerUserId,
    }));
  }

  setPayer(userId: string): void {
    this.edit((entry) => ({ ...entry, payerUserId: userId }));
  }

  touch(field: TouchableField): void {
    this.touched.update((touched) => ({ ...touched, [field]: true }));
  }

  setCurrentTime(): void {
    this.setUsageDate(localDateTimeValue(currentDate()));
  }

  discard(): void {
    this.state.set(onOfferedCard(initialEntry(this.conditions.month(), this.conditions.displayScope()), this.cards.options() ?? []));
    this.idempotencyKey.set(newIdempotencyKey());
    this.clearMarks();
    this.lastOutcome.set(null);
  }

  register(): void {
    this.submitAttempted.set(true);
    const entry = this.state();
    if (!canRegister(entry) || !onAnOfferedCard(entry, this.cards.options()) || this.inFlight()) return;
    this.inFlight.set(true);
    this.lastOutcome.set(null);
    this.api.createManualTransaction(createPayload(entry, this.display.selfUserId()), this.idempotencyKey()).pipe(
      finalize(() => this.inFlight.set(false)),
    ).subscribe({
      next: () => {
        this.idempotencyKey.set(newIdempotencyKey());
        const changedSince = !stillAsSent(entry, this.state());
        if (!changedSince) {
          this.state.update((current) => afterRegistered(current, this.conditions.displayScope()));
          this.clearMarks();
        }
        this.lastOutcome.set({ text: registeredText(entry, changedSince), failed: false });
        this.ledger.land(writtenMonths([entry.usageDate]));
      },
      error: (error: { error?: { detail?: unknown } } | null) => {
        const changedSince = !stillAsSent(entry, this.state());
        this.lastOutcome.set({ text: refusedText(entry, changedSince, error?.error?.detail), failed: true });
        this.dashboard.notifyChangesFailed();
      },
    });
  }

  private edit(change: (entry: ManualEntry) => ManualEntry): void {
    this.state.update(change);
    this.lastOutcome.set(null);
  }

  private clearMarks(): void {
    this.touched.set({ merchant: false, amount: false });
    this.submitAttempted.set(false);
  }
}

function newIdempotencyKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}
