import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { ReviewTasksPage } from '../src/pages/ReviewTasks';
import { reviewsApi } from '../src/api/templates';

vi.mock('../src/api/templates', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/templates')>();
  return {
    ...actual,
    reviewsApi: {
      ...actual.reviewsApi,
      tasks: vi.fn(),
    },
  };
});

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter><ReviewTasksPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('审核待办页面', () => {
  it('展示待办任务、会签模式与模板入口', async () => {
    vi.mocked(reviewsApi.tasks).mockResolvedValue([{
      review_id: 'r1', step_id: 's1', step_status: 'pending', review_state: 'reviewing',
      template_id: 't1', template_name: '混凝土检验批模板', template_code: 'T-001',
      version_id: 'v1', mode: 'parallel', required_approvals: 2,
      submitted_at: '2026-12-01T10:00:00', due_at: null,
    }]);
    renderPage();
    expect(await screen.findByText('混凝土检验批模板')).toBeInTheDocument();
    expect(screen.getByText('T-001')).toBeInTheDocument();
    expect(screen.getByText('parallel')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /通\s*过/ })).toBeInTheDocument();
  });

  it('空待办展示空表格而不是虚构任务', async () => {
    vi.mocked(reviewsApi.tasks).mockResolvedValue([]);
    renderPage();
    expect(await screen.findByText('我的待办')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /通\s*过/ })).toBeNull();
  });
});
