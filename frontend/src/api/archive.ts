import { request, requestBlob } from './client';

export type VolumeStatus = 'draft' | 'locked' | 'handed_over';
export type VolumeCategory = 'construction' | 'supervision' | 'acceptance' | 'completion' | 'other';

export interface ArchiveVolume {
  id: string;
  project_id: string;
  volume_no: string;
  title: string;
  category: VolumeCategory | string;
  status: VolumeStatus | string;
  handover_to: string;
  handover_at: string;
  handover_evidence: Record<string, unknown>;
  remark: string;
  item_count: number;
  created_at: string;
}

export interface ArchiveItem {
  id: string;
  volume_id: string;
  document_id: string;
  document_version_id?: string | null;
  order_no: number;
  archive_code: string;
  title_snapshot: string;
  version_snapshot: number;
  note: string;
  document_status: string;
  /** 挂接的归档目录条目；为空表示未挂接 */
  catalog_item_id?: string | null;
  created_at: string;
}

export interface ArchiveVolumeDetail {
  volume: ArchiveVolume;
  items: ArchiveItem[];
}

export interface ArchiveSummary {
  volumes: number;
  items: number;
  by_status: Record<string, number>;
}

export interface VolumeCreateInput {
  volume_no?: string;
  title: string;
  category?: VolumeCategory;
  remark?: string;
}

export interface VolumePatchInput {
  title?: string;
  category?: VolumeCategory;
  remark?: string;
}

export interface ArchiveItemInput {
  document_id: string;
  archive_code?: string;
  order_no?: number;
  note?: string;
  /** 挂接归档目录条目；空串表示不挂接 */
  catalog_item_id?: string;
}

export interface ArchiveItemPatchInput {
  archive_code?: string;
  order_no?: number;
  note?: string;
}

export interface HandoverInput {
  handover_to: string;
  handover_at?: string;
  handover_evidence?: Record<string, unknown>;
}

export const archiveApi = {
  list: (projectId: string) =>
    request<ArchiveVolume[]>(`/projects/${projectId}/archive-volumes`),

  create: (projectId: string, body: VolumeCreateInput) =>
    request<ArchiveVolume>(`/projects/${projectId}/archive-volumes`, { method: 'POST', body }),

  get: (projectId: string, volumeId: string) =>
    request<ArchiveVolumeDetail>(`/projects/${projectId}/archive-volumes/${volumeId}`),

  update: (projectId: string, volumeId: string, body: VolumePatchInput) =>
    request<ArchiveVolume>(`/projects/${projectId}/archive-volumes/${volumeId}`, {
      method: 'PATCH',
      body,
    }),

  remove: (projectId: string, volumeId: string) =>
    request<{ message: string }>(`/projects/${projectId}/archive-volumes/${volumeId}`, {
      method: 'DELETE',
    }),

  addItem: (projectId: string, volumeId: string, body: ArchiveItemInput) =>
    request<ArchiveItem>(`/projects/${projectId}/archive-volumes/${volumeId}/items`, {
      method: 'POST',
      body,
    }),

  updateItem: (projectId: string, itemId: string, body: ArchiveItemPatchInput) =>
    request<ArchiveItem>(`/projects/${projectId}/archive-items/${itemId}`, {
      method: 'PATCH',
      body,
    }),

  removeItem: (projectId: string, itemId: string) =>
    request<{ message: string }>(`/projects/${projectId}/archive-items/${itemId}`, {
      method: 'DELETE',
    }),

  reorder: (projectId: string, volumeId: string, itemIds: string[]) =>
    request<ArchiveItem[]>(`/projects/${projectId}/archive-volumes/${volumeId}:reorder`, {
      method: 'POST',
      body: { item_ids: itemIds },
    }),

  lock: (projectId: string, volumeId: string) =>
    request<ArchiveVolume>(`/projects/${projectId}/archive-volumes/${volumeId}:lock`, {
      method: 'POST',
    }),

  handover: (projectId: string, volumeId: string, body: HandoverInput) =>
    request<ArchiveVolume>(`/projects/${projectId}/archive-volumes/${volumeId}:handover`, {
      method: 'POST',
      body,
    }),

  summary: (projectId: string) =>
    request<ArchiveSummary>(`/projects/${projectId}/archive-summary`),

  downloadExport: async (projectId: string, volumeId: string) => {
    const result = await requestBlob(
      `/projects/${projectId}/archive-volumes/${volumeId}/export`,
    );
    return {
      ...result,
      fileName: result.fileName && result.fileName !== 'download' ? result.fileName : 'archive-volume.zip',
    };
  },
};
