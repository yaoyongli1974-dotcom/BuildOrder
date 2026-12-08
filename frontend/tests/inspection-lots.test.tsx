import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { InspectionLotsPage } from '../src/pages/InspectionLots';
import { inspectionLotsApi } from '../src/api/inspectionLots';
import { projectsApi } from '../src/api/projects';
import { qualityRecordsApi } from '../src/api/qualityRecords';

vi.mock('../src/api/inspectionLots', () => ({
  inspectionLotsApi: {
    listStandards: vi.fn(),
    listLots: vi.fn(),
    listItems: vi.fn(),
  },
}));

vi.mock('../src/api/projects', () => ({
  projectsApi: { list: vi.fn() },
}));

vi.mock('../src/api/qualityRecords', () => ({
  qualityRecordsApi: {
    batches: { coverage: vi.fn() },
  },
}));

const item = {
  id: 'lot-1',
  standard_code: 'GB50204-2015',
  standard_version: '2015',
  division: '主体结构',
  subdivision: '混凝土结构',
  item_work: '钢筋',
  lot_id: 'GB50204-2015/主体结构/混凝土结构/钢筋/钢筋进场',
  lot_name: '钢筋进场',
  category: '主控项目' as const,
  seq: 1,
  row_no: 1,
  clause_no: '5.2.1',
  item_name: '钢筋进场检验',
  quality_standard: '钢筋进场时应抽取试件作屈服强度检验。',
  inspection_method: '检查质量证明文件和抽样检验报告。',
  inspection_quantity: '按进场批次确定。',
  sub_item: '',
  allowed_deviation: '',
  source_page: '11/PDF21',
  verification: 'visual_verified_300dpi',
  note: '',
};

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <InspectionLotsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(inspectionLotsApi.listStandards).mockResolvedValue([
    { standard_code: 'GB50204-2015', standard_version: '2015', total: 1, lots: 1 },
  ]);
  vi.mocked(inspectionLotsApi.listLots).mockResolvedValue([
    {
      standard_code: 'GB50204-2015',
      standard_version: '2015',
      lot_id: item.lot_id,
      lot_name: '钢筋进场',
      division: '主体结构',
      subdivision: '混凝土结构',
      item_work: '钢筋',
      total: 1,
    },
  ]);
  vi.mocked(inspectionLotsApi.listItems).mockResolvedValue({ total: 1, items: [item] });
  vi.mocked(projectsApi.list).mockResolvedValue({
    items: [{ id: 'p1', name: '示例住宅小区', code: 'PRJ-001' }],
    total: 1, page: 1, page_size: 100, pages: 1,
  } as never);
  vi.mocked(qualityRecordsApi.batches.coverage).mockResolvedValue({
    standard_code: 'GB50204-2015',
    standard_version: '2015',
    total: 2,
    covered: 1,
    missing: 1,
    items: [
      {
        lot_id: item.lot_id, lot_name: '钢筋进场', division: '主体结构',
        subdivision: '混凝土结构', item_work: '钢筋', total: 1,
        batch_id: 'b1', batch_no: 'IB-001', conclusion: 'pass',
      },
      {
        lot_id: 'GB50204-2015/主体结构/混凝土结构/钢筋/钢筋加工',
        lot_name: '钢筋加工', division: '主体结构',
        subdivision: '混凝土结构', item_work: '钢筋', total: 1,
        batch_id: null, batch_no: null, conclusion: null,
      },
    ],
  });
});

describe('InspectionLotsPage', () => {
  it('加载标准并展示检查项目', async () => {
    renderPage();
    expect(await screen.findByText('钢筋进场检验')).toBeTruthy();
    expect(screen.getByText('主控项目')).toBeTruthy();
    expect(screen.getByText('5.2.1')).toBeTruthy();
    expect(screen.getByText('检查质量证明文件和抽样检验报告。')).toBeTruthy();
    await waitFor(() =>
      expect(inspectionLotsApi.listItems).toHaveBeenCalledWith(
        expect.objectContaining({
          standard_code: 'GB50204-2015',
          standard_version: '2015',
          limit: 50,
          offset: 0,
        }),
      ),
    );
  });

  it('选择项目后展示检验批覆盖情况', async () => {
    renderPage();
    fireEvent.mouseDown(await screen.findByText('选择要对照的项目'));
    fireEvent.click(await screen.findByText('示例住宅小区（PRJ-001）'));

    await waitFor(() =>
      expect(qualityRecordsApi.batches.coverage).toHaveBeenCalledWith(
        'p1', 'GB50204-2015', '2015',
      ),
    );
    expect(await screen.findByText('应建检验批')).toBeTruthy();
    expect(screen.getByText('缺项')).toBeTruthy();
    expect(screen.getByText('IB-001')).toBeTruthy();
  });
});
