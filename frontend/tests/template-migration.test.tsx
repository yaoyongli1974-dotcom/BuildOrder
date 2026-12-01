import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TemplateMigrationPage } from '../src/pages/TemplateMigration';
import { documentsApi } from '../src/api/documents';
import { templatesApi } from '../src/api/templates';
import type { DocumentDetail, TemplateVersion } from '../src/types/api';

vi.mock('../src/api/documents', () => ({
  documentsApi: {
    get: vi.fn(),
    previewMigration: vi.fn(),
    migrate: vi.fn(),
    migrations: vi.fn(),
  },
}));
vi.mock('../src/api/templates', () => ({
  templatesApi: { get: vi.fn() },
}));

const detail = {
  document: {
    id: 'd1', project_id: 'p1', category_id: null, template_id: 't1',
    template_version_id: 'tv1', structure_node_id: null, title: '检验批记录',
    code: 'D-1', status: 'editing', version: 2, created_by: 'u1', updated_by: 'u1',
    created_at: '2026-01-01T00:00:00', updated_at: '2026-01-02T00:00:00',
  },
  data: { a: '历史值' },
  cells: { A2: '历史值' },
  computed: {},
  formulas: {},
  formula_results: {},
  formula_errors: {},
  template: {
    id: 't1', template_code: 'T-1', template_name: '示例模板', version: 1,
    field_schema: { fields: [{ name: 'a', label: 'A', type: 'text' }] },
    table_layout: { rows: 3, cols: 3, merges: [] },
    validation_rules: {}, print_config: {},
  },
  project_info: { name: '示例工程' },
} as unknown as DocumentDetail;

const targetVersion = {
  id: 'tv2', template_id: 't1', version: 2,
  field_schema: { fields: [
    { name: 'a_name', label: 'A 新', type: 'text' },
    { name: 'b', label: 'B', type: 'number' },
  ] },
  table_layout: { rows: 3, cols: 3, merges: [] },
  validation_rules: {}, print_config: {}, status: 'published',
  change_summary: '字段重命名', created_at: '2026-02-01T00:00:00',
} as unknown as TemplateVersion;

const preview = {
  document_id: 'd1', source_template_id: 't1', source_template_version_id: 'tv1',
  source_version: 1, target_template_id: 't1', target_template_version_id: 'tv2',
  target_version: 2, source_data_version: 2, layout_mode: 'target',
  field_mappings: [], added_fields: ['b'], removed_fields: [], changed_fields: [
    { source: 'a', target: 'a_name', kind: 'renamed' },
  ], layout: {}, rules: {}, unmapped_data: [], conflicts: [], errors: [],
  validation: { valid: true, issues: [], error_count: 0, warning_count: 0 },
  lost_cells: [], data_preview: { a_name: '历史值' }, cells_preview_count: 1,
  can_migrate: true,
};

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/documents/d1/migrate']}>
        <Routes><Route path="/documents/:id/migrate" element={<TemplateMigrationPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(documentsApi.get).mockResolvedValue(detail);
  vi.mocked(templatesApi.get).mockResolvedValue({
    template: {
      id: 't1', template_code: 'T-1', template_name: '示例模板', category: '',
      professional_type: '', applicable_region: '', standard_reference: '',
      current_version: 2, status: 'published', source_note: '', description: '',
      created_at: '', updated_at: '',
    },
    versions: [targetVersion],
  } as never);
  vi.mocked(documentsApi.migrations).mockResolvedValue([]);
});

describe('模板迁移预览', () => {
  it('选择目标版本后生成只读差异预览并展示新增/变更字段', async () => {
    vi.mocked(documentsApi.previewMigration).mockResolvedValue(preview as never);
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText('模板版本迁移')).toBeInTheDocument();
    fireEvent.mouseDown(screen.getByRole('combobox'));
    const option = await screen.findByText(/V2 · 字段重命名/);
    await user.click(option);
    await user.click(screen.getByRole('button', { name: /生成迁移预览/ }));

    await waitFor(() => expect(documentsApi.previewMigration).toHaveBeenCalled());
    const [, versionId, mapping] = vi.mocked(documentsApi.previewMigration).mock.calls[0];
    expect(versionId).toBe('tv2');
    expect((mapping as { layout: string }).layout).toBe('target');
    expect(await screen.findByText('通过')).toBeInTheDocument();
    expect(screen.getByText('b')).toBeInTheDocument();
    expect(screen.getByText('重命名')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /确认执行迁移/ })).toBeEnabled();
  }, 15000);
});
