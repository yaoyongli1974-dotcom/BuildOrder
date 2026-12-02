import { request } from './client';

export interface Plan {
  id: string;
  code: string;
  name: string;
  description: string;
  price_cents: number;
  currency: string;
  billing_period: string;
  trial_days: number;
  features: Record<string, unknown>;
  is_active: boolean;
  sort_order: number;
}

export interface Subscription {
  id: string;
  organization_id?: string | null;
  user_id?: string | null;
  plan_code: string;
  status: string;
  trial_ends_at?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  cancel_at_period_end: boolean;
  created_at: string;
}

export interface EntitlementItem {
  key: string;
  label: string;
  enabled: boolean;
  limit?: number | null;
  used?: number | null;
  unit: string;
}

export interface Entitlements {
  plan_code: string;
  plan_name: string;
  status: string;
  trial_ends_at?: string | null;
  scope: string;
  items: EntitlementItem[];
  features: Record<string, unknown>;
}

export interface SubscriptionStatus {
  subscription: Subscription | null;
  plan_code: string;
  status: string;
  trial_ends_at?: string | null;
}

export interface SubscriptionEvent {
  id: string;
  event: string;
  from_status: string;
  to_status: string;
  plan_code: string;
  detail: Record<string, unknown>;
  created_at: string;
}

function qs(params: Record<string, string | undefined>): string {
  const s = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => { if (v) s.set(k, v); });
  const out = s.toString();
  return out ? `?${out}` : '';
}

export const billingApi = {
  plans: () => request<Plan[]>('/billing/plans'),
  subscription: (organizationId?: string) =>
    request<SubscriptionStatus>(`/billing/subscription${qs({ organization_id: organizationId })}`),
  entitlements: (organizationId?: string, projectId?: string) =>
    request<Entitlements>(`/billing/entitlements${qs({ organization_id: organizationId, project_id: projectId })}`),
  usage: (organizationId?: string) =>
    request<{ scope: string; plan_code: string; status: string; metrics: Record<string, number> }>(
      `/billing/usage${qs({ organization_id: organizationId })}`),
  events: (organizationId?: string) =>
    request<SubscriptionEvent[]>(`/billing/events${qs({ organization_id: organizationId })}`),
  subscribe: (planCode: string, organizationId?: string) =>
    request<Subscription>('/billing/subscribe', {
      method: 'POST', body: { plan_code: planCode, organization_id: organizationId },
    }),
  startTrial: (planCode: string, organizationId?: string) =>
    request<Subscription>('/billing/trial', {
      method: 'POST', body: { plan_code: planCode, organization_id: organizationId },
    }),
  cancel: (organizationId?: string) =>
    request<Subscription>(`/billing/cancel${qs({ organization_id: organizationId })}`, { method: 'POST' }),
};
