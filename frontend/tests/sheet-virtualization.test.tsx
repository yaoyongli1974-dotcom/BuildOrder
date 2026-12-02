import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { SheetTable } from '../src/components/SheetTable';
import type { TableLayout } from '../src/types/api';

const bigLayout: TableLayout = {
  rows: 500,
  cols: 10,
  headerRows: 1,
  merges: [],
};

describe('大表格虚拟化', () => {
  it('只渲染可视窗口与预渲染行，保留固定表头', () => {
    const { container } = render(
      <SheetTable layout={bigLayout} cells={{ A1: { value: '表头', style: {} } }}
        viewportHeight={400} overscan={4} />,
    );
    const wrapper = container.querySelector('[data-virtualized="true"]') as HTMLElement;
    expect(wrapper).not.toBeNull();
    expect(wrapper.style.maxHeight).toBe('400px');
    const rendered = Number(wrapper.getAttribute('data-rendered-rows'));
    expect(rendered).toBeGreaterThan(1);
    expect(rendered).toBeLessThan(60);
    expect(container.querySelectorAll('tbody tr').length).toBeLessThan(60);
    expect(container.querySelectorAll('thead tr')).toHaveLength(1);
    expect(screen.getByText('表头')).toBeInTheDocument();
  });

  it('滚动后更新渲染窗口，且不丢失虚拟行定位', () => {
    const { container } = render(
      <SheetTable layout={bigLayout} cells={{}} viewportHeight={400} overscan={2} />,
    );
    const wrapper = container.querySelector('[data-virtualized="true"]') as HTMLElement;
    fireEvent.scroll(wrapper, { target: { scrollTop: 8000 } });
    const rows = Array.from(container.querySelectorAll('[data-cell]'))
      .map((node) => Number((node.getAttribute('data-cell') || 'A1').match(/\d+$/)?.[0] || 0));
    expect(rows.some((row) => row > 100)).toBe(true);
    expect(container.querySelector('[data-cell="A3"]')).toBeNull();
  });

  it('合并单元格锚点在窗口上方时扩展窗口，避免行跨丢失', () => {
    const layout: TableLayout = {
      rows: 300,
      cols: 4,
      headerRows: 1,
      merges: [{ r1: 1, c1: 0, r2: 40, c2: 0 }],
    };
    const { container } = render(
      <SheetTable layout={layout} cells={{ A2: { value: '跨行', style: {} } }}
        merges={layout.merges} viewportHeight={300} overscan={1} />,
    );
    const wrapper = container.querySelector('[data-virtualized="true"]') as HTMLElement;
    fireEvent.scroll(wrapper, { target: { scrollTop: 600 } });
    const anchor = container.querySelector('[data-cell="A2"]') as HTMLElement;
    expect(anchor).not.toBeNull();
    expect(anchor.getAttribute('rowspan')).toBe('40');
  });

  it('虚拟化下仍可编辑可视单元格并触发 onChange', () => {
    const onChange = vi.fn();
    render(
      <SheetTable layout={{ ...bigLayout, rows: 120 }} editable activeKey="A2"
        cells={{ A2: { value: '可见值', style: {} } }} onChange={onChange} />,
    );
    fireEvent.change(screen.getByDisplayValue('可见值'), { target: { value: '新值' } });
    expect(onChange).toHaveBeenCalledWith('A2', '新值');
  });
});

describe('区域复制粘贴', () => {
  it('粘贴 TSV 矩阵从活动单元格开始写入', () => {
    const onPasteRange = vi.fn();
    const { container } = render(
      <SheetTable layout={{ rows: 5, cols: 5, merges: [] }} cells={{}}
        editable activeKey="B2" onPasteRange={onPasteRange} />,
    );
    const table = container.querySelector('table') as HTMLTableElement;
    fireEvent.paste(table, {
      clipboardData: { getData: () => 'a\tb\nc\td' },
    });
    expect(onPasteRange).toHaveBeenCalledWith('B2', [['a', 'b'], ['c', 'd']]);
  });

  it('复制选中区域输出 TSV', () => {
    const setData = vi.fn();
    const onCopyRange = vi.fn(() => 'a\tb');
    const { container } = render(
      <SheetTable layout={{ rows: 5, cols: 5, merges: [] }} cells={{}}
        selectedKeys={new Set(['A1', 'B1'])} onCopyRange={onCopyRange} />,
    );
    const table = container.querySelector('table') as HTMLTableElement;
    fireEvent.copy(table, { clipboardData: { setData } });
    expect(onCopyRange).toHaveBeenCalled();
    expect(setData).toHaveBeenCalledWith('text/plain', 'a\tb');
  });

  it('单值粘贴保留浏览器默认输入行为', () => {
    const onPasteRange = vi.fn();
    const { container } = render(
      <SheetTable layout={{ rows: 5, cols: 5, merges: [] }} cells={{}}
        editable activeKey="A1" onPasteRange={onPasteRange} />,
    );
    const table = container.querySelector('table') as HTMLTableElement;
    fireEvent.paste(table, { clipboardData: { getData: () => 'single' } });
    expect(onPasteRange).not.toHaveBeenCalled();
  });
});
