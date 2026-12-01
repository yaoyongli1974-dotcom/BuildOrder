import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { PrintSheet, SheetTable, applyPrintConfig } from '../src/components/SheetTable';
import type { NormalizedCell } from '../src/components/SheetTable';
import type { FieldDef } from '../src/types/api';
import type { TableLayout } from '../src/types/api';

const layout: TableLayout = {
  rows: 2,
  cols: 2,
  headerRows: 1,
  merges: [{ r1: 0, c1: 0, r2: 0, c2: 1 }],
  colWidths: [120, 160],
  rowHeights: [10, 12],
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

  it('公式结果显示在只读公式单元格，错误显示错误码', () => {
    const { rerender } = render(
      <SheetTable layout={layout} cells={cells} merges={layout.merges}
        formulaValues={{ B2: '2.17' }} />,
    );
    expect(screen.getByText('2.17')).toBeInTheDocument();
    expect(screen.getByText('2.17').closest('td')).toHaveClass('formula-cell');

    rerender(
      <SheetTable layout={layout} cells={cells} merges={layout.merges}
        formulaValues={{}} formulaErrors={{ B2: { code: 'FORMULA_DIV_ZERO', message: '除数为 0' } }} />,
    );
    expect(screen.getByText('#FORMULA_DIV_ZERO')).toBeInTheDocument();
    expect(screen.getByText('#FORMULA_DIV_ZERO').closest('td')).toHaveClass('formula-error');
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

  it('行高按毫米换算为 px，列宽按相对权重分配百分比', () => {
    const { container } = render(<SheetTable layout={layout} cells={cells} merges={layout.merges} />);

    const firstCell = container.querySelector('td[data-cell="A1"]') as HTMLElement;
    expect(firstCell.style.height).toBe('37.795px');
    const cols = container.querySelectorAll('col');
    expect(cols[0].getAttribute('style')).toContain('42.857');
    expect(cols[1].getAttribute('style')).toContain('57.142');
    expect((container.querySelector('table') as HTMLElement).style.width).toBe('100%');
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
    expect(style?.textContent).toContain('counter(page)');

    cleanup();
    expect(document.getElementById('zhuxu-print-config')).toBeNull();
  });
});


describe('打印视图字段一致性', () => {
  it('输出全部非空标量字段、自动填充值与动态表，不只截取前 12 个', () => {
    const fields = Array.from({ length: 15 }, (_, i) => ({
      name: `f${i + 1}`,
      label: `字段${i + 1}`,
      type: i === 14 ? 'dynamic_table' : i === 0 ? 'autofill' : 'text',
      ...(i === 14 ? { columns: [{ name: 'item', label: '检查项' }] } : {}),
    })) as FieldDef[];
    const data: Record<string, unknown> = {};
    fields.slice(1, 14).forEach((field, i) => { data[field.name] = `值${i + 2}`; });
    data.f15 = [{ item: '示例检查行' }];

    render(
      <PrintSheet
        title="打印一致性"
        projectInfo={{ name: '示例工程' }}
        fields={fields}
        data={data}
        computed={{ f1: '服务端工程名称' }}
        layout={{ rows: 1, cols: 1, merges: [] }}
        cells={{ A1: { value: '表格内容', style: {} } }}
        merges={[]}
      />,
    );

    expect(screen.getByText(/服务端工程名称/)).toBeInTheDocument();
    fields.slice(1, 14).forEach((field, i) => {
      expect(screen.getByText(new RegExp(`字段${i + 2}：值${i + 2}`))).toBeInTheDocument();
    });
    expect(screen.getByText('示例检查行')).toBeInTheDocument();
    expect(screen.getByText('检查项')).toBeInTheDocument();
  });
});

describe('表格键盘导航', () => {
  const navLayout: TableLayout = { rows: 2, cols: 2, merges: [] };
  const navCells: Record<string, NormalizedCell> = {
    A1: { value: 'A1值', style: {} },
    A2: { value: 'A2值', style: {} },
    B1: { value: 'B1值', style: {} },
    B2: { value: 'B2值', style: {} },
  };

  it('Enter 下移、Shift+Enter 上移、Tab 右移、Shift+Tab 左移', () => {
    const onNavigate = vi.fn();
    render(
      <SheetTable
        layout={navLayout}
        cells={navCells}
        editable
        onNavigate={onNavigate}
      />,
    );

    fireEvent.keyDown(screen.getByDisplayValue('A1值'), { key: 'Enter' });
    expect(onNavigate).toHaveBeenLastCalledWith('A2');

    fireEvent.keyDown(screen.getByDisplayValue('A2值'), { key: 'Enter', shiftKey: true });
    expect(onNavigate).toHaveBeenLastCalledWith('A1');

    fireEvent.keyDown(screen.getByDisplayValue('A1值'), { key: 'Tab' });
    expect(onNavigate).toHaveBeenLastCalledWith('B1');

    fireEvent.keyDown(screen.getByDisplayValue('B1值'), { key: 'Tab', shiftKey: true });
    expect(onNavigate).toHaveBeenLastCalledWith('A1');
  });

  it('不拦截 Ctrl 组合键，输入框仍可编辑', () => {
    const onNavigate = vi.fn();
    const onChange = vi.fn();
    render(
      <SheetTable
        layout={navLayout}
        cells={navCells}
        editable
        onChange={onChange}
        onNavigate={onNavigate}
      />,
    );

    const input = screen.getByDisplayValue('A1值');
    fireEvent.keyDown(input, { key: 'Enter', ctrlKey: true });
    fireEvent.keyDown(input, { key: 'Tab', metaKey: true });
    expect(onNavigate).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: '新值' } });
    expect(onChange).toHaveBeenCalledWith('A1', '新值');
  });
});

