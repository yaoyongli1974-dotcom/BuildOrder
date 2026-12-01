import { request } from './client';
import type { Page, TemplateMeta, TemplateVersion } from '../types/api';

export interface TemplateQuery {
  search?: string;
  status?: string;
  page?: number;
  page_size?: number;
}

function toQuery(params: Record<string, string | number | undefined>): string {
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
      change_summary?: string;
      publish?: boolean;
    },
  ) => request<TemplateVersion>(`/templates/${id}/versions`, { method: 'POST', body: payload }),

  publish: (id: string, versionId: string) =>
    request<TemplateVersion>(`/templates/${id}/publish?version_id=${encodeURIComponent(versionId)}`, {
      method: 'POST',
    }),
};
