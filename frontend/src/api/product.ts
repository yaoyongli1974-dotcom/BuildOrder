import { request, requestBlob } from './client';

function qs(params: Record<string, string | number | boolean | undefined>): string {
  const s = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== '') s.set(k, String(v));
  });
  const out = s.toString();
  return out ? `?${out}` : '';
}

export interface WorkbenchCategory {
  id: string;
  name: string;
  code: string;
  parent_id?: string | null;
  total: number;
  completed: number;
  pending: number;
  completion_rate: number;
}

export interface Workbench {
  project_id: string;
  name: string;
  code: string;
  status: string;
  stage: string;
  project_type: string;
  basic_info: Record<string, unknown>;
  units: Record<string, string>;
  totals: Record<string, number>;
  status_counts: Record<string, number>;
  completion_rate: number;
  categories: WorkbenchCategory[];
  members: Array<{ id: string; user_id: string; username: string; full_name: string; role: string }>;
  todos: Array<{ document_id: string; title: string; status: string; updated_at: string; reason: string }>;
  recent_activity: Array<{ id: string; action: string; actor_name: string; summary: Record<string, unknown>; created_at: string }>;
  quality: { open_issues: Record<string, number>; latest_run?: Record<string, unknown> | null };
  catalog?: { code: string; version: number; applied_at: string } | null;
}

export interface CatalogItem {
  code: string;
  name: string;
  parent_code?: string;
  sort_order?: number;
  /** 每个部位应做份数；null/缺省 = 不参与计划生成 */
  required_qty?: number | null;
  /** 默认模板编码（空表示未绑定） */
  default_template_code?: string;
  /** 关联标准条文编号 */
  standard_clause_refs?: string[];
  children?: CatalogItem[];
}

export interface Catalog {
  id: string;
  code: string;
  name: string;
  version: number;
  engineering_type: string;
  description: string;
  region_code?: string;
  professional_category?: string;
  standard_id?: string | null;
  items: CatalogItem[];
  status: string;
  created_by: string;
  published_at?: string | null;
  created_at: string;
  updated_at: string;
  latest_version: number;
}

export interface QualityIssue {
  id: string;
  run_id: string;
  project_id: string;
  document_id?: string | null;
  document_title: string;
  severity: 'error' | 'warning' | 'info';
  rule_code: string;
  rule_name: string;
  field: string;
  message: string;
  suggestion: string;
  rule_version: string;
  status: string;
  created_at: string;
}

export interface QualityRun {
  id: string;
  project_id: string;
  document_id?: string | null;
  scope: string;
  status: string;
  rule_version: string;
  error_count: number;
  warning_count: number;
  info_count: number;
  checked_count: number;
  summary: Record<string, unknown>;
  created_by: string;
  finished_at?: string | null;
  created_at: string;
}

export interface QualityResult {
  run: QualityRun;
  issues: QualityIssue[];
}

export interface GenerationJob {
  id: string;
  project_id: string;
  template_version_id: string;
  category_id?: string | null;
  status: string;
  options: { count?: number; title_prefix?: string; title_start?: number };
  total_count: number;
  succeeded_count: number;
  failed_count: number;
  skipped_count: number;
  progress: number;
  error: string;
  created_at: string;
  finished_at?: string | null;
}

export interface GenerationItem {
  id: string;
  document_id?: string | null;
  title: string;
  status: string;
  error_code: string;
  error_message: string;
  attempt_count: number;
}

export interface ExportBatch {
  id: string;
  project_id: string;
  export_format: 'pdf' | 'xlsx';
  scope: Record<string, unknown>;
  status: string;
  total_count: number;
  succeeded_count: number;
  failed_count: number;
  file_name: string;
  file_size: number;
  manifest: Record<string, unknown>;
  error: string;
  created_at: string;
  finished_at?: string | null;
}

export interface Onboarding {
  steps: Array<{ key: string; label: string; completed: boolean; completed_at?: string | null }>;
  current_step: string;
  completed: boolean;
  completion_rate: number;
}

export interface AiSuggestion {
  id: string;
  project_id: string;
  document_id: string;
  field: string;
  suggestion: string;
  rationale: string;
  source: string;
  provider: string;
  status: string;
  decided_by?: string | null;
  decided_at?: string | null;
  applied_version?: number | null;
  original_value?: string;
  decision_reason?: string;
  source_ref?: Record<string, unknown>;
  model_version?: string;
  context_hash?: string;
  confidence?: number;
  created_at: string;
}

export interface AiCheckIssue {
  field: string;
  label?: string;
  code: string;
  message: string;
  severity: 'error' | 'warning' | 'info' | string;
}

export interface AiCheckResult {
  project_id: string;
  document_id: string;
  ok: boolean;
  counts: Record<string, number>;
  issues: AiCheckIssue[];
}

