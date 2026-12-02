import { request, requestBlob } from './client';

export type PlanItemStatus =
  | 'pending'
  | 'in_progress'
  | 'submitted'
  | 'approved'
  | 'waived'
  | 'not_applicable';

export type PlanItemSource = 'catalog' | 'process' | 'manual';

export interface LedgerQuery {
  plan_id?: string;
  status?: PlanItemStatus | string;
  category_code?: string;
  keyword?: string;
}

export interface LedgerSummary {
  total: number;
  done: number;
  completion_rate: number;
  overdue: number;
  by_status: Record<string, number>;
  by_source: Record<string, number>;
  by_owner: Record<string, number>;
  plan_code: string;
  plan_version: number | null;
}

export interface LedgerRow {
  item_id: string;
  plan_id: string;
  category_code: string;
  category_name: string;
  location_key: string;
  location_name: string;
  status: PlanItemStatus | string;
  status_label: string;
  source: PlanItemSource | string;
  source_label: string;
  required_qty: number;
  document_id?: string | null;
  document_title: string;
  document_status: string;
  owner_id?: string | null;
  due_date: string;
  overdue: boolean;
}

export interface LedgerMatrixCell {
  total: number;
  done: number;
  /** 后端返回状态数组；兼容按状态计数的对象形态。 */
  statuses: string[] | Record<string, number>;
}

export interface LedgerMatrixLocation {
  key: string;
  name: string;
}

export interface LedgerMatrixCategory {
  code: string;
  name: string;
  cells: Record<string, LedgerMatrixCell>;
  total: number;
  done: number;
}

export interface LedgerMatrix {
  /** 旧版接口直接返回部位名称数组，这里同时兼容对象形态。 */
  locations: Array<string | LedgerMatrixLocation>;
  categories: LedgerMatrixCategory[];
}

export interface LedgerResult {
  plan_id: string | null;
  summary: LedgerSummary;
  rows: LedgerRow[];
  matrix: LedgerMatrix;
}

export interface LedgerMissingResult {
  total: number;
  items: LedgerRow[];
}

const qs = (params: object) => {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') sp.set(key, String(value));
  });
  const text = sp.toString();
  return text ? `?${text}` : '';
};

export const ledgerApi = {
  get: (projectId: string, query: LedgerQuery = {}) =>
    request<LedgerResult>(`/projects/${projectId}/ledger${qs(query)}`),

  missing: (projectId: string, planId?: string) =>
    request<LedgerMissingResult>(`/projects/${projectId}/ledger/missing${qs({ plan_id: planId })}`),

  missingCsv: async (projectId: string, planId?: string) => {
    const result = await requestBlob(`/projects/${projectId}/ledger/missing.csv${qs({ plan_id: planId })}`);
    return {
      ...result,
      fileName: result.fileName && result.fileName !== 'download' ? result.fileName : 'ledger-missing.csv',
    };
  },
};
