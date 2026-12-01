import { describe, expect, it } from 'vitest';
import {
  STATUS_LABELS,
  categoryOptions,
  cellKey,
  columnLabel,
  coveredCells,
  findNode,
  flattenTree,
  formatBytes,
  formatDate,
  normalizeCell,
  parseCellKey,
  styleToCss,
  structureOptions,
  sumTreeCount,
} from '../src/utils/format';
import type { Category, StructureNode } from '../src/types/api';

describe('日期与文件大小格式化', () => {
  it('格式化合法日期与时间', () => {
    expect(formatDate('2026-03-09')).toBe('2026-03-09');
    expect(formatDate('2026-03-09T08:05:00', true)).toBe('2026-03-09 08:05');
  });

  it('空值与非法值保持可读', () => {
    expect(formatDate(undefined)).toBe('—');
    expect(formatDate('not-a-date')).toBe('not-a-date');
  });

  it('按量级格式化文件大小', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(2048)).toBe('2.0 KB');
    expect(formatBytes(5 * 1024 * 1024)).toBe('5.0 MB');
  });
});

describe('表格坐标换算', () => {
  it('生成 Excel 风格列名', () => {
    expect(columnLabel(0)).toBe('A');
    expect(columnLabel(25)).toBe('Z');
    expect(columnLabel(26)).toBe('AA');
    expect(columnLabel(51)).toBe('AZ');
    expect(columnLabel(52)).toBe('BA');
  });

  it('单元格 key 与坐标互转', () => {
    expect(cellKey(0, 0)).toBe('A1');
    expect(cellKey(9, 27)).toBe('AB10');
    expect(parseCellKey('AB10')).toEqual({ row: 9, col: 27 });
    expect(parseCellKey('a1')).toEqual({ row: 0, col: 0 });
    expect(parseCellKey('1A')).toBeNull();
  });
});

describe('单元格归一化与样式', () => {
  it('兼容字符串与对象两种存储形态', () => {
    expect(normalizeCell(undefined)).toEqual({ value: '', style: {} });
    expect(normalizeCell('合格')).toEqual({ value: '合格', style: {} });
    expect(normalizeCell({ value: 12 as unknown as string, style: { bold: true } })).toEqual({
      value: '12',
      style: { bold: true },
    });
  });

  it('把样式对象转换为 CSS', () => {
    expect(styleToCss({ bold: true, align: 'center', fontSize: 12, background: '#eee' })).toEqual({
      fontWeight: 700,
      fontStyle: undefined,
      textDecoration: undefined,
      textAlign: 'center',
      verticalAlign: undefined,
      fontSize: '12pt',
      color: undefined,
      backgroundColor: '#eee',
    });
    // 模板 JSON 使用 font_size 下划线命名，必须与前端 fontSize 等价渲染
    expect(styleToCss({ font_size: 14, align: 'right' })).toMatchObject({
      fontSize: '14pt',
      textAlign: 'right',
    });
  });
});

describe('树结构与合并单元格', () => {
  const tree = [
    {
      id: 'a',
      name: '分部A',
      document_count: 2,
      children: [{ id: 'a1', name: '分项A1', document_count: 3, children: [] }],
    },
    { id: 'b', name: '分部B', document_count: 1, children: [] },
  ];

  it('汇总树中的资料数量', () => {
    expect(sumTreeCount(tree)).toBe(6);
  });

  it('拍平、查找节点并生成级联选项', () => {
    expect(flattenTree(tree).map((n) => n.id)).toEqual(['a', 'a1', 'b']);
    expect(findNode(tree, 'a1')?.name).toBe('分项A1');
    expect(findNode(tree, 'missing')).toBeNull();
    expect(categoryOptions(tree as unknown as Category[])).toEqual([
      { value: 'a', label: '分部A' },
      { value: 'a1', label: '分部A / 分项A1' },
      { value: 'b', label: '分部B' },
    ]);
    expect(structureOptions(tree as unknown as StructureNode[])[1].label).toBe('分部A / 分项A1');
  });

  it('只把合并区域中被覆盖的单元格计入跳过集合', () => {
    const covered = coveredCells([{ r1: 0, c1: 0, r2: 1, c2: 1 }]);
    expect([...covered].sort()).toEqual(['0:1', '1:0', '1:1']);
    expect(covered.has('0:0')).toBe(false);
  });

  it('状态与角色标签全覆盖', () => {
    expect(STATUS_LABELS.completed).toBe('已完成');
    expect(STATUS_LABELS.archived).toBe('已归档');
  });
});
