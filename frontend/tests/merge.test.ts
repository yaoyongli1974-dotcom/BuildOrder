import { describe, expect, it } from 'vitest';
import { mergeSnapshots } from '../src/utils/merge';

const base = {
  data: { amount: 10, description: '原始', rows: [{ item: '钢筋', result: '合格' }] },
  cells: { A1: { value: '原始' } },
};

describe('保存冲突三方合并', () => {
  it('双方修改不同字段时自动合并且不覆盖任何一方', () => {
    const local = {
      data: { ...base.data, amount: 12 },
      cells: { ...base.cells },
    };
    const server = {
      data: { ...base.data, description: '他人修改' },
      cells: { ...base.cells },
    };
    const result = mergeSnapshots(base, local, server);
    expect(result.conflicts).toEqual([]);
    expect(result.merged.data.amount).toBe(12);
    expect(result.merged.data.description).toBe('他人修改');
    expect(result.merged.data.rows).toEqual(base.data.rows);
  });

  it('双方修改同一字段为不同值时标记冲突并保留服务端值', () => {
    const local = { data: { ...base.data, amount: 12 }, cells: { ...base.cells } };
    const server = { data: { ...base.data, amount: 15 }, cells: { ...base.cells } };
    const result = mergeSnapshots(base, local, server);
    expect(result.conflicts).toEqual(['amount']);
    expect(result.merged.data.amount).toBe(15);
  });

  it('双方修改同一字段为相同值时不算冲突', () => {
    const local = { data: { ...base.data, amount: 12 }, cells: { ...base.cells } };
    const server = { data: { ...base.data, amount: 12 }, cells: { ...base.cells } };
    expect(mergeSnapshots(base, local, server).conflicts).toEqual([]);
  });

  it('单元格冲突按 cells.KEY 报告，不静默覆盖本地', () => {
    const local = { data: { ...base.data }, cells: { ...base.cells, A1: { value: '本地' } } };
    const server = { data: { ...base.data }, cells: { ...base.cells, A1: { value: '服务器' } } };
    const result = mergeSnapshots(base, local, server);
    expect(result.conflicts).toEqual(['cells.A1']);
    expect(result.merged.cells.A1).toEqual({ value: '服务器' });
  });

  it('新增/删除字段在只有一方修改时保留该方结果', () => {
    const local = { data: { ...base.data, added: 'local' }, cells: { ...base.cells } };
    const server = { data: { ...base.data }, cells: { ...base.cells, B2: { value: 'server' } } };
    const result = mergeSnapshots(base, local, server);
    expect(result.conflicts).toEqual([]);
    expect(result.merged.data.added).toBe('local');
    expect(result.merged.cells.B2).toEqual({ value: 'server' });
  });
});
