import { request } from './client';

export type InspectionConclusion = 'pending' | 'pass' | 'fail';
export type RecheckResult = 'pending' | 'qualified' | 'unqualified';
export type TestResult = 'pending' | 'qualified' | 'unqualified';
export type AcceptanceType = 'self' | 'supervisor' | 'client' | 'archive';
export type AcceptanceConclusion = 'pass' | 'fail' | 'conditional';

export interface InspectionBatch {
  id: string;
  project_id: string;
  structure_node_id: string;
  subitem_code: string;
  batch_no: string;
  quantity: number | null;
  unit: string;
  inspection_date: string | null;
  conclusion: string;
  conclusion_by: string | null;
  concluded_at: string | null;
  source_document_id: string | null;
  inspection_lot_item_id: string | null;
  remark: string;
  created_at: string;
}

export interface InspectionBatchInput {
  structure_node_id: string;
  batch_no?: string;
  subitem_code?: string;
  quantity?: number | null;
  unit?: string;
  inspection_date?: string | null;
  remark?: string;
  source_document_id?: string | null;
  inspection_lot_item_id?: string | null;
}

export type InspectionBatchPatch = Partial<InspectionBatchInput>;

export interface InspectionConcludeInput {
  conclusion: 'pass' | 'fail';
  remark?: string;
}

export interface MaterialRecord {
  id: string;
  project_id: string;
  material_code: string;
  material_name: string;
  batch_no: string;
  supplier: string;
  certificate_no: string;
  arrival_date: string | null;
  recheck_required: boolean;
  recheck_result: string;
  structure_node_id: string | null;
  source_document_id: string | null;
  remark: string;
  created_at: string;
}

export interface MaterialInput {
  material_name: string;
  material_code?: string;
  batch_no?: string;
  supplier?: string;
  certificate_no?: string;
  arrival_date?: string | null;
  recheck_required?: boolean;
  recheck_result?: RecheckResult;
  structure_node_id?: string | null;
  source_document_id?: string | null;
  remark?: string;
}

export type MaterialPatch = Partial<MaterialInput>;

export interface TestRecord {
  id: string;
  project_id: string;
  test_type: string;
  specimen_no: string;
  commissioned_at: string | null;
  reported_at: string | null;
  result: string;
  lab_name: string;
  structure_node_id: string | null;
  material_record_id: string | null;
  source_document_id: string | null;
  remark: string;
  created_at: string;
}

export interface TestInput {
  test_type: string;
  specimen_no?: string;
  commissioned_at?: string | null;
  reported_at?: string | null;
  result?: TestResult;
  lab_name?: string;
  structure_node_id?: string | null;
  material_record_id?: string | null;
  source_document_id?: string | null;
  remark?: string;
}

export type TestPatch = Partial<TestInput>;

export interface AcceptanceRecord {
  id: string;
  project_id: string;
  inspection_batch_id: string;
  acceptance_type: string;
  conclusion: string;
  accepted_by: string | null;
  accepted_at: string | null;
  source_document_id: string | null;
  remark: string;
  created_at: string;
}

export interface AcceptanceInput {
  inspection_batch_id: string;
  acceptance_type: AcceptanceType;
  conclusion: AcceptanceConclusion;
  source_document_id?: string | null;
  remark?: string;
}

export interface QualitySummary {
  inspection_batches: { total: number; by_conclusion: Record<string, number> };
  materials: { total: number; recheck_required: number; by_recheck_result: Record<string, number> };
  tests: { total: number; by_result: Record<string, number> };
  acceptances: { total: number; by_type: Record<string, number> };
}

export type StepRole = 'self_check' | 'project_review' | 'supervisor' | 'client';
export type ApprovalTaskStatus = 'pending' | 'in_progress' | 'approved' | 'returned' | 'cancelled';
export type ApprovalDecision = 'approved' | 'returned';

export interface ApprovalStepInput {
  role: StepRole;
  assignee_id?: string | null;
}

export interface SubmitApprovalInput {
  steps?: ApprovalStepInput[];
  due_days?: number | null;
  comment?: string;
}

export interface WithdrawApprovalInput {
  reason?: string;
}

export interface DecideApprovalInput {
  decision: ApprovalDecision;
  comment?: string;
}

export interface ApprovalTask {
  id: string;
  project_id: string;
  document_id: string;
  document_version_id: string | null;
  step_no: number;
  step_role: string;
  assignee_id: string | null;
  status: string;
  round: number;
  due_at: string | null;
  completed_at: string | null;
  comment: string;
  created_at: string;
}

export interface ApprovalTaskDetail {
  id: string;
  project_id: string;
  project_name: string;
  document_id: string;
  document_title: string;
  document_status: string;
  step_no: number;
  step_role: string;
  assignee_id: string | null;
  status: string;
  round: number;
  due_at: string | null;
  created_at: string | null;
}

export interface ApprovalRecord {
  id: string;
  task_id: string;
  decision: string;
  comment: string;
  decided_by: string | null;
  decided_at: string | null;
  document_version_id: string | null;
  round: number;
}

export interface SignatureRecord {
  id: string;
  project_id: string;
  document_id: string;
  document_version_id: string;
  signer_id: string | null;
  signer_role: string;
  signer_name: string;
  signed_at: string | null;
  signature_kind: string;
  evidence: Record<string, unknown>;
  revoked_at: string | null;
  revoke_reason: string;
}

export interface DocumentApprovals {
  document_id: string;
  document_status: string;
  workflow_state: string;
  stale_review: boolean;
  round: number;
  tasks: ApprovalTask[];
  records: ApprovalRecord[];
  signatures: SignatureRecord[];
}

