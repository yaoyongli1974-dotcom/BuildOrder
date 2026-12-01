import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { SheetTable, applyPrintConfig } from '../src/components/SheetTable';
import type { NormalizedCell } from '../src/components/SheetTable';
import type { TableLayout } from '../src/types/api';

const layout: TableLayout = {
  rows: 2,
  cols: 2,
  headerRows: 1,
  merges: [{ r1: 0, c1: 0, r2: 0, c2: 1 }],
  colWidths: [120, 160],
  rowHeights: [36, 44],
};

const cells: Record<string, NormalizedCell> = {
  A1: { value: '工程名称', style: { bold: true, align: 'center' } },
  A2: { value: '示例住宅小区', style: {} },
  B2: { value: '2026-03-01', style: {} },
};

describe('表格渲染', () => {
  it('渲染合并表头、行列尺寸与单元格内容', () => {
    render(<SheetTable layout={layout} cells={cells} merges={layout.merges} />);

    const table = screen.getByRole('table');
    expect(table).toHaveClass('editor-sheet');
    const header = screen.getByText('工程名称').closest('td');
    expect(header).toHaveAttribute('colspan', '2');
    expect(screen.getByText('示例住宅小区')).toBeInTheDocument();
    expect(screen.getByText('2026-03-01')).toBeInTheDocument();
  });

  it('可编辑模式把输入写回单元格', () => {
    const onChange = vi.fn();
    render(
      <SheetTable
        layout={layout}
        cells={cells}
        merges={layout.merges}
        editable
        onChange={onChange}
      />,
    );

    const input = screen.getByDisplayValue('示例住宅小区');
    fireEvent.change(input, { target: { value: '示例住宅小区2号楼' } });
    expect(onChange).toHaveBeenCalledWith('A2', '示例住宅小区2号楼');
  });

  it('打印配置注入 @page 规则并在清理时移除', () => {
    const cleanup = applyPrintConfig({
      page_size: 'A3',
      orientation: 'landscape',
      margins: { top: 10, bottom: 12, left: 8, right: 9 },
      font_size: 10,
    });

    const style = document.getElementById('zhuxu-print-config');
    expect(style).not.toBeNull();
    expect(style?.textContent).toContain('size: A3 landscape');
    expect(style?.textContent).toContain('margin: 10mm 9mm 12mm 8mm');

    cleanup();
    expect(document.getElementById('zhuxu-print-config')).toBeNull();
  });
});
