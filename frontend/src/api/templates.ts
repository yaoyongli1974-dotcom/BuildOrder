import { request } from './client';
import type { Page, TemplateMeta, TemplateReview, TemplateVersion } from '../types/api';

export interface TemplateQuery {
  search?: string;
  status?: string;
  category?: string;
  professional_type?: string;
  region?: string;
  standard_version?: string;
  document_type?: string;
  project_type?: string;
  tag?: string;
  stage?: string;
  document_category?: string;
  effective_only?: boolean;
  sort?: string;
  order?: 'asc' | 'desc';
  page?: number;
  page_size?: number;
}

export interface TemplateMetaOptions {
  categories: string[];
  professional_types: string[];
  regions: string[];
  standard_versions: string[];
  document_types: string[];
  project_types: string[];
  tags: string[];
  stages: string[];
  document_categories: string[];
  statuses: string[];
}

function toQuery(params: Record<string, string | number | boolean | undefined>): string {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== '') search.set(key, String(value));
  });
  const s = search.toString();
  return s ? `?${s}` : '';
}

export type TemplateInput = {
  template_code: string;
  template_name: string;
  category?: string;
  professional_type?: string;
  applicable_region?: string;
  standard_reference?: string;
  source_note?: string;
  description?: string;
  document_type?: string;
  project_type?: string;
  standard_code?: string;
  standard_name?: string;
  standard_version?: string;
  standard_effective_date?: string | null;
  standard_expiry_date?: string | null;
  keywords?: string;
  applicable_scope?: string;
  visibility?: 'public' | 'private';
  formulas?: Record<string, string>;
  field_schema: Record<string, unknown>;
  table_layout: Record<string, unknown>;
  validation_rules?: Record<string, unknown>;
  print_config?: Record<string, unknown>;
  publish?: boolean;
};

export const templatesApi = {
  list: (query: TemplateQuery = {}) =>
    request<Page<TemplateMeta>>(`/templates${toQuery({ ...query })}`),

  get: (id: string) =>
    request<{ template: TemplateMeta; versions: TemplateVersion[] }>(`/templates/${id}`),

  meta: () => request<TemplateMetaOptions>('/templates/meta'),

  create: (payload: TemplateInput) =>
    request<TemplateMeta>('/templates', { method: 'POST', body: payload }),

  validate: (payload: TemplateInput) =>
    request<{ valid: boolean; errors: string[]; warnings: string[] }>('/templates/validate', {
      method: 'POST',
      body: payload,
    }),

  createVersion: (
    id: string,
    payload: {
      field_schema: Record<string, unknown>;
      table_layout: Record<string, unknown>;
      validation_rules?: Record<string, unknown>;
      print_config?: Record<string, unknown>;
      formulas?: Record<string, string>;
      change_summary?: string;
      publish?: boolean;
    },
  ) => request<TemplateVersion>(`/templates/${id}/versions`, { method: 'POST', body: payload }),

  changeStatus: (id: string, status: string, reason = '', versionId?: string) =>
    request<TemplateMeta>(`/templates/${id}/status`, {
      method: 'PATCH',
      body: { status, reason, version_id: versionId },
    }),

  publish: (id: string, versionId: string, force = false, reason = '') =>
    request<TemplateVersion>(
      `/templates/${id}/publish?version_id=${encodeURIComponent(versionId)}&force=${force ? 'true' : 'false'}&reason=${encodeURIComponent(reason)}`,
      { method: 'POST' },
    ),

  reviews: (id: string) => request<TemplateReview[]>(`/templates/${id}/reviews`),

  submitReview: (id: string, payload: {
    version_id: string;
    reviewer_ids: string[];
    mode: 'single' | 'parallel' | 'sequential';
    required_approvals: number;
    due_hours?: number;
  }) => request<TemplateReview>(`/templates/${id}/reviews`, { method: 'POST', body: payload }),
};

export const reviewsApi = {
  tasks: (scope: 'pending' | 'done' = 'pending') =>
    request<import('../types/api').ReviewTask[]>(`/reviews/tasks?scope=${scope}`),

  get: (id: string) => request<TemplateReview>(`/reviews/${id}`),

  decide: (id: string, action: 'approve' | 'return' | 'reject', comment: string, force = false) =>
    request<TemplateReview>(`/reviews/${id}/decision`, {
      method: 'POST',
      body: { action, comment, force },
    }),

  withdraw: (id: string, reason = '') =>
    request<TemplateReview>(`/reviews/${id}/withdraw`, { method: 'POST', body: { reason } }),

  cancel: (id: string, reason = '') =>
    request<TemplateReview>(`/reviews/${id}/cancel`, { method: 'POST', body: { reason } }),

  users: (search = '') =>
    request<Array<{ id: string; username: string; full_name: string }>>(
      `/auth/users?search=${encodeURIComponent(search)}`,
    ),
};
