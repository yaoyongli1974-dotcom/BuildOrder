import { request } from './client';
import type {
  Category,
  CategoryInput,
  DocumentDetail,
  DocumentMeta,
  DocumentVersion,
  ImportPreview,
  Page,
  StructureNode,
  StructureNodeInput,
  ValidationIssue, MigrationPreview, DocumentMigration, BatchAssessment,
  MigrationJob, MigrationJobDetail,
} from '../types/api';

export const structuresApi = {
  list: (projectId: string) =>
    request<StructureNode[]>(`/projects/${projectId}/structure`),

  create: (projectId: string, payload: StructureNodeInput) =>
    request<StructureNode>(`/projects/${projectId}/structure`, { method: 'POST', body: payload }),

  update: (nodeId: string, payload: StructureNodeInput) =>
    request<StructureNode>(`/structure/${nodeId}`, { method: 'PATCH', body: payload }),

  remove: (nodeId: string) =>
    request<{ message: string }>(`/structure/${nodeId}`, { method: 'DELETE' }),

  reorder: (projectId: string, nodeIds: string[]) =>
    request<StructureNode[]>(`/projects/${projectId}/structure/reorder`, {
      method: 'POST',
      body: { node_ids: nodeIds },
    }),
};

export const categoriesApi = {
  list: (projectId: string) => request<Category[]>(`/projects/${projectId}/categories`),

  create: (projectId: string, payload: CategoryInput) =>
    request<Category>(`/projects/${projectId}/categories`, { method: 'POST', body: payload }),

  update: (id: string, payload: CategoryInput) =>
    request<Category>(`/categories/${id}`, { method: 'PATCH', body: payload }),

  remove: (id: string) =>
    request<{ message: string }>(`/categories/${id}`, { method: 'DELETE' }),
};

export interface DocumentQuery {
  category_id?: string;
  status?: string;
  search?: string;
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

export const documentsApi = {
  list: (projectId: string, query: DocumentQuery = {}) =>
    request<Page<DocumentMeta>>(
      `/projects/${projectId}/documents${toQuery({ ...query })}`,
    ),

  create: (
    projectId: string,
    payload: {
      category_id?: string | null;
      template_version_id: string;
      title: string;
      code?: string;
      structure_node_id?: string | null;
    },
  ) => request<DocumentMeta>(`/projects/${projectId}/documents`, { method: 'POST', body: payload }),

  get: (id: string) => request<DocumentDetail>(`/documents/${id}`),

  patch: (id: string, payload: { title?: string; code?: string; status?: string; structure_node_id?: string | null }) =>
    request<DocumentMeta>(`/documents/${id}`, { method: 'PATCH', body: payload }),

  remove: (id: string) => request<{ message: string }>(`/documents/${id}`, { method: 'DELETE' }),

  save: (
    id: string,
    payload: {
      version: number;
      data: Record<string, unknown>;
      cells: Record<string, unknown>;
      status?: string;
      reason?: string;
      change_summary?: string;
    },
  ) =>
    request<{
      document: DocumentMeta;
      created_new_version: boolean;
      message: string;
    }>(`/documents/${id}/save`, { method: 'POST', body: payload }),

  validate: (id: string) =>
    request<{ valid: boolean; issues: ValidationIssue[]; error_count?: number; warning_count?: number }>(`/documents/${id}/validate`, {
      method: 'POST',
    }),

  previewMigration: (id: string, targetVersionId: string, mapping: Record<string, unknown>) =>
    request<MigrationPreview>(`/documents/${id}/migrations/preview`, {
      method: 'POST',
      body: { target_template_version_id: targetVersionId, mapping },
    }),

  migrate: (id: string, payload: {
    target_template_version_id: string;
    mapping: Record<string, unknown>;
    expected_version: number;
    reason?: string;
  }) => request<DocumentMigration>(`/documents/${id}/migrations`, { method: 'POST', body: payload }),

  migrations: (id: string) => request<DocumentMigration[]>(`/documents/${id}/migrations`),

  assessBatch: (projectId: string, payload: {
    target_template_version_id: string;
    document_ids?: string[];
    mapping?: Record<string, unknown>;
  }) => request<BatchAssessment>(`/projects/${projectId}/migrations/assess`, {
    method: 'POST', body: payload,
  }),

  createMigrationJob: (projectId: string, payload: {
    target_template_version_id: string;
    document_ids?: string[];
    mapping?: Record<string, unknown>;
    idempotency_key?: string;
    timeout_seconds?: number;
    auto_start?: boolean;
  }) => request<{ job: MigrationJob }>(`/projects/${projectId}/migration-jobs`, {
    method: 'POST', body: payload,
  }),

  migrationJobs: (projectId: string) =>
    request<MigrationJob[]>(`/projects/${projectId}/migration-jobs`),

  migrationJob: (jobId: string, itemPage = 1, itemPageSize = 50) =>
    request<MigrationJobDetail>(
      `/migration-jobs/${jobId}?item_page=${itemPage}&item_page_size=${itemPageSize}`,
    ),

  runMigrationJob: (jobId: string) =>
    request<{ job: MigrationJob }>(`/migration-jobs/${jobId}/run`, { method: 'POST' }),

  retryMigrationJob: (jobId: string) =>
    request<{ job: MigrationJob }>(`/migration-jobs/${jobId}/retry`, { method: 'POST' }),

  cancelMigrationJob: (jobId: string) =>
    request<{ job: MigrationJob }>(`/migration-jobs/${jobId}/cancel`, { method: 'POST' }),

  versions: (id: string) => request<DocumentVersion[]>(`/documents/${id}/versions`),

  restore: (id: string, versionId: string) =>
    request<DocumentMeta>(`/documents/${id}/restore/${versionId}`, { method: 'POST' }),

  copy: (
    id: string,
    payload: { target_project_id?: string; target_category_id?: string; title?: string },
  ) => request<DocumentMeta>(`/documents/${id}/copy`, { method: 'POST', body: payload }),

  move: (id: string, payload: { category_id?: string | null; structure_node_id?: string | null }) =>
    request<DocumentMeta>(`/documents/${id}/move`, { method: 'POST', body: payload }),

  batch: (payload: {
    document_ids: string[];
    target_category_id?: string;
    status?: string;
  }) => request<{ message: string }>('/documents/batch', { method: 'POST', body: payload }),

  previewImport: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<ImportPreview>('/documents/import/preview', { method: 'POST', body: form });
  },

  importXlsx: (payload: {
    file: File;
    project_id: string;
    template_version_id: string;
    title: string;
    category_id?: string;
    rows: number;
    cols: number;
  }) => {
    const form = new FormData();
    form.append('file', payload.file);
    form.append('project_id', payload.project_id);
    form.append('template_version_id', payload.template_version_id);
    form.append('title', payload.title);
    if (payload.category_id) form.append('category_id', payload.category_id);
    form.append('rows', String(payload.rows));
    form.append('cols', String(payload.cols));
    return request<DocumentMeta>('/documents/import/xlsx', { method: 'POST', body: form });
  },
};
