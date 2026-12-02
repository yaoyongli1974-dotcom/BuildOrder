import { request } from './client'

export type RelationCode =
  | 'basis'
  | 'supports'
  | 'summarizes'
  | 'attachment'
  | 'prerequisite'
  | 'corrects'
  | 'copy'

export interface RelationDocument {
  id: string
  title: string
  status: string
  category_id?: string | null
  structure_node_id?: string | null
  plan_item_id?: string | null
}

export interface DocumentRelationRecord {
  id: string
  from_document_id: string
  to_document_id: string
  relation_type: string
  relation_code: RelationCode | string
  required: boolean
  meta: Record<string, unknown>
  created_by?: string | null
  document?: RelationDocument | null
}

export interface RelationList {
  document_id: string
  outgoing: DocumentRelationRecord[]
  incoming: DocumentRelationRecord[]
}

export interface RelationEdge {
  id: string
  source: string
  target: string
  relation_code: RelationCode | string
  required: boolean
}

export interface RelationMap {
  project_id: string
  nodes: RelationDocument[]
  edges: RelationEdge[]
}

export interface CompletenessIssue {
  id: string
  run_id: string
  project_id: string
  document_id?: string | null
  document_title?: string | null
  severity: 'error' | 'warning' | 'info'
  rule_code: string
  rule_name: string
  field?: string | null
  message: string
  suggestion?: string | null
  status: string
}

export interface CompletenessRun {
  id: string
  project_id: string
  status: string
  rule_version: string
  error_count: number
  warning_count: number
  info_count: number
  checked_count: number
  summary: Record<string, unknown>
  created_at: string
  finished_at?: string | null
}

export interface CompletenessResult {
  run: CompletenessRun
  issues: CompletenessIssue[]
}

export const relationsApi = {
  list: (documentId: string) => request<RelationList>(`/documents/${documentId}/relations`),

  create: (
    documentId: string,
    payload: {
      target_id: string
      relation_code?: RelationCode
      required?: boolean
      meta?: Record<string, unknown>
    },
  ) => request<DocumentRelationRecord>(`/documents/${documentId}/relations`, { method: 'POST', body: payload }),

  remove: (documentId: string, relationId: string) =>
    request<{ message: string }>(`/documents/${documentId}/relations/${relationId}`, { method: 'DELETE' }),

  map: (projectId: string) => request<RelationMap>(`/projects/${projectId}/relation-map`),
}

export const completenessApi = {
  check: (projectId: string, planId?: string | null) =>
    request<CompletenessResult>(
      `/projects/${projectId}/completeness/check${planId ? `?plan_id=${encodeURIComponent(planId)}` : ''}`,
      { method: 'POST' },
    ),

  runs: (projectId: string, limit = 20) =>
    request<CompletenessRun[]>(`/projects/${projectId}/completeness/runs?limit=${limit}`),

  getRun: (projectId: string, runId: string) =>
    request<CompletenessResult>(`/projects/${projectId}/completeness/runs/${runId}`),
}
