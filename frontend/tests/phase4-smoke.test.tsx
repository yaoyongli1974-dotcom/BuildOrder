import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import ApprovalsPage from '../src/pages/Approvals';
import QualityRecordsPage from '../src/pages/QualityRecords';
import DocumentApprovalsPage from '../src/pages/DocumentApprovals';
import { approvalsApi, qualityRecordsApi } from '../src/api/qualityRecords';
import { documentsApi, structuresApi } from '../src/api/documents';
import { projectsApi } from '../src/api/projects';

vi.mock('../src/api/qualityRecords', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/qualityRecords')>();
  return {
    ...actual,
    qualityRecordsApi: {
      ...actual.qualityRecordsApi,
      summary: vi.fn(),
      batches: { ...actual.qualityRecordsApi.batches, list: vi.fn() },
      materials: { ...actual.qualityRecordsApi.materials, list: vi.fn() },
      tests: { ...actual.qualityRecordsApi.tests, list: vi.fn() },
      acceptances: { ...actual.qualityRecordsApi.acceptances, list: vi.fn() },
    },
    approvalsApi: {
      ...actual.approvalsApi,
      myApprovals: vi.fn(),
      documentApprovals: vi.fn(),
    },
  };
});

vi.mock('../src/api/documents', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/documents')>();
  return {
    ...actual,
    structuresApi: { ...actual.structuresApi, list: vi.fn() },
    documentsApi: { ...actual.documentsApi, list: vi.fn(), get: vi.fn() },
  };
});

vi.mock('../src/api/projects', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/projects')>();
  return {
    ...actual,
    projectsApi: { ...actual.projectsApi, listMembers: vi.fn() },
  };
});

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/projects/:id/quality-records" element={<QualityRecordsPage />} />
          <Route path="/approvals" element={<ApprovalsPage />} />
          <Route path="/documents/:id/approvals" element={<DocumentApprovalsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Phase 4 页面冒烟', () => {
  it('质量验收页渲染统计与四个页签', async () => {
    vi.mocked(qualityRecordsApi.summary).mockResolvedValue({
      inspection_batches: { total: 2, by_conclusion: { pending: 1 } },
      materials: { total: 3, recheck_required: 1, by_recheck_result: { unqualified: 1 } },
      tests: { total: 1, by_result: {} },
      acceptances: { total: 1, by_type: {} },
    });
    vi.mocked(qualityRecordsApi.batches.list).mockResolvedValue([]);
    vi.mocked(qualityRecordsApi.materials.list).mockResolvedValue([]);
    vi.mocked(qualityRecordsApi.tests.list).mockResolvedValue([]);
    vi.mocked(qualityRecordsApi.acceptances.list).mockResolvedValue([]);
    vi.mocked(structuresApi.list).mockResolvedValue([]);
    vi.mocked(documentsApi.list).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 200 } as never);

    renderAt('/projects/p1/quality-records');
    expect(await screen.findByRole('heading', { name: '质量验收' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: '检验批' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: '材料' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: '试验' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: '验收' })).toBeInTheDocument();
  });

  it('审核待办页展示任务并可打开处理弹窗', async () => {
    vi.mocked(approvalsApi.myApprovals).mockResolvedValue([{
      id: 't1', project_id: 'p1', project_name: '一号工程', document_id: 'd1',
      document_title: '混凝土检验批', document_status: 'reviewing', step_no: 2,
      step_role: 'supervisor', assignee_id: 'u1', status: 'in_progress', round: 1,
      due_at: '2020-01-01T00:00:00', created_at: '2026-01-01T00:00:00',
    }]);
    renderAt('/approvals');
    expect(await screen.findByText('混凝土检验批')).toBeInTheDocument();
    expect(screen.getByText('监理')).toBeInTheDocument();
    expect(screen.getByText('逾期')).toBeInTheDocument();
  });

  it('资料审核页展示审核链与签认声明', async () => {
    vi.mocked(documentsApi.get).mockResolvedValue({
      document: {
        id: 'd1', project_id: 'p1', title: '混凝土检验批', status: 'completed',
        code: 'D-001', created_by: 'u1', version: 1,
      },
    } as never);
    vi.mocked(approvalsApi.documentApprovals).mockResolvedValue({
      document_id: 'd1', document_status: 'completed', workflow_state: 'withdrawn',
      stale_review: false, round: 0, tasks: [], records: [], signatures: [],
    });
    vi.mocked(projectsApi.listMembers).mockResolvedValue([]);

    renderAt('/documents/d1/approvals');
    expect(await screen.findByText('审核记录 · 混凝土检验批')).toBeInTheDocument();
    expect(screen.getAllByText('本签认为业务确认记录，不具电子签名/电子签章法律效力').length).toBeGreaterThan(0);
  });
});
