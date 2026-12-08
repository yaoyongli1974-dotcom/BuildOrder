import { request } from './client';

/** 后端金额字段统一为整数分；前端只做展示换算，不参与计算。 */
export interface Order {
  id: string;
  order_no: string;
  user_id: string;
  organization_id?: string | null;
  plan_code: string;
  status: string;
  currency: string;
  subtotal_cents: number;
  discount_cents: number;
  total_cents: number;
  quantity: number;
  provider: string;
  expires_at?: string | null;
  paid_at?: string | null;
  canceled_at?: string | null;
  created_at: string;
}

export interface Payment {
  id: string;
  payment_no: string;
  order_no: string;
  provider: string;
  status: string;
  amount_cents: number;
  currency: string;
  refunded_cents: number;
  paid_at?: string | null;
  failure_reason: string;
  checkout: Record<string, unknown>;
}

export interface Refund {
  id: string;
  refund_no: string;
  payment_no: string;
  order_no: string;
  amount_cents: number;
  currency: string;
  status: string;
  reason: string;
  provider: string;
  provider_refund_no?: string | null;
  requested_by: string;
  processed_at?: string | null;
  failure_reason: string;
  created_at: string;
}

export interface LedgerEntry {
  id: string;
  entry_type: string;
  direction: string;
  amount_cents: number;
  currency: string;
  order_id?: string | null;
  payment_id?: string | null;
  refund_id?: string | null;
  subscription_id?: string | null;
  actor_id: string;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface Reconciliation {
  orders_by_status: Record<string, number>;
  payments_by_status: Record<string, number>;
  refunds_by_status: Record<string, number>;
  paid_cents: number;
  refunded_cents: number;
  net_cents: number;
  ledger_paid_cents: number;
  ledger_refunded_cents: number;
  paid_ledger_mismatch: boolean;
  refund_ledger_mismatch: boolean;
  paid_orders_without_payment: string[];
  succeeded_payments_without_ledger: string[];
  succeeded_refunds_without_ledger: string[];
  over_refunded_payments: string[];
  unknown_refunds: string[];
  ai_settled_cost_micros: number;
  consistent: boolean;
}

export const commerceApi = {
  providers: () =>
    request<{ providers: string[]; mode: string; note: string }>('/commerce/providers'),
  orders: () => request<Order[]>('/commerce/orders'),
  order: (orderNo: string) => request<Order>(`/commerce/orders/${orderNo}`),
  createOrder: (payload: {
    plan_code: string; quantity: number; provider: string; idempotency_key?: string;
  }) => request<Order>('/commerce/orders', { method: 'POST', body: payload }),
  cancelOrder: (orderNo: string) =>
    request<Order>(`/commerce/orders/${orderNo}/cancel`, { method: 'POST' }),
  payments: (orderNo: string) =>
    request<Payment[]>(`/commerce/orders/${orderNo}/payments`),
  createPayment: (orderNo: string, provider: string) =>
    request<Payment>(`/commerce/orders/${orderNo}/payments`, {
      method: 'POST', body: { provider },
    }),
  payment: (paymentNo: string) => request<Payment>(`/commerce/payments/${paymentNo}`),
  refunds: (paymentNo: string) =>
    request<Refund[]>(`/commerce/payments/${paymentNo}/refunds`),
  createRefund: (paymentNo: string, amountCents: number, reason: string) =>
    request<Refund>(`/commerce/payments/${paymentNo}/refunds`, {
      method: 'POST', body: { amount_cents: amountCents, reason },
    }),
  reconciliation: () => request<Reconciliation>('/commerce/admin/reconciliation'),
  ledger: (limit = 100) => request<LedgerEntry[]>(`/commerce/admin/ledger?limit=${limit}`),
};
