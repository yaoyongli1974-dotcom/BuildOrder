import { request } from './client';
import type {
  Page,
  ProjectStandardBinding,
  StandardApplicability,
  StandardMeta,
  StandardSet,
  StandardSetSummary,
  StandardVersion,
} from '../types/api';

export interface StandardQuery {
  search?: string;
  category?: string;
  region_code?: string;
  professional?: string;
  verification_state?: string;
  status?: string;
  page?: number;
  page_size?: number;
}

const qs = (params: Record<string, unknown>) => {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') sp.set(k, String(v));
  });
  const s = sp.toString();
  return s ? `?${s}` : '';
};

export const standardsApi = {
  list: (query: StandardQuery = {}) =>
    request<Page<StandardMeta>>(`/standards${qs({ ...query })}`),

  get: (id: string) => request<StandardMeta>(`/standards/${id}`),

  create: (payload: Partial<StandardMeta> & { code: string; name: string }) =>
    request<StandardMeta>('/standards', { method: 'POST', body: payload }),

  update: (id: string, payload: Partial<StandardMeta>) =>
    request<StandardMeta>(`/standards/${id}`, { method: 'PATCH', body: payload }),

  versions: (id: string) => request<StandardVersion[]>(`/standards/${id}/versions`),

  addVersion: (id: string, payload: { version_label: string; notes?: string }) =>
    request<StandardVersion>(`/standards/${id}/versions`, { method: 'POST', body: payload }),

  publishVersion: (id: string, versionId: string) =>
    request<StandardVersion>(`/standards/${id}/versions/${versionId}:publish`, { method: 'POST' }),

  applicability: (id: string) =>
    request<StandardApplicability[]>(`/standards/${id}/applicability`),

  addApplicability: (
    id: string,
    payload: { engineering_type?: string; professional?: string; mandatory?: boolean; note?: string },
  ) => request<StandardApplicability>(`/standards/${id}/applicability`, { method: 'POST', body: payload }),
};

export const standardSetsApi = {
  list: (query: { region_code?: string; professional?: string; status?: string; search?: string } = {}) =>
    request<StandardSetSummary[]>(`/standard-sets${qs(query)}`),

  get: (id: string) => request<StandardSet>(`/standard-sets/${id}`),

  create: (payload: {
    code: string;
    name: string;
    region_code?: string;
    professional?: string;
    engineering_type?: string;
    description?: string;
    members: Array<{ standard_code: string; standard_name?: string; standard_id?: string | null; mandatory?: boolean; sort_order?: number; note?: string }>;
  }) => request<StandardSet>('/standard-sets', { method: 'POST', body: payload }),

  publish: (id: string) => request<StandardSet>(`/standard-sets/${id}:publish`, { method: 'POST' }),

  bindProject: (projectId: string, payload: { standard_set_id?: string | null; region_code?: string; professional_category?: string }) =>
    request<ProjectStandardBinding>(`/projects/${projectId}/standard-binding`, { method: 'PUT', body: payload }),

  projectSet: (projectId: string) =>
    request<StandardSet | null>(`/projects/${projectId}/standard-set`),
};
