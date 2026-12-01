import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DocumentEditorPage } from '../src/pages/DocumentEditor';
import { categoriesApi, documentsApi } from '../src/api/documents';
import type { DocumentDetail, TableLayout } from '../src/types/api';

vi.mock('../src/api/documents', () => ({
  documentsApi: {
    get: vi.fn(),
    save: vi.fn(),
    validate: vi.fn(),
    list: vi.fn(),
  },
  categoriesApi: {
    list: vi.fn(),
  },
}));

const detail = {
  document: {
    id: 'd1',
    project_id: 'p1',
    category_id: 'c1',
    template_id: 't1',
    template_version_id: 'tv1',
    structure_node_id: null,
    title: '施工检查记录',
    code: 'D-001',
    status: 'editing',
    version: 3,
    created_by: 'u1',
    updated_by: 'u1',
    created_at: '2026-03-01T09:00:00',
    updated_at: '2026-03-02T10:00:00',
  },
  data: { inspector: '张工' },
  cells: {
    A1: '工程名称',
    B1: '示例小区',
    A2: '检查结论',
    B2: '合格',
  },
  computed: {},
  template: {
    id: 't1',
    template_code: 'T-001',
    template_name: '施工检查模板',
    version: 1,
    field_schema: {
      fields: [{ name: 'inspector', label: '检查人', type: 'text' }],
    },
    table_layout: {
      rows: 3,
      cols: 2,
      headerRows: 1,
      merges: [],
      rowHeights: [10, 12, 12],
      colWidths: [120, 200],
    },
    validation_rules: {},
    print_config: {
      page_size: 'A4',
      orientation: 'portrait',
      margins: { top: 15, bottom: 15, left: 12, right: 12 },
    },
  },
  project_info: { name: '示例工程' },
} as unknown as DocumentDetail;

function renderEditor() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/documents/d1/edit']}>
        <Routes>
          <Route path="/documents/:id/edit" element={<DocumentEditorPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(documentsApi.get).mockResolvedValue(detail);
  vi.mocked(categoriesApi.list).mockResolvedValue([]);
  vi.mocked(documentsApi.save).mockResolvedValue({
    document: { ...detail.document, version: 4 },
    created_new_version: true,
    message: '保存成功',
  });
});

describe('资料编辑器结构操作', () => {
  it('插入行后保存，payload 的 data.__layout 与 cells 同步且保留字段数据', async () => {
    renderEditor();

    fireEvent.click(await screen.findByLabelText('单元格 A1'));
    fireEvent.click(screen.getByText('插入行').closest('button')!);

    // 原第一行内容下移到第二行
    expect(screen.getByLabelText('单元格 A2')).toHaveValue('工程名称');
    expect(screen.getByLabelText('单元格 B2')).toHaveValue('示例小区');

    fireEvent.click(screen.getByText('保存').closest('button')!);

    await waitFor(() => expect(documentsApi.save).toHaveBeenCalled());
    const call = vi.mocked(documentsApi.save).mock.calls.find(
      ([, payload]) => (payload.data.__layout as TableLayout | undefined)?.rows === 4,
    );
    expect(call).toBeTruthy();
    const [documentId, payload] = call!;
    const layout = payload.data.__layout as TableLayout;
    expect(documentId).toBe('d1');
    expect(layout.rows).toBe(4);
    expect(layout.cols).toBe(2);
    expect(layout.headerRows).toBe(1);
    expect(layout.rowHeights).toEqual([10, 10, 12, 12]);
    expect(layout.colWidths).toEqual([120, 200]);
    expect(layout.merges).toEqual([]);
    expect(payload.data.__merges).toEqual([]);
    expect(payload.data.inspector).toBe('张工');
    expect((payload.cells as Record<string, { value: string }>).A2.value).toBe('工程名称');
    expect((payload.cells as Record<string, { value: string }>).B2.value).toBe('示例小区');
  });

  it('删除列后保存，payload 中列数、列宽与单元格引用同步', async () => {
    renderEditor();

    fireEvent.click(await screen.findByLabelText('单元格 A1'));
    fireEvent.click(screen.getByText('删除列').closest('button')!);
    fireEvent.click(screen.getByText('保存').closest('button')!);

    await waitFor(() => expect(documentsApi.save).toHaveBeenCalled());
    const call = vi.mocked(documentsApi.save).mock.calls.find(
      ([, payload]) => (payload.data.__layout as TableLayout | undefined)?.cols === 1,
    );
    expect(call).toBeTruthy();
    const [, payload] = call!;
    const layout = payload.data.__layout as TableLayout;
    expect(layout.cols).toBe(1);
    expect(layout.colWidths).toEqual([200]);
    const cells = payload.cells as Record<string, { value: string }>;
    expect(cells.A1.value).toBe('示例小区');
    expect(cells.A2.value).toBe('合格');
    expect(cells.B1).toBeUndefined();
  });
});
