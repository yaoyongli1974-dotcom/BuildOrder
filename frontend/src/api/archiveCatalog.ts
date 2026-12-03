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

/** 目录条目在本项目的覆盖情况；volume_id 为空表示尚未组卷归档 */
export interface CatalogCoverageItem {
  catalog_item_id: string;
  item_no: number;
  category_code: string;
  name: string;
  volume_id: string | null;
  archive_code: string | null;
}

export interface CatalogCoverage {
  catalog_code: string;
  catalog_version: string;
  total: number;
  covered: number;
  missing: number;
  items: CatalogCoverageItem[];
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

  /** 项目维度缺项对照：只统计目录中标记为「归档保存（●）」的条目 */
  coverage: (projectId: string, catalogCode: string, catalogVersion: string) =>
    request<CatalogCoverage>(
      `/projects/${projectId}/archive-catalog-coverage${qs({
        catalog_code: catalogCode,
        catalog_version: catalogVersion,
      })}`,
    ),
};
