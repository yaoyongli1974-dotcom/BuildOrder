import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ProjectListPage } from '../src/pages/ProjectList';
import { projectsApi } from '../src/api/projects';
import type { Page, Project } from '../src/types/api';

vi.mock('../src/api/projects', () => ({
  projectsApi: {
    list: vi.fn(),
    get: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    archive: vi.fn(),
    unarchive: vi.fn(),
    remove: vi.fn(),
    listMembers: vi.fn(),
    addMember: vi.fn(),
    updateMember: vi.fn(),
    removeMember: vi.fn(),
  },
}));

const project = {
  id: 'p1',
  name: '示例住宅小区1号楼',
  code: 'PRJ-001',
  build_unit: '示例建设单位',
  construction_unit: '示例施工单位',
  supervision_unit: '示例监理单位',
  status: 'active',
  address: '示例市示例路1号',
  project_type: '住宅',
  building_area: 12500,
  floors: 18,
  project_manager: '张工',
  basic_info: {},
  owner_id: 'u1',
  created_at: '2026-01-01T00:00:00',
  updated_at: '2026-03-01T09:00:00',
} as unknown as Project;

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ProjectListPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('项目列表页', () => {
  it('渲染项目真实数据与状态', async () => {
    const page: Page<Project> = {
      items: [project],
      total: 1,
      page: 1,
      page_size: 20,
      pages: 1,
    };
    vi.mocked(projectsApi.list).mockResolvedValue(page);

    renderPage();

    expect(await screen.findByText('示例住宅小区1号楼')).toBeInTheDocument();
    expect(screen.getByText('PRJ-001')).toBeInTheDocument();
    expect(screen.getByText('进行中')).toBeInTheDocument();
    expect(screen.getByText('共 1 个项目')).toBeInTheDocument();
    expect(projectsApi.list).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, page_size: 20 }),
    );
  });

  it('空列表展示明确的空状态而不是假数据', async () => {
    vi.mocked(projectsApi.list).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
      pages: 0,
    });

    renderPage();

    expect(await screen.findByText('暂无项目，点击右上角新建')).toBeInTheDocument();
  });
});
