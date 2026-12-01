import { describe, expect, it } from 'vitest';
import {
  DEFAULT_COL_WIDTH,
  DEFAULT_ROW_HEIGHT_MM,
  MAX_ROWS,
  deleteCol,
  deleteRow,
  insertCol,
  insertRow,
  mergeCells,
  moveCol,
  moveRow,
  normalizeLayout,
  resolveLayout,
  splitMerge,
  validateLayout,
} from '../src/utils/tableOps';
import type { CellValue, TableLayout } from '../src/types/api';

function makeLayout(overrides: Partial<TableLayout> = {}): TableLayout {
  return {
    rows: 3,
    cols: 3,
    headerRows: 1,
    rowHeights: [10, 20, 30],
    colWidths: [60, 80, 100],
    merges: [],
    styles: {
      A1: { bold: true },
      B2: { italic: true },
      C3: { underline: true },
    },
    cellTypes: {
      A2: { type: 'date' },
      B2: { type: 'number' },
      C3: { type: 'select', options: ['合格', '不合格'] },
    },
    ...overrides,
  };
}

function makeCells(): Record<string, CellValue> {
  return {
    A1: '左上',
    A2: '日期格',
    B2: { value: '数值格', style: { bold: true } },
    C3: '选择格',
  };
}

describe('resolveLayout 文档级覆盖', () => {
  it('叠加 __layout，缺省打印开关为 true、headerRows 为 0', () => {
    const layout = resolveLayout(
      { rows: 2, cols: 2, merges: [{ r1: 0, c1: 0, r2: 0, c2: 1 }] },
      {
        __layout: {
          rows: 4,
          cols: 5,
          merges: [{ r1: 1, c1: 1, r2: 2, c2: 2 }],
          cellTypes: { A1: { type: 'signature' } },
          footer: '编制单位：示例',
        },
      },
    );

    expect(layout.rows).toBe(4);
    expect(layout.cols).toBe(5);
    expect(layout.headerRows).toBe(0);
    expect(layout.repeatHeader).toBe(true);
    expect(layout.showPageNumbers).toBe(true);
    expect(layout.showTotalPages).toBe(true);
    expect(layout.merges).toEqual([{ r1: 1, c1: 1, r2: 2, c2: 2 }]);
    expect(layout.cellTypes?.A1).toEqual({ type: 'signature' });
    expect(layout.footer).toBe('编制单位：示例');
  });

  it('兼容旧 data.__merges，并与 __layout.merges 并集去重', () => {
    const layout = resolveLayout(
      { rows: 4, cols: 4, merges: [{ r1: 3, c1: 3, r2: 3, c2: 3 }] },
      {
        __layout: { merges: [{ r1: 0, c1: 0, r2: 0, c2: 1 }] },
        __merges: [
          { r1: 0, c1: 0, r2: 0, c2: 1 },
          { r1: 1, c1: 1, r2: 1, c2: 2 },
        ],
      },
    );

    expect(layout.merges).toEqual([
      { r1: 0, c1: 0, r2: 0, c2: 1 },
      { r1: 1, c1: 1, r2: 1, c2: 2 },
    ]);
  });

  it('__layout 未给 merges 时回落到模板 merges，并合并旧 __merges', () => {
    const layout = resolveLayout(
      { rows: 3, cols: 3, merges: [{ r1: 0, c1: 0, r2: 0, c2: 1 }] },
      { __layout: { rows: 3 }, __merges: [{ r1: 1, c1: 0, r2: 1, c2: 1 }] },
    );

    expect(layout.merges).toEqual([
      { r1: 0, c1: 0, r2: 0, c2: 1 },
      { r1: 1, c1: 0, r2: 1, c2: 1 },
    ]);
  });

  it('叠加模板样式与单元格类型，文档级覆盖优先', () => {
    const layout = resolveLayout(
      {
        rows: 2,
        cols: 2,
        merges: [],
        styles: { A1: { bold: true } },
        cellTypes: { A1: { type: 'text' } },
      },
      {
        __layout: {
          styles: { B1: { italic: true } },
          cellTypes: { A1: { type: 'date' } },
        },
      },
    );

    expect(layout.styles).toEqual({ A1: { bold: true }, B1: { italic: true } });
    expect(layout.cellTypes?.A1).toEqual({ type: 'date' });
  });

  it('丢弃越界合并引用，保证渲染安全', () => {
    const layout = resolveLayout(
      { rows: 2, cols: 2, merges: [] },
      { __merges: [{ r1: 1, c1: 1, r2: 5, c2: 5 }, { r1: 0, c1: 0, r2: 0, c2: 1 }] },
    );

    expect(layout.merges).toEqual([{ r1: 0, c1: 0, r2: 0, c2: 1 }]);
  });
});

