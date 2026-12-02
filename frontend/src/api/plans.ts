import { request } from './client';

export interface PlanRecord {
  id: string;
  project_id: string;
  standard_set_id?: string | null;
  catalog_id?: string | null;
  code: string;
  version: number;
  status: string;
  summary: Record<string, unknown>;
  generated_by?: string | null;
  generated_at: string;
  created_at: string;
}

export interface PlanItem {
  id: string;
  plan_id: string;
  project_id: string;
  category_id?: string | null;
  category_code: string;
  category_name: string;
  structure_node_id?: string | null;
  location_key: string;
  location_name: string;
  process_id?: string | null;
  rule_id?: string | null;
  template_code: string;
  required_qty: number;
  status: string;
  source: string;
  due_date?: string | null;
  owner_id?: string | null;
  document_id?: string | null;
  waiver_reason: string;
  sort_order: number;
  attributes: Record<string, unknown>;
  created_at: string;
}

export interface PlanPreviewItem {
  category_code: string;
  category_name: string;
  structure_node_id?: string | null;
  location_name: string;
  template_code: string;
  required_qty: number;
  source: string;
  process_id?: string | null;
  rule_id?: string | null;
  sort_order: number;
}

export interface PlanGenerateResult {
  mode: string;
  standard_set_id?: string | null;
  catalog_id?: string | null;
  total: number;
  created: number;
  skipped: number;
  plan_id?: string | null;
  version?: number | null;
  by_source: Record<string, number>;
  items: PlanPreviewItem[];
}

export interface PlanSummary {
  plan_id: string;
  total: number;
  by_status: Record<string, number>;
  by_source: Record<string, number>;
  by_owner: Record<string, number>;
  completion_rate: number;
  overdue: number;
}

export interface PlanChangeLog {
  id: string;
  plan_id: string;
  item_id?: string | null;
  action: string;
  reason: string;
  before: Record<string, unknown>;
  after: Record<string, unknown>;
  actor_id?: string | null;
  created_at: string;
}

export interface MyTask {
  item_id: string;
  plan_id: string;
  project_id: string;
  project_name: string;
  category_code: string;
  category_name: string;
  location_name: string;
  status: string;
  required_qty: number;
  due_date?: string | null;
  overdue: boolean;
}

export interface PlanItemPatch {
  status?: string;
  due_date?: string | null;
  owner_id?: string | null;
  required_qty?: number;
  template_code?: string;
  document_id?: string | null;
  reason: string;
}

const qs = (params: Record<string, unknown>) => {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') sp.set(k, String(v));
  });
  const s = sp.toString();
  return s ? `?${s}` : '';
};

export const plansApi = {
  generate: (
    projectId: string,
    body: {
      standard_set_id?: string | null;
      catalog_id?: string | null;
      mode: 'preview' | 'commit';
      code?: string;
      scope?: { node_ids?: string[]; category_codes?: string[]; include_process_rules?: boolean };
      due_date?: string | null;
    },
  ) => request<PlanGenerateResult>(`/projects/${projectId}/plans:generate`, { method: 'POST', body }),
  list: (projectId: string) => request<PlanRecord[]>(`/projects/${projectId}/plans`),
  get: (planId: string) => request<PlanRecord>(`/plans/${planId}`),
  items: (
    planId: string,
    params: { status?: string; node_id?: string; owner_id?: string; due_before?: string; keyword?: string } = {},
  ) => request<PlanItem[]>(`/plans/${planId}/items${qs(params)}`),
  updateItem: (itemId: string, body: PlanItemPatch) =>
    request<PlanItem>(`/plan-items/${itemId}`, { method: 'PATCH', body }),
  waive: (itemId: string, reason: string) =>
    request<PlanItem>(`/plan-items/${itemId}:waive`, { method: 'POST', body: { reason } }),
  summary: (planId: string) => request<PlanSummary>(`/plans/${planId}/summary`),
  changeLogs: (planId: string) => request<PlanChangeLog[]>(`/plans/${planId}/change-logs`),
  createDocument: (planId: string, itemId: string, body?: { template_version_id?: string; title?: string }) =>
    request<{ plan_id: string; item_id: string; document_id: string; title: string; status: string; document_status: string }>(
      `/plans/${planId}/items/${itemId}:create-document`,
      { method: 'POST', body: body ?? {} },
    ),
  myTasks: () => request<MyTask[]>('/me/tasks'),
};
