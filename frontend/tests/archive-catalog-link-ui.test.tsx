import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ArchivePage from '../src/pages/Archive';
import { archiveApi } from '../src/api/archive';
import { archiveCatalogApi } from '../src/api/archiveCatalog';
import { documentsApi } from '../src/api/documents';

vi.mock('../src/api/archive', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/archive')>();
  return {
    ...actual,
    archiveApi: {
      ...actual.archiveApi,
      list: vi.fn(),
      get: vi.fn(),
      summary: vi.fn(),
    },
  };
});

vi.mock('../src/api/archiveCatalog', () => ({
  archiveCatalogApi: {
    listCatalogs: vi.fn(),
    listItems: vi.fn(),
    coverage: vi.fn(),
  },
}));

vi.mock('../src/api/documents', () => ({
  documentsApi: { list: vi.fn() },
}));

const volume = {
  id: 'v1',
  project_id: 'p1',
  volume_no: 'VOL-1',
  title: '施工资料',
  category: 'construction',
  status: 'draft',
  handover_to: '',
  handover_at: '',
  handover_evidence: {},
  remark: '',
  item_count: 0,
  created_at: '2026-01-01T00:00:00',
};

const catalogItem = {
  id: 'ci-2',
  catalog_code: 'JGJT185-2009',
  catalog_version: '2009',
  item_no: 2,
  page_no: 3,
  category_code: 'C5',
  category_name: '施工记录',
  group_title: '',
  name: '缺项资料',
  source: '施工单位',
  construction_state: 'archive',
  supervision_state: 'none',
  owner_state: 'none',
  archive_state: 'archive',
  note: '',
};

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/projects/:id/archive" element={<ArchivePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(archiveApi.list).mockResolvedValue([volume] as never);
  vi.mocked(archiveApi.get).mockResolvedValue({ volume, items: [] } as never);
  vi.mocked(archiveApi.summary).mockResolvedValue({
    volumes: 1,
    items: 0,
    by_status: { draft: 1 },
  } as never);
  vi.mocked(archiveCatalogApi.listCatalogs).mockResolvedValue([
    {
      catalog_code: 'JGJT185-2009',
      catalog_version: '2009',
      total: 3,
      archived: 2,
      unknown: 0,
    },
  ]);
  vi.mocked(archiveCatalogApi.listItems).mockResolvedValue([catalogItem] as never);
  vi.mocked(documentsApi.list).mockResolvedValue({
    items: [],
    total: 0,
    page: 1,
    page_size: 200,
    pages: 0,
  } as never);
});

const link = '/projects/p1/archive?catalog_item_id=ci-2&catalog_code=JGJT185-2009'
  + '&catalog_version=2009&label=' + encodeURIComponent('2 · 缺项资料');

describe('缺项对照 → 组卷挂接', () => {
  it('带目录条目进入组卷页时提示待挂接，并预填添加表单', async () => {
    renderAt(link);

    expect(await screen.findByText('来自缺项对照：2 · 缺项资料')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '添加资料' }));

    expect(await screen.findByText('归档目录（可选）')).toBeInTheDocument();
    // 预填的目录条目在选项加载后显示为名称，而不是裸 id
    expect(await screen.findByText('2 · 缺项资料')).toBeInTheDocument();
    await screen.findByText('JGJT185-2009（2009）· 3 条');
  }, 15000);
});
