import { request } from './client';

function qs(params: object): string {
  const s = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== '') s.set(k, String(v));
  });
  const out = s.toString();
  return out ? `?${out}` : '';
}

/** 模板候选；score 为规则匹配得分，match_reason 为可复核的匹配依据。 */
export interface TemplateCandidate {
  template_code: string;
  template_name: string;
  score: number;
  match_reason: string;
}

export interface TemplateRecommendationItem {
  plan_item_id?: string | null;
  category_code: string;
  category_name: string;
  current_template_code: string;
  candidates: TemplateCandidate[];
  note: string;
}

export interface TemplateRecommendationOut {
  source: string;
  project_id: string;
  total: number;
  items: TemplateRecommendationItem[];
}

export interface ExplanationItem {
  rule_code: string;
  document_id?: string | null;
  document_title?: string | null;
  category_code?: string | null;
  location_name?: string | null;
  explanation: string;
  action: string;
  basis: string;
}

export interface ExplanationOut {
  source: string;
  project_id: string;
  run_id: string;
  rule_version: string;
  total: number;
  items: ExplanationItem[];
}

export interface ClauseItem {
  code: string;
  clause_no: string;
  title: string;
  content: string;
  source_document: string;
  source_url: string;
  version: string;
}

export interface ClauseQueryOut {
  source: string;
  disclaimer: string;
  total: number;
  items: ClauseItem[];
}

export interface PortfolioProject {
  project_id: string;
  name: string;
  code: string;
  status: string;
  total: number;
  done: number;
  completion_rate: number;
  overdue: number;
}

export interface PortfolioOut {
  source: string;
  organization_id: string;
  project_count: number;
  total_items: number;
  done_items: number;
  completion_rate: number;
  projects: PortfolioProject[];
}

/** 后端 schema 中 budgets 为 list[dict]，字段取自 ai_billing_service.budget_usage。 */
export interface AssistBudget {
  scope_type: string;
  scope_id: string;
  period: string;
  period_start: string;
  limit_micros: number;
  used_micros: number;
  reserved_micros: number;
}

/** usage 为 dict，字段取自 ai_billing_service.usage_summary。 */
export interface AssistUsageItem {
  provider: string;
  model: string;
  status: string;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_micros: number;
}

export interface AssistUsageSummary {
  items: AssistUsageItem[];
  total_calls: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_cost_micros: number;
}

export interface AssistUsageOut {
  budgets: AssistBudget[];
  usage: AssistUsageSummary;
}

export interface ClauseQueryParams {
  code?: string;
  clause_no?: string;
  q?: string;
  limit?: number;
}

export const assistApi = {
  templateRecommendations: (projectId: string, planId?: string) =>
    request<TemplateRecommendationOut>(
      `/projects/${projectId}/assist/template-recommendations${qs({ plan_id: planId })}`,
    ),

  explanations: (projectId: string, planId?: string) =>
    request<ExplanationOut>(`/projects/${projectId}/assist/explanations${qs({ plan_id: planId })}`),

  conflicts: (projectId: string, planId?: string) =>
    request<ExplanationOut>(`/projects/${projectId}/assist/conflicts${qs({ plan_id: planId })}`),

  clauses: (projectId: string, params: ClauseQueryParams = {}) =>
    request<ClauseQueryOut>(`/projects/${projectId}/assist/clauses${qs(params)}`),

  usage: (projectId: string) =>
    request<AssistUsageOut>(`/projects/${projectId}/assist/usage`),

  portfolio: (organizationId: string) =>
    request<PortfolioOut>(`/organizations/${organizationId}/portfolio`),
};
