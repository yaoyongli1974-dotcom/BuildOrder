import { request } from './client';

export interface FormField {
  key: string;
  label: string;
  section: string;
  required: boolean;
  type: string;
}

export interface FormOrigin {
  source_form_code: string;
  source_name: string;
  overridden: boolean;
}

export interface FormInstance {
  id: string;
  title: string;
  status: string;
  version: number;
  updated_at: string;
  values: Record<string, string>;
  origins: Record<string, FormOrigin>;
}

export interface FormSource {
  code: string;
  name: string;
  id?: string;
}

export interface WorkbenchForm {
  code: string;
  name: string;
  document_type: string;
  fields: FormField[];
  derive_from: string[];
  instance: FormInstance | null;
  can_generate: boolean;
  sources: FormSource[];
  missing_sources: FormSource[];
}

export interface WorkbenchNode {
  id: string;
  name: string;
  node_type: string;
  parent_id: string | null;
  label: string;
}

export interface FormWorkbench {
  project: { id: string; name: string; code: string };
  node: { id: string; name: string; label: string } | null;
  nodes: WorkbenchNode[];
  dictionary: Record<string, string>;
  forms: WorkbenchForm[];
}

export interface SavedForm {
  instance: FormInstance;
  manual_fields?: string[];
}

function qs(params: Record<string, unknown>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') sp.set(k, String(v));
  });
  const s = sp.toString();
  return s ? `?${s}` : '';
}

export const formWorkbenchApi = {
  get: (projectId: string, nodeId?: string) =>
    request<FormWorkbench>(`/projects/${projectId}/form-workbench${qs({
      structure_node_id: nodeId,
    })}`),
  save: (projectId: string, formCode: string, nodeId: string, data: Record<string, string>) =>
    request<SavedForm>(`/projects/${projectId}/form-workbench/${formCode}:save`, {
      method: 'POST',
      body: { structure_node_id: nodeId, data },
    }),
  generate: (projectId: string, formCode: string, nodeId: string) =>
    request<SavedForm>(`/projects/${projectId}/form-workbench/${formCode}:generate`, {
      method: 'POST',
      body: { structure_node_id: nodeId },
    }),
};
