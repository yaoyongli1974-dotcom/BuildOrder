import { request } from './client';

export interface ProcessRecord {
  id: string;
  project_id: string;
  code: string;
  name: string;
  stage: string;
  process_type: string;
  structure_node_id?: string | null;
  planned_start_date?: string | null;
  planned_end_date?: string | null;
  actual_start_date?: string | null;
  actual_end_date?: string | null;
  status: string;
  progress: number;
  responsible_user_id?: string | null;
  sort_order: number;
  description: string;
  attributes: Record<string, unknown>;
  created_at: string;
}

export interface ProcessInput {
  code?: string;
  name: string;
  stage?: string;
  process_type?: string;
  structure_node_id?: string | null;
  planned_start_date?: string | null;
  planned_end_date?: string | null;
  status?: string;
  progress?: number;
  responsible_user_id?: string | null;
  sort_order?: number;
  description?: string;
  attributes?: Record<string, unknown>;
}

export interface ProcessDependency {
  id: string;
  process_id: string;
  depends_on_process_id: string;
  dependency_type: string;
  lag_days: number;
  note: string;
}

export interface ProcessRule {
  id: string;
  project_id: string;
  process_id?: string | null;
  trigger: string;
  category_code: string;
  template_code: string;
  required_qty: number;
  offset_days: number;
  condition: Record<string, unknown>;
  active: boolean;
  priority: number;
  description: string;
  standard_clause_refs: string[];
}

export interface ProcessRuleInput {
  process_id?: string | null;
  trigger?: string;
  category_code?: string;
  template_code?: string;
  required_qty?: number;
  offset_days?: number;
  condition?: Record<string, unknown>;
  active?: boolean;
  priority?: number;
  description?: string;
  standard_clause_refs?: string[];
}

const qs = (params: Record<string, unknown>) => {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') sp.set(k, String(v));
  });
  const s = sp.toString();
  return s ? `?${s}` : '';
};

export const processesApi = {
  list: (projectId: string, params: { status?: string; stage?: string; node_id?: string } = {}) =>
    request<ProcessRecord[]>(`/projects/${projectId}/processes${qs(params)}`),
  create: (projectId: string, body: ProcessInput) =>
    request<ProcessRecord>(`/projects/${projectId}/processes`, { method: 'POST', body }),
  update: (processId: string, body: Partial<ProcessInput>) =>
    request<ProcessRecord>(`/processes/${processId}`, { method: 'PATCH', body }),
  remove: (processId: string) =>
    request<{ message: string }>(`/processes/${processId}`, { method: 'DELETE' }),
  start: (processId: string, body: { force?: boolean; reason?: string } = {}) =>
    request<ProcessRecord>(`/processes/${processId}:start`, { method: 'POST', body }),
  complete: (processId: string, body: { force?: boolean; reason?: string } = {}) =>
    request<ProcessRecord>(`/processes/${processId}:complete`, { method: 'POST', body }),
  dependencies: (processId: string) =>
    request<ProcessDependency[]>(`/processes/${processId}/dependencies`),
  addDependency: (
    processId: string,
    body: { depends_on_process_id: string; dependency_type?: string; lag_days?: number; note?: string },
  ) => request<ProcessDependency>(`/processes/${processId}/dependencies`, { method: 'POST', body }),
  removeDependency: (processId: string, depId: string) =>
    request<{ message: string }>(`/processes/${processId}/dependencies/${depId}`, { method: 'DELETE' }),
  rules: (projectId: string, params: { process_id?: string; active?: boolean } = {}) =>
    request<ProcessRule[]>(`/projects/${projectId}/process-rules${qs(params)}`),
  createRule: (projectId: string, body: ProcessRuleInput) =>
    request<ProcessRule>(`/projects/${projectId}/process-rules`, { method: 'POST', body }),
  updateRule: (ruleId: string, body: Partial<ProcessRuleInput>) =>
    request<ProcessRule>(`/process-rules/${ruleId}`, { method: 'PATCH', body }),
  deleteRule: (ruleId: string) =>
    request<{ message: string }>(`/process-rules/${ruleId}`, { method: 'DELETE' }),
};
