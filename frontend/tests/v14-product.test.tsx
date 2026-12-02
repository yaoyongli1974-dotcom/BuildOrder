import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ProjectWorkbenchPage } from '../src/pages/ProjectWorkbench';
import { QualityCenterPage } from '../src/pages/QualityCenter';
import { BillingPage } from '../src/pages/Billing';
import { CatalogCenterPage } from '../src/pages/CatalogCenter';
import { BatchCenterPage } from '../src/pages/BatchCenter';
import { productApi } from '../src/api/product';
import { billingApi } from '../src/api/billing';
import { categoriesApi } from '../src/api/documents';
import { templatesApi } from '../src/api/templates';
import { useAuthStore } from '../src/store/auth';

vi.mock('../src/api/product', () => ({
  productApi: {
    workbench: vi.fn(), catalogs: vi.fn(), applyCatalog: vi.fn(), publishCatalog: vi.fn(),
    createCatalog: vi.fn(), qualitySummary: vi.fn(), qualityIssues: vi.fn(),
    qualityRuns: vi.fn(), qualityCheck: vi.fn(), resolveIssue: vi.fn(),
    generationJobs: vi.fn(), createGenerationJob: vi.fn(), retryGenerationJob: vi.fn(),
    exportBatches: vi.fn(), createExportBatch: vi.fn(), downloadExportBatch: vi.fn(),
  },
  downloadExportBatch: vi.fn(),
}));
vi.mock('../src/api/billing', () => ({
  billingApi: {
    entitlements: vi.fn(), plans: vi.fn(), events: vi.fn(),
    subscribe: vi.fn(), startTrial: vi.fn(), cancel: vi.fn(),
  },
}));
vi.mock('../src/api/documents', () => ({
  categoriesApi: { list: vi.fn() },
  documentsApi: { list: vi.fn(), versions: vi.fn() },
}));
vi.mock('../src/api/templates', () => ({
  templatesApi: { list: vi.fn(), get: vi.fn() },
  reviewsApi: { tasks: vi.fn() },
}));

function renderAt(path: string, route: string, element: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes><Route path={route} element={element} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const workbench = {
  project_id: 'p1', name: '滨江花园 1 号楼', code: 'P-001', status: 'active', stage: '主体施工',
  project_type: '住宅', basic_info: {}, units: { build_unit: '示例建设单位', construction_unit: '示例施工单位' },
  totals: { documents: 4, completed: 2, pending: 2, members: 2, categories: 1 },
  status_counts: { draft: 1, editing: 1, completed: 2, archived: 0 },
  completion_rate: 50, categories: [{ id: 'c1', name: '施工资料', code: 'C01', total: 4, completed: 2, pending: 2, completion_rate: 50 }],
  members: [{ id: 'm1', username: 'zhang', full_name: '张工', role: 'owner' }],
  todos: [{ document_id: 'd1', title: '隐蔽工程验收记录', status: 'draft', reason: '待编制' }],
  recent_activity: [], quality: { open_issues: { error: 2, warning: 1, info: 0 }, latest_run: null },
  catalog: { catalog_code: 'RES', catalog_version: 2, node_count: 8 },
};

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ user: { id: 'u1', username: 'admin', role: 'system_admin' } as never });
  vi.mocked(categoriesApi.list).mockResolvedValue([{ id: 'c1', name: '施工资料', code: 'C01' } as never]);
  vi.mocked(templatesApi.list).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50, pages: 0 } as never);
  vi.mocked(templatesApi.get).mockResolvedValue({ template: {}, versions: [] } as never);
});

