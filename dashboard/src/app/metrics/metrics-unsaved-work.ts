import { Injectable, computed, signal } from '@angular/core';

export interface LedgerUnsavedSource {
  editedRowIds: () => readonly string[];
  typedEntry: () => boolean;
  receipt: () => boolean;
  writing: () => boolean;
}

@Injectable()
export class MetricsUnsavedWork {
  private readonly ledger = signal<LedgerUnsavedSource | null>(null);

  readonly editedRowIds = computed(() => this.ledger()?.editedRowIds() ?? []);
  readonly typedEntry = computed(() => this.ledger()?.typedEntry() ?? false);
  readonly receipt = computed(() => this.ledger()?.receipt() ?? false);
  readonly writing = computed(() => this.ledger()?.writing() ?? false);

  attach(source: LedgerUnsavedSource): void {
    this.ledger.set(source);
  }

  detach(source: LedgerUnsavedSource): void {
    if (this.ledger() === source) {
      this.ledger.set(null);
    }
  }
}
