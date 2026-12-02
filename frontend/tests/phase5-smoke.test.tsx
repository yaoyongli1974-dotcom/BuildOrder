import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import LedgerPage from '../src/pages/Ledger';
import ArchivePage from '../src/pages/Archive';
import { ledgerApi } from '../src/api/ledger';
import { archiveApi } from '../src/api/archive';
import { plansApi } from '../src/api/plans';

vi.mock('../src/api/ledger', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/ledger')>();
  return {
    ...actual,
    ledgerApi: {
      ...actual.ledgerApi,
      get: vi.fn(),
      missing: vi.fn(),
      missingCsv: vi.fn(),
    },
  };
});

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

vi.mock('../src/api/plans', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/plans')>();
  return {
    ...actual,
    plansApi: { ...actual.plansApi, list: vi.fn() },
  };
});

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/projects/:id/ledger" element={<LedgerPage />} />
          <Route path="/projects/:id/archive" element={<ArchivePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Phase 5 页面冒烟', () => {
  it('资料台账页渲染统计、筛选与矩阵视图', async () => {
    vi.mocked(plansApi.list).mockResolvedValue([{
      id: 'plan1', project_id: 'p1', code: 'PLAN', version: 1, status: 'active',
      summary: {}, generated_at: '2026-01-01T00:00:00', created_at: '2026-01-01T00:00:00',
    }]);
    vi.mocked(ledgerApi.get).mockResolvedValue({
      plan_id: 'plan1',
      summary: {
        total: 2, done: 1, completion_rate: 0.5, overdue: 1,
        by_status: { approved: 1, pending: 1 },
        by_source: { catalog: 2 },
        by_owner: {},
        plan_code: 'PLAN',
        plan_version: 1,
      },
      rows: [
        {
          item_id: 'i1', plan_id: 'plan1', category_code: 'C1', category_name: '混凝土检验批',
          location_key: '1#楼', location_name: '1#楼', status: 'approved', status_label: '已通过',
          source: 'catalog', source_label: '目录', required_qty: 1, document_id: 'd1',
          document_title: '混凝土检验批记录', document_status: 'approved', owner_id: null,
          due_date: '2026-01-01', overdue: false,
        },
        {
          item_id: 'i2', plan_id: 'plan1', category_code: 'C1', category_name: '混凝土检验批',
          location_key: '2#楼', location_name: '2#楼', status: 'pending', status_label: '待编制',
          source: 'catalog', source_label: '目录', required_qty: 1, document_id: null,
          document_title: '', document_status: '', owner_id: null,
          due_date: '2026-01-01', overdue: true,
        },
      ],
      matrix: {
        locations: ['1#楼', '2#楼'],
        categories: [{
          code: 'C1', name: '混凝土检验批',
          cells: {
            '1#楼': { total: 1, done: 1, statuses: ['approved'] },
            '2#楼': { total: 1, done: 0, statuses: ['pending'] },
          },
          total: 2, done: 1,
        }],
      },
    });

    renderAt('/projects/p1/ledger');
    expect(await screen.findByRole('heading', { name: '资料台账' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: '矩阵视图' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /导出缺项清单/ })).toBeInTheDocument();
    expect(screen.getByText('混凝土检验批记录')).toBeInTheDocument();
    expect(screen.getByText('完成率')).toBeInTheDocument();
  });

  it('组卷归档页渲染案卷列表与卷内目录', async () => {
    const volume = {
      id: 'v1', project_id: 'p1', volume_no: 'VOL-001', title: '主体结构施工资料',
      category: 'construction', status: 'draft', handover_to: '', handover_at: '',
      handover_evidence: {}, remark: '', item_count: 1, created_at: '2026-01-01T00:00:00',
    };
    const items = [{
      id: 'ai1', volume_id: 'v1', document_id: 'd1', document_version_id: 'dv1',
      order_no: 1, archive_code: 'JZ-001', title_snapshot: '混凝土检验批记录',
      version_snapshot: 2, note: '', document_status: 'approved',
      created_at: '2026-01-01T00:00:00',
    }];
    vi.mocked(archiveApi.list).mockResolvedValue([volume]);
    vi.mocked(archiveApi.summary).mockResolvedValue({
      volumes: 1, items: 1, by_status: { draft: 1 },
    });
    vi.mocked(archiveApi.get).mockResolvedValue({ volume, items });

    renderAt('/projects/p1/archive');
    expect(await screen.findByRole('heading', { name: '组卷归档' })).toBeInTheDocument();
    expect(await screen.findByText('混凝土检验批记录')).toBeInTheDocument();
    expect(screen.getByText('VOL-001')).toBeInTheDocument();
    expect(screen.getAllByText('草稿').length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: /新建案卷/ })).toBeInTheDocument();
  });
});