export const productApi = {
  workbench: (projectId: string) => request<Workbench>(`/projects/${projectId}/workbench`),
  templateUsage: (projectId: string) =>
    request<Array<Record<string, unknown>>>(`/projects/${projectId}/template-usage`),

  catalogs: (params: { search?: string; engineering_type?: string; include_drafts?: boolean } = {}) =>
    request<Catalog[]>(`/catalogs${qs(params)}`),
  createCatalog: (payload: Omit<Catalog, 'id' | 'version' | 'status' | 'created_by' | 'created_at' | 'updated_at' | 'latest_version'>) =>
    request<Catalog>('/catalogs', { method: 'POST', body: payload }),
  createCatalogVersion: (id: string, payload: { name: string; engineering_type?: string; description?: string; items: CatalogItem[] }) =>
    request<Catalog>(`/catalogs/${id}/versions`, { method: 'POST', body: payload }),
  publishCatalog: (id: string) => request<Catalog>(`/catalogs/${id}/publish`, { method: 'POST' }),
  projectCatalog: (projectId: string) =>
    request<{ catalog: { catalog_code: string; catalog_version: number; snapshot: CatalogItem[]; applied_at: string } | null }>(`/projects/${projectId}/catalog`),
  applyCatalog: (projectId: string, catalogId: string, mode: 'merge' | 'preview' = 'merge') =>
    request<{ mode: string; created: number; updated: number; kept: number; items: CatalogItem[] }>(
      `/projects/${projectId}/catalog/apply`, { method: 'POST', body: { catalog_id: catalogId, mode } }),

  qualityCheck: (projectId: string, payload: { document_ids?: string[]; category_id?: string }) =>
    request<QualityResult>(`/projects/${projectId}/quality/check`, { method: 'POST', body: payload }),
  qualityRuns: (projectId: string) => request<QualityRun[]>(`/projects/${projectId}/quality/runs`),
  qualityRun: (projectId: string, runId: string) =>
    request<QualityResult>(`/projects/${projectId}/quality/runs/${runId}`),
  qualityIssues: (projectId: string, params: { severity?: string; status?: string; document_id?: string } = {}) =>
    request<QualityIssue[]>(`/projects/${projectId}/quality/issues${qs(params)}`),
  resolveIssue: (projectId: string, issueId: string) =>
    request<QualityIssue>(`/projects/${projectId}/quality/issues/${issueId}/resolve`, { method: 'POST' }),
  qualitySummary: (projectId: string) =>
    request<{ open_by_severity: Record<string, number>; latest_run: QualityRun | null; resolved_count: number }>(
      `/projects/${projectId}/quality/summary`),

  generationJobs: (projectId: string) => request<GenerationJob[]>(`/projects/${projectId}/generation-jobs`),
  createGenerationJob: (projectId: string, payload: {
    template_version_id: string; category_id?: string; count: number; title_prefix?: string;
    title_start?: number; common_data?: Record<string, unknown>; copy_from_document_id?: string;
    idempotency_key?: string;
  }) => request<GenerationJob>(`/projects/${projectId}/generation-jobs`, { method: 'POST', body: payload }),
  generationJob: (projectId: string, jobId: string) =>
    request<{ job: GenerationJob; items: GenerationItem[] }>(`/projects/${projectId}/generation-jobs/${jobId}`),
  retryGenerationJob: (projectId: string, jobId: string) =>
    request<GenerationJob>(`/projects/${projectId}/generation-jobs/${jobId}/retry`, { method: 'POST' }),

  exportBatches: (projectId: string) => request<ExportBatch[]>(`/projects/${projectId}/export-batches`),
  createExportBatch: (projectId: string, payload: {
    export_format: 'pdf' | 'xlsx'; document_ids?: string[]; category_id?: string; status?: string;
  }) => request<ExportBatch>(`/projects/${projectId}/export-batches`, { method: 'POST', body: payload }),
  exportBatch: (projectId: string, batchId: string) =>
    request<ExportBatch>(`/projects/${projectId}/export-batches/${batchId}`),

  onboarding: () => request<Onboarding>('/onboarding'),
  markOnboarding: (step: string, completed = true) =>
    request<Onboarding>('/onboarding/steps', { method: 'POST', body: { step, completed } }),
  analytics: () => request<Record<string, unknown>>('/admin/analytics'),

  aiSuggestions: (projectId: string, documentId: string, fields?: string[]) =>
    request<AiSuggestion[]>(`/projects/${projectId}/documents/${documentId}/ai-suggestions`, {
      method: 'POST', body: { fields },
    }),
  listAiSuggestions: (projectId: string, documentId: string) =>
    request<AiSuggestion[]>(`/projects/${projectId}/documents/${documentId}/ai-suggestions`),
  acceptAiSuggestion: (projectId: string, suggestionId: string, value?: string, reason = '') =>
    request<AiSuggestion>(`/projects/${projectId}/ai-suggestions/${suggestionId}/accept`, {
      method: 'POST', body: { value, reason },
    }),
  rejectAiSuggestion: (projectId: string, suggestionId: string, reason = '') =>
    request<AiSuggestion>(`/projects/${projectId}/ai-suggestions/${suggestionId}/reject`, {
      method: 'POST', body: { reason },
    }),
  aiCheck: (projectId: string, documentId: string) =>
    request<AiCheckResult>(`/ai/projects/${projectId}/documents/${documentId}/check`, { method: 'POST' }),
  aiProviders: () =>
    request<{ providers: Array<Record<string, unknown>>; default: string }>('/ai/providers'),
};

export function downloadExportBatch(projectId: string, batchId: string) {
  return requestBlob(`/projects/${projectId}/export-batches/${batchId}/download`);
}