describe('行列插入', () => {
  it('insertRow 同步行数、行高、单元格、样式、类型与合并区域', () => {
    const { layout, cells } = insertRow(
      makeLayout({ merges: [{ r1: 1, c1: 0, r2: 2, c2: 0 }] }),
      makeCells(),
      1,
    );

    expect(layout.rows).toBe(4);
    expect(layout.rowHeights).toEqual([10, DEFAULT_ROW_HEIGHT_MM, 20, 30]);
    expect(layout.merges).toEqual([{ r1: 2, c1: 0, r2: 3, c2: 0 }]);
    expect(cells.A1).toBe('左上');
    expect(cells.A2).toBeUndefined();
    expect(cells.A3).toBe('日期格');
    expect(cells.B3).toEqual({ value: '数值格', style: { bold: true } });
    expect(cells.C4).toBe('选择格');
    expect(layout.styles).toEqual({ A1: { bold: true }, B3: { italic: true }, C4: { underline: true } });
    expect(layout.cellTypes).toEqual({
      A3: { type: 'date' },
      B3: { type: 'number' },
      C4: { type: 'select', options: ['合格', '不合格'] },
    });
  });

  it('insertCol 同步列数、列宽及所有横向引用', () => {
    const { layout, cells } = insertCol(makeLayout(), makeCells(), 1);

    expect(layout.cols).toBe(4);
    expect(layout.colWidths).toEqual([60, DEFAULT_COL_WIDTH, 80, 100]);
    expect(cells.A1).toBe('左上');
    expect(cells.B2).toBeUndefined();
    expect(cells.C2).toEqual({ value: '数值格', style: { bold: true } });
    expect(cells.D3).toBe('选择格');
    expect(layout.styles).toEqual({ A1: { bold: true }, C2: { italic: true }, D3: { underline: true } });
    expect(layout.cellTypes?.C2).toEqual({ type: 'number' });
  });
});

describe('行列删除', () => {
  it('deleteRow 删除行并清理越界单元格、样式、类型与合并区域', () => {
    const { layout, cells } = deleteRow(
      makeLayout({ merges: [{ r1: 1, c1: 0, r2: 2, c2: 0 }] }),
      makeCells(),
      1,
    );

    expect(layout.rows).toBe(2);
    expect(layout.rowHeights).toEqual([10, 30]);
    // 两行高的合并删掉顶行后收缩为单格，已无意义，需清理
    expect(layout.merges).toEqual([]);
    expect(cells.A1).toBe('左上');
    expect(cells.A2).toBeUndefined();
    expect(cells.B2).toBeUndefined();
    expect(cells.C3).toBeUndefined();
    expect(cells.C2).toBe('选择格');
    expect(layout.styles).toEqual({ A1: { bold: true }, C2: { underline: true } });
    expect(layout.cellTypes).toEqual({
      C2: { type: 'select', options: ['合格', '不合格'] },
    });
  });

  it('deleteCol 删除列并重映射合并区域', () => {
    const { layout, cells } = deleteCol(
      makeLayout({ merges: [{ r1: 0, c1: 1, r2: 1, c2: 2 }] }),
      makeCells(),
      1,
    );

    expect(layout.cols).toBe(2);
    expect(layout.colWidths).toEqual([60, 100]);
    expect(layout.merges).toEqual([{ r1: 0, c1: 1, r2: 1, c2: 1 }]);
    expect(cells.A1).toBe('左上');
    expect(cells.A2).toBe('日期格');
    expect(cells.B2).toBeUndefined();
    expect(cells.C3).toBeUndefined();
    expect(cells.B3).toBe('选择格');
    expect(layout.styles).toEqual({ A1: { bold: true }, B3: { underline: true } });
    expect(layout.cellTypes).toEqual({
      A2: { type: 'date' },
      B3: { type: 'select', options: ['合格', '不合格'] },
    });
  });

  it('删除最后一行/列时保留 1 行/列并清空对应内容', () => {
    const rowResult = deleteRow({ rows: 1, cols: 1, merges: [], rowHeights: [10] }, { A1: 'x' }, 0);
    expect(rowResult.layout.rows).toBe(1);
    expect(rowResult.cells).toEqual({});

    const colResult = deleteCol({ rows: 1, cols: 1, merges: [], colWidths: [60] }, { A1: 'x' }, 0);
    expect(colResult.layout.cols).toBe(1);
    expect(colResult.cells).toEqual({});
  });

  it('越界删除抛出中文错误', () => {
    expect(() => deleteRow(makeLayout(), makeCells(), 9)).toThrow('删除行位置超出范围');
    expect(() => deleteCol(makeLayout(), makeCells(), -1)).toThrow('删除列位置超出范围');
  });
});

