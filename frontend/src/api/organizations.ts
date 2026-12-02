import { request } from './client';
import type { Organization, OrganizationMember } from '../types/api';

export const organizationsApi = {
  list: () => request<Organization[]>('/organizations'),

  create: (payload: { name: string; code: string; plan?: string }) =>
    request<Organization>('/organizations', { method: 'POST', body: payload }),

  members: (organizationId: string) =>
    request<OrganizationMember[]>(`/organizations/${organizationId}/members`),

  addMember: (organizationId: string, payload: {
    user_id: string;
    role: string;
    direct?: boolean;
  }) => request<{ id: string; status: string; invitation_token?: string | null }>(
    `/organizations/${organizationId}/members`, { method: 'POST', body: payload },
  ),

  updateMember: (organizationId: string, memberId: string, payload: {
    role: string;
    status?: string;
  }) => request<OrganizationMember>(`/organizations/${organizationId}/members/${memberId}`, {
    method: 'PATCH', body: payload,
  }),

  quota: (organizationId: string) => request<{
    organization_id: string;
    configured: boolean;
    usage: Record<string, number>;
    policy: Record<string, unknown> | null;
  }>(`/organizations/${organizationId}/quota`),

  setQuota: (organizationId: string, payload: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/organizations/${organizationId}/quota`, {
      method: 'PUT', body: payload,
    }),

  usage: (organizationId: string) =>
    request<Array<Record<string, unknown>>>(`/organizations/${organizationId}/usage`),
};