describe('v1.4 产品页面', () => {
  it('工程工作台展示真实统计与完成率（不再二次乘 100）', async () => {
    vi.mocked(productApi.workbench).mockResolvedValue(workbench as never);
    renderAt('/projects/p1/workbench', '/projects/:id/workbench', <ProjectWorkbenchPage />);
    expect(await screen.findByText('滨江花园 1 号楼')).toBeInTheDocument();
    expect(screen.getByText('50%')).toBeInTheDocument();
    expect(screen.getAllByText('2').length).toBeGreaterThan(0);
    expect(screen.getByText('隐蔽工程验收记录')).toBeInTheDocument();
  });

  it('质量中心展示问题、定位与免责声明', async () => {
    vi.mocked(productApi.qualitySummary).mockResolvedValue({ open_by_severity: { error: 1, warning: 0, info: 0 }, resolved_count: 2 } as never);
    vi.mocked(productApi.qualityIssues).mockResolvedValue([{
      id: 'i1', severity: 'error', document_id: 'd1', document_title: '隐蔽工程验收记录',
      rule_code: 'required', rule_name: '必填字段缺失', message: '缺少 验收日期', suggestion: '补充验收日期',
      location: 'A1', created_at: '2026-12-01T10:00:00',
    }] as never);
    vi.mocked(productApi.qualityRuns).mockResolvedValue([] as never);
    renderAt('/projects/p1/quality', '/projects/:id/quality', <QualityCenterPage />);
    expect(await screen.findByText('必填字段缺失')).toBeInTheDocument();
    expect(screen.getByText('缺少 验收日期')).toBeInTheDocument();
    expect(screen.getByText('检查结论不等于合规认定')).toBeInTheDocument();
  });

  it('套餐页展示后端权益与免费版限制，不虚构支付', async () => {
    vi.mocked(billingApi.entitlements).mockResolvedValue({
      plan_code: 'free', plan_name: '免费体验版', status: 'free', items: [
        { key: 'max_projects', label: '工程数量', limit: 20, used: 3 },
        { key: 'quality_advanced', label: '高级质量检查', enabled: false },
      ],
    } as never);
    vi.mocked(billingApi.plans).mockResolvedValue([
      { code: 'free', name: '免费体验版', price_cents: 0, currency: 'CNY', description: '体验', trial_days: 0, features: { max_projects: 20 } },
      { code: 'pro', name: '个人专业版', price_cents: 9900, currency: 'CNY', description: '专业', trial_days: 14, features: { max_projects: null, quality_advanced: true } },
    ] as never);
    vi.mocked(billingApi.events).mockResolvedValue([] as never);
    renderAt('/billing', '/billing', <BillingPage />);
    expect((await screen.findAllByText('免费体验版')).length).toBeGreaterThan(0);
    expect(screen.getByText('3 / 20')).toBeInTheDocument();
    expect(screen.getByText(/不接入真实支付/)).toBeInTheDocument();
  });

  it('资料目录中心展示版本与发布状态', async () => {
    vi.mocked(productApi.catalogs).mockResolvedValue([{
      id: 'cat1', code: 'RES', name: '住宅工程资料目录', version: 2, latest_version: 2,
      status: 'published', items: [{ code: '01', name: '施工资料' }], published_at: '2026-12-01T09:00:00',
    }] as never);
    renderAt('/catalogs', '/catalogs', <CatalogCenterPage />);
    expect(await screen.findByText('住宅工程资料目录')).toBeInTheDocument();
    expect(screen.getByText('RES')).toBeInTheDocument();
  });

  it('批量中心展示生成与导出任务及失败重试入口', async () => {
    vi.mocked(productApi.generationJobs).mockResolvedValue([{
      id: 'g1', status: 'partial_failed', template_name: '检验批', total_count: 5, succeeded_count: 4,
      failed_count: 1, skipped_count: 0, progress: 100, created_at: '2026-12-01T09:00:00',
    }] as never);
    vi.mocked(productApi.exportBatches).mockResolvedValue([{
      id: 'b1', format: 'xlsx', status: 'done', document_count: 4, file_name: '导出.zip',
      file_size: 2048, created_at: '2026-12-01T09:00:00',
    }] as never);
    vi.mocked(billingApi.entitlements).mockResolvedValue({ items: [], plan_code: 'pro' } as never);
    renderAt('/projects/p1/batches', '/projects/:id/batches', <BatchCenterPage />);
    expect((await screen.findAllByText('批量编制')).length).toBeGreaterThan(0);
    expect(await screen.findByText('部分失败')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /重\s*试/ })).toBeInTheDocument();
  });
});
