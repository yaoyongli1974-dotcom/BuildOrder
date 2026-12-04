import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ArchiveCatalogPage } from '../src/pages/ArchiveCatalog';
import { archiveCatalogApi } from '../src/api/archiveCatalog';
import { projectsApi } from '../src/api/projects';
import type { Page, Project } from '../src/types/api';

vi.mock('../src/api/archiveCatalog', () => ({
  archiveCatalogApi: {
    listCatalogs: vi.fn(),
    listItems: vi.fn(),
    coverage: vi.fn(),
  },
}));

vi.mock('../src/api/projects', () => ({
  projectsApi: { list: vi.fn() },
}));

const project = {
  id: 'p1',
  name: '示例住宅小区1号楼',
  code: 'PRJ-001',
  status: 'active',
  project_type: '住宅',
  basic_info: {},
} as unknown as Project;

const coverage = {
  catalog_code: 'JGJT185-2009',
  catalog_version: '2009',
  total: 2,
  covered: 1,
  missing: 1,
  items: [
    {
      catalog_item_id: 'ci-1',
      item_no: 1,
      category_code: 'C5',
      name: '已归档资料',
      volume_id: 'v1',
      archive_code: 'A-001',
    },
    {
      catalog_item_id: 'ci-2',
      item_no: 2,
      category_code: 'C5',
      name: '缺项资料',
      volume_id: null,
      archive_code: null,
    },
  ],
};

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ArchiveCatalogPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function selectProject() {
  await screen.findByText('选择要对照的项目');
  fireEvent.mouseDown(screen.getByText('选择要对照的项目'));
  const option = await screen.findByText('示例住宅小区1号楼（PRJ-001）');
  fireEvent.click(option);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(archiveCatalogApi.listCatalogs).mockResolvedValue([
    {
      catalog_code: 'JGJT185-2009',
      catalog_version: '2009',
      total: 3,
      archived: 2,
      unknown: 1,
    },
  ]);
  vi.mocked(archiveCatalogApi.listItems).mockResolvedValue([]);
  vi.mocked(archiveCatalogApi.coverage).mockResolvedValue(coverage);
  vi.mocked(projectsApi.list).mockResolvedValue({
    items: [project],
    total: 1,
    page: 1,
    page_size: 100,
    pages: 1,
  } as Page<Project>);
});

describe('归档目录缺项对照', () => {
  it('选择项目后按所选目录查询覆盖情况并展示缺项', async () => {
    renderPage();
    await selectProject();

    await waitFor(() =>
      expect(archiveCatalogApi.coverage).toHaveBeenCalledWith(
        'p1',
        'JGJT185-2009',
        '2009',
      ),
    );

    expect(await screen.findByText('已归档资料')).toBeInTheDocument();
    expect(screen.getByText('缺项资料')).toBeInTheDocument();
    expect(screen.getByText('A-001')).toBeInTheDocument();
    expect(screen.getAllByText('缺项').length).toBeGreaterThan(0);
    expect(screen.getByText('归档完成度')).toBeInTheDocument();
    expect(screen.getByText('50%')).toBeInTheDocument();

    const goArchive = screen.getByText('去组卷').closest('a');
    expect(goArchive).toHaveAttribute('href', expect.stringContaining('catalog_item_id=ci-2'));
    expect(goArchive).toHaveAttribute('href', expect.stringContaining('catalog_code=JGJT185-2009'));
  });

  it('只看缺项时隐藏已归档条目', async () => {
    renderPage();
    await selectProject();

    expect(await screen.findByText('已归档资料')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: '只看缺项' }));

    await waitFor(() =>
      expect(screen.queryByText('已归档资料')).not.toBeInTheDocument(),
    );
    expect(screen.getByText('缺项资料')).toBeInTheDocument();
  });

  it('项目下拉按关键词走服务端搜索', async () => {
    renderPage();
    const placeholder = await screen.findByText('选择要对照的项目');
    const input = placeholder.closest('.ant-select')?.querySelector('input');
    expect(input).toBeTruthy();
    fireEvent.change(input!, { target: { value: '示范' } });

    await waitFor(
      () =>
        expect(projectsApi.list).toHaveBeenLastCalledWith({
          page_size: 100,
          search: '示范',
        }),
      { timeout: 2000 },
    );
  });
});
