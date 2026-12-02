import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AssistPage from '../src/pages/Assist';
import PortfolioPage from '../src/pages/Portfolio';
import { assistApi } from '../src/api/assist';
import { organizationsApi } from '../src/api/organizations';

vi.mock('../src/api/assist', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/assist')>();
  return {
    ...actual,
    assistApi: {
      ...actual.assistApi,
      templateRecommendations: vi.fn(),
      explanations: vi.fn(),
      conflicts: vi.fn(),
      clauses: vi.fn(),
      usage: vi.fn(),
      portfolio: vi.fn(),
    },
  };
});

vi.mock('../src/api/organizations', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/organizations')>();
  return {
    ...actual,
    organizationsApi: { ...actual.organizationsApi, list: vi.fn() },
  };
});

const DISCLAIMER =
  '以下为标准条文原文摘录及其出处，供人工查阅；不构成合规结论，也不替代项目所在地主管部门的正式文件。';

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/projects/:id/assist" element={<AssistPage />} />
          <Route path="/portfolio" element={<PortfolioPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Phase 6 页面冒烟', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(assistApi.templateRecommendations).mockResolvedValue({
      source: 'rules',
      project_id: 'p1',
      total: 0,
      items: [],
    });
  });

  it('AI 辅助页默认展示模板推荐及规则推导标签', async () => {
    vi.mocked(assistApi.templateRecommendations).mockResolvedValue({
      source: 'rules',
      project_id: 'p1',
      total: 1,
      items: [{
        plan_item_id: 'i1',
        category_code: 'C01',
        category_name: '混凝土检验批',
        current_template_code: '',
        candidates: [{
          template_code: 'TPL-001',
          template_name: '混凝土检验批模板',
          score: 6,
          match_reason: '专业一致、名称匹配',
        }],
        note: '',
      }],
    });

    renderAt('/projects/p1/assist');
    expect(await screen.findByRole('heading', { name: 'AI 辅助' })).toBeInTheDocument();
    expect(await screen.findByText('混凝土检验批')).toBeInTheDocument();
    expect(screen.getByText('TPL-001')).toBeInTheDocument();
    expect(screen.getByText('6 分')).toBeInTheDocument();
    expect(screen.getAllByText('规则推导，非 AI 生成').length).toBeGreaterThan(0);
    expect(screen.getByRole('tab', { name: 'AI 辅助' })).toBeInTheDocument();
  }, 30000);

  it('条文查询展示原文与后端 disclaimer 原文', async () => {
    const user = userEvent.setup();
    vi.mocked(assistApi.clauses).mockResolvedValue({
      source: 'rules',
      disclaimer: DISCLAIMER,
      total: 1,
      items: [{
        code: 'GB 50300',
        clause_no: '5.0.1',
        title: '检验批质量验收',
        content: '检验批质量验收应按主控项目和一般项目进行。',
        source_document: '建筑工程施工质量验收统一标准',
        source_url: '',
        version: '2013',
      }],
    });

    renderAt('/projects/p1/assist');
    await screen.findByRole('heading', { name: 'AI 辅助' });
    await user.click(screen.getByRole('tab', { name: '条文查询' }));

    await user.type(screen.getByPlaceholderText('标准编码，如 GB 50300'), 'GB 50300');
    await user.click(screen.getByRole('button', { name: /查询/ }));

    expect(await screen.findByText(DISCLAIMER)).toBeInTheDocument();
    expect(await screen.findByText(/检验批质量验收应按主控项目/)).toBeInTheDocument();
    expect(screen.getByText('建筑工程施工质量验收统一标准')).toBeInTheDocument();
    expect(assistApi.clauses).toHaveBeenCalledWith('p1', { code: 'GB 50300' });
  }, 30000);

  it('多项目视图展示组织统计与项目台账入口', async () => {
    vi.mocked(organizationsApi.list).mockResolvedValue([{
      id: 'org1',
      name: '示例企业',
      code: 'ORG1',
      status: 'active',
      plan: 'pro',
      license_status: 'valid',
    }]);
    vi.mocked(assistApi.portfolio).mockResolvedValue({
      source: 'rules',
      organization_id: 'org1',
      project_count: 1,
      total_items: 10,
      done_items: 6,
      completion_rate: 0.6,
      projects: [{
        project_id: 'p1',
        name: '一号住宅楼',
        code: 'PRJ-001',
        status: 'active',
        total: 10,
        done: 6,
        completion_rate: 0.6,
        overdue: 2,
      }],
    });

    renderAt('/portfolio');
    expect(await screen.findByRole('heading', { name: '多项目视图' })).toBeInTheDocument();
    expect(await screen.findByText('一号住宅楼')).toBeInTheDocument();
    expect(screen.getByText('项目数')).toBeInTheDocument();
    expect(screen.getAllByText('计划项').length).toBeGreaterThan(0);
    expect(screen.getAllByText('完成率').length).toBeGreaterThan(0);
    expect(screen.getAllByText('60.0%').length).toBeGreaterThan(0);
    const ledgerLink = screen.getByRole('link', { name: '查看台账' });
    expect(ledgerLink).toHaveAttribute('href', '/projects/p1/ledger');
  }, 30000);
});
