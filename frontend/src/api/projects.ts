import { request } from './client';
import type {
  Member,
  Page,
  Project,
  ProjectCreateInput,
  ProjectUpdateInput,
} from '../types/api';

export interface ProjectQuery {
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

export const projectsApi = {
  list: (query: ProjectQuery = {}) =>
    request<Page<Project>>(`/projects${toQuery({ ...query })}`),

  get: (id: string) => request<Project>(`/projects/${id}`),

  create: (payload: ProjectCreateInput) =>
    request<Project>('/projects', { method: 'POST', body: payload }),

  update: (id: string, payload: ProjectUpdateInput) =>
    request<Project>(`/projects/${id}`, { method: 'PATCH', body: payload }),

  archive: (id: string) =>
    request<Project>(`/projects/${id}/archive`, { method: 'POST' }),

  unarchive: (id: string) =>
    request<Project>(`/projects/${id}/unarchive`, { method: 'POST' }),

  remove: (id: string) => request<{ message: string }>(`/projects/${id}`, { method: 'DELETE' }),

  listMembers: (projectId: string) => request<Member[]>(`/projects/${projectId}/members`),

  addMember: (projectId: string, userId: string, role: Member['role']) =>
    request<Member>(`/projects/${projectId}/members`, {
      method: 'POST',
      body: { user_id: userId, role },
    }),

  updateMember: (projectId: string, memberId: string, role: Member['role'], permissions?: Record<string, boolean>) =>
    request<Member>(`/projects/${projectId}/members/${memberId}`, {
      method: 'PATCH',
      body: { role, ...(permissions ? { permissions } : {}) },
    }),

  removeMember: (projectId: string, memberId: string) =>
    request<{ message: string }>(`/projects/${projectId}/members/${memberId}`, { method: 'DELETE' }),
};
