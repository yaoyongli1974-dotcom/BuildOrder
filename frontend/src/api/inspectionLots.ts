import { request } from './client';

export type InspectionCategory = '主控项目' | '一般项目' | '未分类';

export interface InspectionLotStandard {
  standard_code: string;
  standard_version: string;
  total: number;
  lots: number;
}

export interface InspectionLotLot {
  standard_code: string;
  standard_version: string;
  lot_id: string;
  lot_name: string;
  division: string;
  subdivision: string;
  item_work: string;
  total: number;
}

export interface InspectionLotItem {
  id: string;
  standard_code: string;
  standard_version: string;
  division: string;
  subdivision: string;
  item_work: string;
  lot_id: string;
  lot_name: string;
  category: InspectionCategory;
  seq: number;
  row_no: number;
  clause_no: string;
  item_name: string;
  quality_standard: string;
  inspection_method: string;
  inspection_quantity: string;
  sub_item: string;
  allowed_deviation: string;
  source_page: string;
  verification: string;
  note: string;
}

export interface InspectionLotList {
  total: number;
  items: InspectionLotItem[];
}

export interface InspectionLotQuery {
  standard_code?: string;
  standard_version?: string;
  lot_name?: string;
  category?: string;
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

export const inspectionLotsApi = {
  listStandards: () => request<InspectionLotStandard[]>('/inspection-lots/standards'),

  listLots: (standardCode: string, standardVersion: string) =>
    request<InspectionLotLot[]>(
      `/inspection-lots/lots${qs({
        standard_code: standardCode,
        standard_version: standardVersion,
      })}`,
    ),

  listItems: (query: InspectionLotQuery = {}) =>
    request<InspectionLotList>(`/inspection-lots${qs({ ...query })}`),
};
