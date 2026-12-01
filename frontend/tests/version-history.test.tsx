import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { VersionHistoryPage } from '../src/pages/VersionHistory';
import { documentsApi } from '../src/api/documents';
import type { DocumentDetail, DocumentVersion } from '../src/types/api';

vi.mock('../src/api/documents', () => ({
  documentsApi: {
    get: vi.fn(),
    versions: vi.fn(),
    restore: vi.fn(),
  },
}));

const versions = [
  {
    id: 'v2',
    document_id: 'd1',
    version: 2,
    reason: '人工保存',
    change_summary: '补充检查结论',
    created_by: 'admin',
    created_at: '2026-03-02T10:00:00',
    template_version_id: 'tv1',
    data: { project_name: '示例小区' },
    cells: { A1: '工程名称' },
  },
  {
    id: 'v1',
    document_id: 'd1',
    version: 1,
    reason: '创建',
    change_summary: '',
    created_by: 'admin',
    created_at: '2026-03-01T09:00:00',
    template_version_id: 'tv1',
    data: {},
    cells: {},
  },
] as unknown as DocumentVersion[];

const detail = {
  document: {
    id: 'd1',
    title: '施工技术交底',
    version: 2,
    status: 'editing',
    project_id: 'p1',
  },
} as unknown as DocumentDetail;

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/documents/d1/versions']}>
        <Routes>
          <Route path="/documents/:id/versions" element={<VersionHistoryPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(documentsApi.get).mockResolvedValue(detail);
  vi.mocked(documentsApi.versions).mockResolvedValue(versions);
});

describe('版本历史页', () => {
  it('展示不可变版本列表与当前版本', async () => {
    renderPage();

    expect(await screen.findByText('版本历史')).toBeInTheDocument();
    expect(await screen.findByText('补充检查结论')).toBeInTheDocument();
    expect(screen.getByText('V2')).toBeInTheDocument();
    expect(screen.getByText('V1')).toBeInTheDocument();
    expect(screen.getByText(/当前版本 V2/)).toBeInTheDocument();
    expect(documentsApi.versions).toHaveBeenCalledWith('d1');
  });

  it('点击版本行展示快照数据', async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByText('补充检查结论'));
    expect(await screen.findByText(/版本 V2 数据快照/)).toBeInTheDocument();
    expect(screen.getByText('模板版本 ID')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: '恢复' }).length).toBeGreaterThan(0);
  });
});
