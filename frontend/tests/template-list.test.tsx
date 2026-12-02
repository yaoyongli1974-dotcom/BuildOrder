import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TemplateListPage } from '../src/pages/TemplateList';
import { templatesApi } from '../src/api/templates';
import { useAuthStore } from '../src/store/auth';
import type { Page, TemplateMeta, User } from '../src/types/api';

vi.mock('../src/api/templates', () => ({
  templatesApi: {
    list: vi.fn(),
    get: vi.fn(),
    validate: vi.fn(),
    create: vi.fn(),
    publish: vi.fn(),
    createVersion: vi.fn(),
    meta: vi.fn(),
    changeStatus: vi.fn(),
  },
}));

const template = {
  id: 't1',
  template_code: 'TPL-QUA-005',
  template_name: '质量检查记录（示例）',
  category: '质量控制',
  professional_type: '建筑工程',
  current_version: 1,
  status: 'published',
  applicable_region: '示例',
  standard_reference: '示例',
  source_note: '原创示例',
  description: '示例模板',
  created_at: '2026-01-01T00:00:00',
  updated_at: '2026-03-01T00:00:00',
} as unknown as TemplateMeta;

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <TemplateListPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.getState().setTokens({
    access_token: 'a',
    refresh_token: 'r',
    expires_in: 60,
  });
  useAuthStore.getState().setUser({
    id: 'u1',
    email: 'admin@example.com',
    username: 'admin',
    full_name: '管理员',
    role: 'system_admin',
    is_active: true,
  } as User);
});

describe('模板列表页', () => {
  it('只展示真实模板数据与当前版本', async () => {
    const page: Page<TemplateMeta> = {
      items: [template],
      total: 1,
      page: 1,
      page_size: 20,
      pages: 1,
    };
    vi.mocked(templatesApi.list).mockResolvedValue(page);
    vi.mocked(templatesApi.meta).mockResolvedValue({
      categories: ['质量控制'], professional_types: ['建筑工程'], regions: ['示例'],
      standard_versions: ['模板 v1.0'], document_types: ['质量记录'],
      project_types: ['房屋建筑工程'], tags: [], stages: [], document_categories: [],
      statuses: ['published'],
    });

    renderPage();

    expect(await screen.findByText('质量检查记录（示例）')).toBeInTheDocument();
    expect(screen.getByText('TPL-QUA-005')).toBeInTheDocument();
    expect(screen.getByText('V1')).toBeInTheDocument();
    expect(screen.getByText('共 1 个模板')).toBeInTheDocument();
  });

  it('系统管理员可见新建入口', async () => {
    vi.mocked(templatesApi.meta).mockResolvedValue({
      categories: [], professional_types: [], regions: [], standard_versions: [],
      document_types: [], project_types: [], tags: [], stages: [],
      document_categories: [], statuses: [],
    });
    vi.mocked(templatesApi.list).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
      pages: 0,
    });

    renderPage();

    expect(await screen.findByText('暂无模板，管理员可创建模板')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /新建模板/ })).toBeInTheDocument();
  });
});
