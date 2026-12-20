import { Injectable, inject, signal } from '@angular/core';
import { finalize } from 'rxjs';

import { PaymentCardOption, PaymentFlowApiService } from './payment-flow-api.service';

@Injectable({
  providedIn: 'root',
})
export class CardOptionsService {
  private readonly paymentFlowApi = inject(PaymentFlowApiService);
  private readonly list = signal<readonly PaymentCardOption[] | null>(null);
  private readonly failure = signal(false);
  private pending = false;
  private generation = 0;

  readonly options = this.list.asReadonly();
  readonly failed = this.failure.asReadonly();

  ensureLoaded(): void {
    if (this.list() !== null || this.pending) {
      return;
    }
    const asked = ++this.generation;
    this.pending = true;
    this.failure.set(false);
    this.paymentFlowApi.getPaymentCards().pipe(
      finalize(() => {
        if (asked === this.generation) {
          this.pending = false;
        }
      }),
    ).subscribe({
      next: (options) => {
        if (asked !== this.generation) return;
        this.list.set(Array.isArray(options) ? options : []);
      },
      error: () => {
        if (asked !== this.generation) return;
        this.failure.set(true);
      },
    });
  }
}