describe('行列移动', () => {
  it('moveRow 按目标下标重排单元格、行高、样式与合并', () => {
    const { layout, cells } = moveRow(
      makeLayout({ merges: [{ r1: 1, c1: 0, r2: 2, c2: 0 }] }),
      makeCells(),
      0,
      2,
    );

    expect(layout.rowHeights).toEqual([20, 30, 10]);
    expect(cells.A1).toBe('日期格');
    expect(cells.B1).toEqual({ value: '数值格', style: { bold: true } });
    expect(cells.C2).toBe('选择格');
    expect(cells.A3).toBe('左上');
    expect(layout.merges).toEqual([{ r1: 0, c1: 0, r2: 1, c2: 0 }]);
    expect(layout.styles).toEqual({ A3: { bold: true }, B1: { italic: true }, C2: { underline: true } });
    expect(layout.cellTypes?.C2).toEqual({ type: 'select', options: ['合格', '不合格'] });
  });

  it('moveCol 按目标下标重排列宽与所有横向引用', () => {
    const { layout, cells } = moveCol(makeLayout(), makeCells(), 0, 2);

    expect(layout.colWidths).toEqual([80, 100, 60]);
    expect(cells.C1).toBe('左上');
    expect(cells.C2).toBe('日期格');
    expect(cells.A2).toEqual({ value: '数值格', style: { bold: true } });
    expect(cells.B3).toBe('选择格');
    expect(layout.styles).toEqual({ A2: { italic: true }, B3: { underline: true }, C1: { bold: true } });
    expect(layout.cellTypes).toEqual({
      A2: { type: 'number' },
      B3: { type: 'select', options: ['合格', '不合格'] },
      C2: { type: 'date' },
    });
  });

  it('移动位置越界时拒绝', () => {
    expect(() => moveRow(makeLayout(), makeCells(), 0, 3)).toThrow('移动行位置超出范围');
    expect(() => moveCol(makeLayout(), makeCells(), -1, 0)).toThrow('移动列位置超出范围');
  });
});

describe('合并与拆分', () => {
  it('合法合并返回稳定排序的新 merges', () => {
    const layout = makeLayout({ merges: [{ r1: 2, c1: 0, r2: 2, c2: 1 }] });
    const result = mergeCells(layout, { r1: 0, c1: 0, r2: 0, c2: 1 });

    expect(result.merges).toEqual([
      { r1: 0, c1: 0, r2: 0, c2: 1 },
      { r1: 2, c1: 0, r2: 2, c2: 1 },
    ]);
    expect(layout.merges).toEqual([{ r1: 2, c1: 0, r2: 2, c2: 1 }]);
  });

  it('拒绝单格、越界、重叠、跨表头与超限合并', () => {
    const layout = makeLayout({ merges: [{ r1: 1, c1: 1, r2: 1, c2: 2 }] });
    expect(() => mergeCells(layout, { r1: 1, c1: 1, r2: 1, c2: 1 })).toThrow('至少包含两个单元格');
    expect(() => mergeCells(layout, { r1: 0, c1: 0, r2: 3, c2: 1 })).toThrow('超出表格范围');
    expect(() => mergeCells(layout, { r1: 1, c1: 2, r2: 2, c2: 2 })).toThrow('与已有合并单元格重叠');
    expect(() => mergeCells(layout, { r1: 0, c1: 0, r2: 1, c2: 0 })).toThrow('不能跨越表头行边界');
    expect(() =>
      mergeCells({ rows: 100, cols: 100, merges: [] }, { r1: 0, c1: 0, r2: 49, c2: 49 }),
    ).toThrow('不能超过 2000 个单元格');
  });

  it('允许刚好 2000 个单元格的合并', () => {
    const result = mergeCells({ rows: 100, cols: 100, merges: [] }, { r1: 0, c1: 0, r2: 39, c2: 49 });
    expect(result.merges).toHaveLength(1);
  });

  it('splitMerge 只移除锚点所在合并区域', () => {
    const layout = makeLayout({
      rows: 4,
      merges: [
        { r1: 0, c1: 0, r2: 1, c2: 1 },
        { r1: 2, c1: 0, r2: 2, c2: 1 },
      ],
    });

    expect(splitMerge(layout, 'B2').merges).toEqual([{ r1: 2, c1: 0, r2: 2, c2: 1 }]);
    expect(splitMerge(layout, 'C4').merges).toHaveLength(2);
  });
});

