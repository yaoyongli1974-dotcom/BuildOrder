import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CategoryPage } from '../src/pages/CategoryManage';
import { categoriesApi } from '../src/api/documents';
import type { Category } from '../src/types/api';

vi.mock('../src/api/documents', () => ({
  categoriesApi: {
    list: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    remove: vi.fn(),
  },
}));

const tree = [
  {
    id: 'c1',
    name: '施工管理资料',
    code: 'CAT-01',
    parent_id: null,
    sort_order: 0,
    document_count: 3,
    children: [
      {
        id: 'c2',
        name: '技术交底',
        code: 'CAT-01-01',
        parent_id: 'c1',
        sort_order: 0,
        document_count: 2,
        children: [],
      },
    ],
  },
] as unknown as Category[];

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/projects/p1/categories']}>
        <Routes>
          <Route path="/projects/:id/categories" element={<CategoryPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('资料目录页', () => {
  it('按树形展示目录及资料数量', async () => {
    vi.mocked(categoriesApi.list).mockResolvedValue(tree);

    renderPage();

    expect(await screen.findByText('施工管理资料')).toBeInTheDocument();
    expect(screen.getByText('技术交底')).toBeInTheDocument();
    expect(screen.getByText('资料目录管理')).toBeInTheDocument();
    expect(categoriesApi.list).toHaveBeenCalledWith('p1');
  });

  it('无目录时给出明确引导', async () => {
    vi.mocked(categoriesApi.list).mockResolvedValue([]);

    renderPage();

    expect(
      await screen.findByText('尚未建立资料目录，点击右上角「新建目录」开始'),
    ).toBeInTheDocument();
  });
});