export interface SignatureInput {
  signer_name?: string;
  signer_role?: string;
  evidence?: Record<string, unknown>;
}

export interface RevokeSignatureInput {
  reason?: string;
}

const qs = (params: Record<string, unknown>) => {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') sp.set(k, String(v));
  });
  const s = sp.toString();
  return s ? `?${s}` : '';
};

export interface InspectionLotCoverageItem {
  lot_id: string;
  lot_name: string;
  division: string;
  subdivision: string;
  item_work: string;
  total: number;
  batch_id: string | null;
  batch_no: string | null;
  conclusion: string | null;
}

export interface InspectionLotCoverage {
  standard_code: string;
  standard_version: string;
  total: number;
  covered: number;
  missing: number;
  items: InspectionLotCoverageItem[];
}

export const qualityRecordsApi = {
  batches: {
    list: (
      projectId: string,
      params: { conclusion?: string; node_id?: string; keyword?: string } = {},
    ) => request<InspectionBatch[]>(`/projects/${projectId}/inspection-batches${qs(params)}`),
    coverage: (projectId: string, standardCode: string, standardVersion: string = '') =>
      request<InspectionLotCoverage>(
        `/projects/${projectId}/inspection-lot-coverage${qs({
          standard_code: standardCode, standard_version: standardVersion,
        })}`,
      ),
    create: (projectId: string, body: InspectionBatchInput) =>
      request<InspectionBatch>(`/projects/${projectId}/inspection-batches`, { method: 'POST', body }),
    update: (projectId: string, batchId: string, body: InspectionBatchPatch) =>
      request<InspectionBatch>(`/projects/${projectId}/inspection-batches/${batchId}`, {
        method: 'PATCH',
        body,
      }),
    remove: (projectId: string, batchId: string) =>
      request<{ message: string }>(`/projects/${projectId}/inspection-batches/${batchId}`, {
        method: 'DELETE',
      }),
    conclude: (projectId: string, batchId: string, body: InspectionConcludeInput) =>
      request<InspectionBatch>(`/projects/${projectId}/inspection-batches/${batchId}:conclude`, {
        method: 'POST',
        body,
      }),
  },

  materials: {
    list: (projectId: string, params: { recheck?: boolean; keyword?: string } = {}) =>
      request<MaterialRecord[]>(`/projects/${projectId}/materials${qs(params)}`),
    create: (projectId: string, body: MaterialInput) =>
      request<MaterialRecord>(`/projects/${projectId}/materials`, { method: 'POST', body }),
    update: (projectId: string, materialId: string, body: MaterialPatch) =>
      request<MaterialRecord>(`/projects/${projectId}/materials/${materialId}`, {
        method: 'PATCH',
        body,
      }),
    remove: (projectId: string, materialId: string) =>
      request<{ message: string }>(`/projects/${projectId}/materials/${materialId}`, {
        method: 'DELETE',
      }),
  },

  tests: {
    list: (projectId: string, params: { test_type?: string; result?: string; material_id?: string } = {}) =>
      request<TestRecord[]>(`/projects/${projectId}/tests${qs(params)}`),
    create: (projectId: string, body: TestInput) =>
      request<TestRecord>(`/projects/${projectId}/tests`, { method: 'POST', body }),
    update: (projectId: string, testId: string, body: TestPatch) =>
      request<TestRecord>(`/projects/${projectId}/tests/${testId}`, { method: 'PATCH', body }),
    remove: (projectId: string, testId: string) =>
      request<{ message: string }>(`/projects/${projectId}/tests/${testId}`, { method: 'DELETE' }),
  },

  acceptances: {
    list: (projectId: string, params: { batch_id?: string } = {}) =>
      request<AcceptanceRecord[]>(`/projects/${projectId}/acceptance-records${qs(params)}`),
    create: (projectId: string, body: AcceptanceInput) =>
      request<AcceptanceRecord>(`/projects/${projectId}/acceptance-records`, {
        method: 'POST',
        body,
      }),
    // 后端未提供验收记录修改接口（仅 create/delete），因此不暴露 update。
    remove: (projectId: string, acceptanceId: string) =>
      request<{ message: string }>(`/projects/${projectId}/acceptance-records/${acceptanceId}`, {
        method: 'DELETE',
      }),
  },

  summary: (projectId: string) =>
    request<QualitySummary>(`/projects/${projectId}/quality-records/summary`),
};

export const approvalsApi = {
  submit: (documentId: string, body: SubmitApprovalInput) =>
    request<DocumentApprovals>(`/documents/${documentId}:submit`, { method: 'POST', body }),
  withdraw: (documentId: string, body: WithdrawApprovalInput) =>
    request<DocumentApprovals>(`/documents/${documentId}:withdraw`, { method: 'POST', body }),
  documentApprovals: (documentId: string) =>
    request<DocumentApprovals>(`/documents/${documentId}/approvals`),
  decide: (taskId: string, body: DecideApprovalInput) =>
    request<ApprovalTask>(`/approval-tasks/${taskId}:decide`, { method: 'POST', body }),
  projectTasks: (projectId: string, status = '') =>
    request<ApprovalTaskDetail[]>(`/projects/${projectId}/approval-tasks${qs({ status })}`),
  myApprovals: () => request<ApprovalTaskDetail[]>('/me/approvals'),
  sign: (documentId: string, body: SignatureInput) =>
    request<SignatureRecord>(`/documents/${documentId}:sign`, { method: 'POST', body }),
  revokeSignature: (signatureId: string, body: RevokeSignatureInput) =>
    request<SignatureRecord>(`/signatures/${signatureId}:revoke`, { method: 'POST', body }),
};