describe('validateLayout', () => {
  it('合法布局返回空数组', () => {
    expect(validateLayout(makeLayout())).toEqual([]);
  });

  it('报告行数、列数、表头、行高与单元格类型问题', () => {
    const errors = validateLayout({
      rows: 2,
      cols: 500,
      headerRows: 3,
      rowHeights: [10],
      merges: [],
      styles: { Z99: { bold: true } },
      cellTypes: {
        A1: { type: 'date' },
        B1: { type: 'select', options: [] },
        C1: { type: 'unknown' as never },
      },
    });

    expect(errors.some((item) => item.includes('表格列数'))).toBe(true);
    expect(errors.some((item) => item.includes('表头行数'))).toBe(true);
    expect(errors.some((item) => item.includes('行高数组长度'))).toBe(true);
    expect(errors.some((item) => item.includes('单元格样式引用越界'))).toBe(true);
    expect(errors.some((item) => item.includes('缺少可选项'))).toBe(true);
    expect(errors.some((item) => item.includes('类型无效'))).toBe(true);

    expect(
      validateLayout({ rows: 0, cols: 2, headerRows: 0, merges: [] })
        .some((item) => item.includes('表格行数')),
    ).toBe(true);
  });

  it('报告越界、重叠与跨表头合并', () => {
    const errors = validateLayout({
      rows: 3,
      cols: 3,
      headerRows: 1,
      merges: [
        { r1: 0, c1: 0, r2: 2, c2: 1 },
        { r1: 1, c1: 1, r2: 1, c2: 2 },
        { r1: 1, c1: 2, r2: 1, c2: 3 },
      ],
    });

    expect(errors.some((item) => item.includes('跨越表头行边界'))).toBe(true);
    expect(errors.some((item) => item.includes('重叠'))).toBe(true);
    expect(errors.some((item) => item.includes('超出表格范围'))).toBe(true);
  });
});

describe('序列化稳定性', () => {
  it('结构操作返回固定键顺序且 JSON 往返一致', () => {
    const { layout } = insertRow(makeLayout(), makeCells(), 1);
    const text = JSON.stringify(layout);

    expect(Object.keys(layout)).toEqual([
      'rows',
      'cols',
      'headerRows',
      'repeatHeader',
      'showPageNumbers',
      'showTotalPages',
      'merges',
      'rowHeights',
      'colWidths',
      'styles',
      'cellTypes',
    ]);
    expect(JSON.stringify(JSON.parse(text))).toBe(text);
    expect(JSON.stringify(layout)).toBe(text);
  });

  it('normalizeLayout 对同样输入输出完全一致', () => {
    const layout = makeLayout({
      merges: [
        { r1: 1, c1: 1, r2: 1, c2: 2 },
        { r1: 0, c1: 0, r2: 0, c2: 1 },
      ],
    });
    const first = JSON.stringify(normalizeLayout(layout));
    const second = JSON.stringify(normalizeLayout(JSON.parse(first) as TableLayout));
    expect(second).toBe(first);
  });

  it('结构操作不修改传入布局', () => {
    const original = makeLayout({ merges: [{ r1: 1, c1: 0, r2: 2, c2: 0 }] });
    const snapshot = JSON.stringify(original);
    insertRow(original, makeCells(), 0);
    deleteCol(original, makeCells(), 1);
    moveRow(original, makeCells(), 0, 2);
    expect(JSON.stringify(original)).toBe(snapshot);
  });
});

describe('结构上限', () => {
  it('达到最大行列数后拒绝继续插入而不是静默截断', () => {
    expect(() => insertRow(makeLayout({ rows: MAX_ROWS, rowHeights: undefined }), {}, 0))
      .toThrow(`表格最多 ${MAX_ROWS} 行`);
    expect(() => insertCol(makeLayout({ cols: 100, colWidths: undefined }), {}, 0))
      .toThrow('表格最多 100 列');
  });
});
