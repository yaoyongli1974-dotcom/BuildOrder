import { request } from './client';

/** 归档目录保存要求：archive=● 归档保存，process=○ 过程保存，none=无标记，unknown=待确认 */
export type SaveState = 'archive' | 'process' | 'none' | 'unknown';

export interface ArchiveCatalogSummary {
  catalog_code: string;
  catalog_version: string;
  total: number;
  archived: number;
  unknown: number;
}

export interface ArchiveCatalogItem {
  id: string;
  catalog_code: string;
  catalog_version: string;
  item_no: number;
  page_no: number | null;
  category_code: string;
  category_name: string;
  group_title: string;
  name: string;
  source: string;
  construction_state: SaveState;
  supervision_state: SaveState;
  owner_state: SaveState;
  archive_state: SaveState;
  note: string;
}

export interface ArchiveCatalogItemQuery {
  catalog_code?: string;
  catalog_version?: string;
  category_code?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

function qs(params: Record<string, unknown>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') sp.set(k, String(v));
  });
  const s = sp.toString();
  return s ? `?${s}` : '';
}

export const archiveCatalogApi = {
  listCatalogs: () => request<ArchiveCatalogSummary[]>('/archive-catalog'),

  listItems: (query: ArchiveCatalogItemQuery = {}) =>
    request<ArchiveCatalogItem[]>(`/archive-catalog/items${qs({ ...query })}`),
};
