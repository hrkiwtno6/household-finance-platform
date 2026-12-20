import { HttpClient } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';
import { apiUrl } from './api-base-url';
import { TransactionSummary } from './api';

export interface PaymentCardOption {
  card_id: string;
  label: string;
  display_name: string;
  is_default: boolean;
}

export interface PaymentStatusItem {
  payment_id: string;
  status: 'paid' | 'unpaid';
  updated_at: string;
}

export interface PaymentScheduleParticipant {
  user_id: string;
  group_id: string;
  display_name: string;
  avatar_url: string | null;
}

export interface PaymentScheduleDepositInstruction {
  person: string;
  label: string;
  shared_amount: number;
  personal_amount: number;
  advance_amount: number;
  required_amount: number;
}

export interface PaymentScheduleRentShare {
  user_id: string;
  ratio_bp: number;
  amount: number;
}

export interface PaymentScheduleRent {
  property_id: string;
  property_name: string;
  rent_amount: number;
  shares: PaymentScheduleRentShare[];
}

export interface PaymentScheduleItem {
  payment_id: string;
  kind?: 'card' | 'rent';
  rent?: PaymentScheduleRent | null;
  card_id: string;
  card_name: string;
  withdrawal_date: string;
  account_name: string;
  account_alias: string;
  shared_total: number;
  personal_total: number;
  required_total: number;
  transaction_count: number;
  status: 'paid' | 'unpaid';
  schedule_status: 'completed' | 'overdue' | 'soon' | 'upcoming' | 'unconfirmed';
  deposit_instructions: PaymentScheduleDepositInstruction[];
}

export interface PaymentScheduleParticipants {
  me: PaymentScheduleParticipant;
  others: PaymentScheduleParticipant[];
}

export interface PaymentScheduleResponse {
  generated_at: string;
  participants: PaymentScheduleParticipants;
  months: Array<{
    month: string;
    payments: PaymentScheduleItem[];
  }>;
}

@Injectable({
  providedIn: 'root',
})
export class PaymentFlowApiService {
  constructor(private readonly http: HttpClient) {}

  getPaymentCards(): Observable<PaymentCardOption[]> {
    return this.http.get<PaymentCardOption[]>(apiUrl('/payment-flow/cards'));
  }

  getPaymentStatuses(): Observable<PaymentStatusItem[]> {
    return this.http.get<PaymentStatusItem[]>(apiUrl('/payment-flow/statuses'));
  }

  getPaymentSchedule(fromMonth: string, toMonth: string): Observable<PaymentScheduleResponse> {
    return this.http.get<PaymentScheduleResponse>(apiUrl('/dashboard/payment-schedule'), {
      params: { from: fromMonth, to: toMonth },
    });
  }

  getPaymentHistory(): Observable<PaymentScheduleResponse> {
    return this.http.get<PaymentScheduleResponse>(apiUrl('/dashboard/payment-history'));
  }

  getPaymentTransactions(paymentId: string): Observable<TransactionSummary> {
    return this.http.get<TransactionSummary>(
      apiUrl(`/payment-flow/payments/${encodeURIComponent(paymentId)}/transactions`),
    );
  }

  updatePaymentStatus(paymentId: string, status: PaymentStatusItem['status']): Observable<PaymentStatusItem> {
    return this.http.put<PaymentStatusItem>(
      apiUrl(`/payment-flow/statuses/${encodeURIComponent(paymentId)}`),
      { status },
    );
  }
}