describe('单元格类型渲染', () => {
  const typedLayout: TableLayout = {
    rows: 2,
    cols: 3,
    merges: [],
    cellTypes: {
      A1: { type: 'date' },
      B1: { type: 'number' },
      C1: { type: 'signature' },
      A2: { type: 'select', options: ['合格', '不合格'] },
    },
  };
  const typedCells: Record<string, NormalizedCell> = {
    A1: { value: '2026-03-01', style: {} },
    B1: { value: '12.5', style: {} },
    C1: { value: '张三', style: {} },
    A2: { value: '合格', style: {} },
  };

  it('date/number/signature 使用对应输入类型', () => {
    render(<SheetTable layout={typedLayout} cells={typedCells} editable />);

    const dateInput = screen.getByDisplayValue('2026-03-01');
    expect(dateInput).toHaveAttribute('type', 'date');

    const numberInput = screen.getByDisplayValue('12.5');
    expect(numberInput).toHaveAttribute('type', 'number');
    expect(numberInput).toHaveAttribute('step', 'any');

    const signatureInput = screen.getByDisplayValue('张三');
    expect(signatureInput).toHaveClass('signature-cell');
    expect(signatureInput).toHaveAttribute('type', 'text');
  });

  it('select 渲染下拉选项并可写回', () => {
    const onChange = vi.fn();
    render(<SheetTable layout={typedLayout} cells={typedCells} editable onChange={onChange} />);

    const select = screen.getByDisplayValue('合格') as HTMLSelectElement;
    expect(select.tagName).toBe('SELECT');
    expect(Array.from(select.options).map((option) => option.value)).toEqual([
      '',
      '合格',
      '不合格',
    ]);

    fireEvent.change(select, { target: { value: '不合格' } });
    expect(onChange).toHaveBeenCalledWith('A2', '不合格');
  });
});

describe('打印表头与页脚', () => {
  it('headerRows 行放入 thead，其余放入 tbody', () => {
    const repeatLayout: TableLayout = {
      rows: 3,
      cols: 2,
      headerRows: 2,
      repeatHeader: true,
      merges: [],
    };
    render(<SheetTable layout={repeatLayout} cells={{}} />);

    const table = screen.getByRole('table');
    expect(table.querySelectorAll('thead')).toHaveLength(1);
    expect(table.querySelectorAll('thead tr')).toHaveLength(2);
    expect(table.querySelectorAll('tbody tr')).toHaveLength(1);
  });

  it('repeatHeader 为 false 时不生成 thead', () => {
    const layout: TableLayout = {
      rows: 2,
      cols: 2,
      headerRows: 1,
      repeatHeader: false,
      merges: [],
    };
    render(<SheetTable layout={layout} cells={{}} />);

    const table = screen.getByRole('table');
    expect(table.querySelector('thead')).toBeNull();
    expect(table.querySelectorAll('tbody tr')).toHaveLength(2);
  });

  it('PrintSheet 输出 layout.footer 文案', () => {
    render(
      <PrintSheet
        title="测试资料"
        projectInfo={{}}
        fields={[]}
        data={{}}
        layout={{ rows: 1, cols: 1, merges: [], footer: '第 X 页 · 编制单位' }}
        cells={{}}
        merges={[]}
      />,
    );

    expect(screen.getByText('第 X 页 · 编制单位')).toHaveClass('print-footer');
  });

  it('showPageNumbers=false 时不注入页码规则', () => {
    const cleanup = applyPrintConfig(undefined, {
      showPageNumbers: false,
      showTotalPages: true,
    });
    const style = document.getElementById('zhuxu-print-config');
    expect(style?.textContent).not.toContain('counter(page)');
    cleanup();
  });
});
