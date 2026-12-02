/**
 * 专业表格结构操作（纯函数，无 React 依赖）。
 *
 * 数据约定：
 * - 单元格坐标统一使用 A1 记法（如 A1、C12）。
 * - rowHeights 单位为毫米（mm），与后端 PDF 输出保持一致。
 * - colWidths 为相对宽度权重，后端导出时按总宽归一化。
 * - 所有返回值中的对象键顺序固定，便于 JSON.stringify 比较与撤销/保存。
 */
import type { CellType, MergeRange, TableLayout } from '../types/api';
import { cellKey, parseCellKey } from './format';

export const MAX_ROWS = 5000;
export const MAX_COLS = 100;
export const MAX_MERGE_CELLS = 2000;
export const DEFAULT_ROW_HEIGHT_MM = 10;
export const DEFAULT_COL_WIDTH = 90;

const CELL_TYPES: CellType['type'][] = ['text', 'date', 'number', 'signature', 'select'];

type LayoutOverlay = Partial<TableLayout> & Record<string, unknown>;

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function asOverlay(value: unknown): LayoutOverlay {
  return isPlainObject(value) ? (value as LayoutOverlay) : {};
}

function toInt(value: unknown, fallback: number): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) return fallback;
  return Math.trunc(value);
}

function clampInt(value: unknown, min: number, max: number, fallback: number): number {
  const n = toInt(value, fallback);
  return Math.min(max, Math.max(min, n));
}

function pickBool(overlay: unknown, base: unknown, fallback: boolean): boolean {
  if (typeof overlay === 'boolean') return overlay;
  if (typeof base === 'boolean') return base;
  return fallback;
}

function fitNumbers(values: unknown, length: number, fill: number): number[] {
  const source = Array.isArray(values) ? values : [];
  return Array.from({ length }, (_, index) => {
    const value = source[index];
    return typeof value === 'number' && Number.isFinite(value) ? value : fill;
  });
}

/** 稳定排序：先按行、再按列；非 A1 键排在后面并按字典序。 */
export function compareCellKeys(a: string, b: string): number {
  const pa = parseCellKey(a);
  const pb = parseCellKey(b);
  if (pa && pb) return pa.row - pb.row || pa.col - pb.col;
  if (pa) return -1;
  if (pb) return 1;
  return a.localeCompare(b);
}

function sortCellRecord<T>(record: Record<string, T> | undefined): Record<string, T> {
  const result: Record<string, T> = {};
  if (!record) return result;
  Object.keys(record)
    .sort(compareCellKeys)
    .forEach((key) => {
      result[key] = record[key];
    });
  return result;
}

function isMergeShape(value: unknown): value is MergeRange {
  if (!isPlainObject(value)) return false;
  return [value.r1, value.c1, value.r2, value.c2].every(
    (n) => typeof n === 'number' && Number.isFinite(n) && Number.isInteger(n),
  );
}

function cloneMerge(merge: MergeRange): MergeRange {
  return { r1: merge.r1, c1: merge.c1, r2: merge.r2, c2: merge.c2 };
}

function compareMerges(a: MergeRange, b: MergeRange): number {
  return a.r1 - b.r1 || a.c1 - b.c1 || a.r2 - b.r2 || a.c2 - b.c2;
}

function isWithin(merge: MergeRange, rows: number, cols: number): boolean {
  return (
    merge.r1 >= 0 &&
    merge.c1 >= 0 &&
    merge.r2 >= merge.r1 &&
    merge.c2 >= merge.c1 &&
    merge.r2 < rows &&
    merge.c2 < cols
  );
}

function rangesOverlap(a: MergeRange, b: MergeRange): boolean {
  return !(a.r2 < b.r1 || a.r1 > b.r2 || a.c2 < b.c1 || a.c1 > b.c2);
}

function mergeArea(merge: MergeRange): number {
  return (merge.r2 - merge.r1 + 1) * (merge.c2 - merge.c1 + 1);
}

/** 去重并按固定顺序排序。 */
export function sortMerges(merges: MergeRange[]): MergeRange[] {
  const seen = new Set<string>();
  const result: MergeRange[] = [];
  [...merges]
    .filter(isMergeShape)
    .map(cloneMerge)
    .sort(compareMerges)
    .forEach((merge) => {
      const key = `${merge.r1}:${merge.c1}:${merge.r2}:${merge.c2}`;
      if (seen.has(key)) return;
      seen.add(key);
      result.push(merge);
    });
  return result;
}

/**
 * 清理合并区域：越界、倒置、重叠的引用会被移除。
 * 用于结构变更后保证布局仍可渲染。
 */
export function sanitizeMerges(
  merges: MergeRange[],
  rows: number,
  cols: number,
): MergeRange[] {
  const kept: MergeRange[] = [];
  sortMerges(merges).forEach((merge) => {
    if (!isWithin(merge, rows, cols)) return;
    // 收缩到只剩一个单元格的合并区域没有意义，直接移除。
    if (mergeArea(merge) <= 1) return;
    if (kept.some((item) => rangesOverlap(item, merge))) return;
    kept.push(merge);
  });
  return kept;
}

/** 统一布局对象结构，保证键顺序稳定。 */
export function normalizeLayout(layout: TableLayout): TableLayout {
  const rows = clampInt(layout.rows, 1, MAX_ROWS, 10);
  const cols = clampInt(layout.cols, 1, MAX_COLS, 6);
  const headerRows = clampInt(layout.headerRows ?? 0, 0, rows, 0);
  const result: TableLayout = {
    rows,
    cols,
    headerRows,
    repeatHeader: layout.repeatHeader ?? true,
    showPageNumbers: layout.showPageNumbers ?? true,
    showTotalPages: layout.showTotalPages ?? true,
    merges: sortMerges(layout.merges ?? []),
  };
  if (layout.rowHeights) {
    result.rowHeights = fitNumbers(layout.rowHeights, rows, DEFAULT_ROW_HEIGHT_MM);
  }
  if (layout.colWidths) {
    result.colWidths = fitNumbers(layout.colWidths, cols, DEFAULT_COL_WIDTH);
  }
  if (layout.styles) result.styles = sortCellRecord(layout.styles);
  if (layout.cellTypes) result.cellTypes = sortCellRecord(layout.cellTypes);
  if (typeof layout.footer === 'string') result.footer = layout.footer;
  return result;
}

/**
 * 计算资料当前的有效布局：模板 table_layout 叠加 data.__layout，
 * 并把旧数据 data.__merges 并入合并区域（并集去重）。
 */
export function resolveLayout(base: TableLayout, data: Record<string, unknown>): TableLayout {
  const overlay = asOverlay(data.__layout);
  const rows = clampInt(overlay.rows ?? base.rows, 1, MAX_ROWS, 10);
  const cols = clampInt(overlay.cols ?? base.cols, 1, MAX_COLS, 6);
  const headerRows = clampInt(
    overlay.headerRows ?? base.headerRows ?? 0,
    0,
    rows,
    0,
  );

  const overlayMerges = Array.isArray(overlay.merges) ? (overlay.merges as MergeRange[]) : null;
  const baseMerges = overlayMerges ?? (Array.isArray(base.merges) ? base.merges : []);
  const legacyMerges = Array.isArray(data.__merges) ? (data.__merges as MergeRange[]) : [];
  const merges = sortMerges([...baseMerges, ...legacyMerges]).filter((m) => isWithin(m, rows, cols));

  const overlayStyles = isPlainObject(overlay.styles)
    ? (overlay.styles as Record<string, NonNullable<TableLayout['styles']>[string]>)
    : {};
  const overlayCellTypes = isPlainObject(overlay.cellTypes)
    ? (overlay.cellTypes as Record<string, CellType>)
    : {};

  const rowHeightsSource = overlay.rowHeights ?? base.rowHeights;
  const colWidthsSource = overlay.colWidths ?? base.colWidths;

  const result: TableLayout = {
    rows,
    cols,
    headerRows,
    repeatHeader: pickBool(overlay.repeatHeader, base.repeatHeader, true),
    showPageNumbers: pickBool(overlay.showPageNumbers, base.showPageNumbers, true),
    showTotalPages: pickBool(overlay.showTotalPages, base.showTotalPages, true),
    merges,
  };
  if (rowHeightsSource) {
    result.rowHeights = fitNumbers(rowHeightsSource, rows, DEFAULT_ROW_HEIGHT_MM);
  }
  if (colWidthsSource) {
    result.colWidths = fitNumbers(colWidthsSource, cols, DEFAULT_COL_WIDTH);
  }
  const styles = { ...(base.styles || {}), ...overlayStyles };
  if (Object.keys(styles).length) result.styles = sortCellRecord(styles);
  const cellTypes = { ...(base.cellTypes || {}), ...overlayCellTypes };
  if (Object.keys(cellTypes).length) result.cellTypes = sortCellRecord(cellTypes);
  const footer = typeof overlay.footer === 'string' ? overlay.footer : base.footer;
  if (typeof footer === 'string') result.footer = footer;
  return normalizeLayout(result);
}

type CellMap<T> = Record<string, T>;

function remapCells<T>(
  cells: CellMap<T>,
  rows: number,
  cols: number,
  map: (row: number, col: number) => [number, number] | null,
): CellMap<T> {
  const result: CellMap<T> = {};
  Object.keys(cells).forEach((key) => {
    const pos = parseCellKey(key);
    if (!pos) return;
    const mapped = map(pos.row, pos.col);
    if (!mapped) return;
    const [row, col] = mapped;
    if (row < 0 || row >= rows || col < 0 || col >= cols) return;
    result[cellKey(row, col)] = cells[key];
  });
  return sortCellRecord(result);
}

function pickArr(source: number[] | undefined, index: number, fallback: number): number {
  if (!source) return fallback;
  const value = source[index];
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function insertIntoArray(
  source: number[] | undefined,
  at: number,
  value: number,
  rows: number,
  fallback: number,
): number[] | undefined {
  if (!source) return undefined;
  const next = source.slice(0, Math.max(0, at));
  next.push(value);
  next.push(...source.slice(at));
  return fitNumbers(next, rows, fallback);
}

function removeFromArray(
  source: number[] | undefined,
  at: number,
  rows: number,
  fallback: number,
): number[] | undefined {
  if (!source) return undefined;
  const next = source.filter((_, index) => index !== at);
  return fitNumbers(next, rows, fallback);
}

function reorderRowValues(values: number[] | undefined, order: number[], fill: number): number[] | undefined {
  if (!values) return undefined;
  return fitNumbers(order.map((index) => pickArr(values, index, fill)), order.length, fill);
}

function moveOrder(length: number, from: number, to: number): number[] {
  const order = Array.from({ length }, (_, index) => index);
  const [moved] = order.splice(from, 1);
  order.splice(to, 0, moved);
  return order;
}

function orderToMap(order: number[]): Map<number, number> {
  const map = new Map<number, number>();
  order.forEach((oldIndex, newIndex) => map.set(oldIndex, newIndex));
  return map;
}

function requireLayout(layout: TableLayout): TableLayout {
  return normalizeLayout(layout);
}

function requireIndex(index: number, maxInclusive: number, label: string): number {
  if (!Number.isInteger(index) || index < 0 || index > maxInclusive) {
    throw new Error(`删除${label}位置超出范围`);
  }
  return index;
}

/** 在 at 位置插入一行（0 到 rows 之间），原有行及其引用整体下移。 */
export function insertRow<T>(layout: TableLayout, cells: CellMap<T>, at: number): {
  layout: TableLayout;
  cells: CellMap<T>;
} {
  const base = requireLayout(layout);
  const rows = base.rows;
  if (rows >= MAX_ROWS) throw new Error(`表格最多 ${MAX_ROWS} 行`);
  const index = Math.min(rows, Math.max(0, toInt(at, rows)));
  const nextRows = rows + 1;
  const merges = base.merges.map((merge) => {
    if (index <= merge.r1) return { ...merge, r1: merge.r1 + 1, r2: merge.r2 + 1 };
    if (index <= merge.r2) return { ...merge, r2: merge.r2 + 1 };
    return merge;
  });
  const remap = (row: number, col: number): [number, number] =>
    row >= index ? [row + 1, col] : [row, col];
  const nextStyles = base.styles ? remapCells(base.styles, nextRows, base.cols, remap) : undefined;
  const nextCellTypes = base.cellTypes ? remapCells(base.cellTypes, nextRows, base.cols, remap) : undefined;
  const nextLayout = normalizeLayout({
    ...base,
    rows: nextRows,
    merges: sanitizeMerges(merges, nextRows, base.cols),
    rowHeights: insertIntoArray(
      base.rowHeights,
      index,
      DEFAULT_ROW_HEIGHT_MM,
      nextRows,
      DEFAULT_ROW_HEIGHT_MM,
    ),
    ...(nextStyles ? { styles: nextStyles } : {}),
    ...(nextCellTypes ? { cellTypes: nextCellTypes } : {}),
  });
  const nextCells = remapCells(cells, nextRows, base.cols, remap);
  return { layout: nextLayout, cells: nextCells };
}

/** 删除 at 位置的行；只剩一行时清空该行内容但保留 1 行。 */
export function deleteRow<T>(layout: TableLayout, cells: CellMap<T>, at: number): {
  layout: TableLayout;
  cells: CellMap<T>;
} {
  const base = requireLayout(layout);
  const rows = base.rows;
  const index = requireIndex(at, rows - 1, '行');
  const nextRows = Math.max(1, rows - 1);
  const merges = base.merges.flatMap((merge) => {
    if (index < merge.r1) return [{ ...merge, r1: merge.r1 - 1, r2: merge.r2 - 1 }];
    if (index > merge.r2) return [merge];
    if (merge.r1 === merge.r2) return [];
    return [{ ...merge, r2: merge.r2 - 1 }];
  });
  const remap = (row: number, col: number): [number, number] | null => {
    if (row === index) return null;
    return row > index ? [row - 1, col] : [row, col];
  };
  const nextStyles = base.styles ? remapCells(base.styles, nextRows, base.cols, remap) : undefined;
  const nextCellTypes = base.cellTypes ? remapCells(base.cellTypes, nextRows, base.cols, remap) : undefined;
  const nextLayout = normalizeLayout({
    ...base,
    rows: nextRows,
    merges: sanitizeMerges(merges, nextRows, base.cols),
    rowHeights: removeFromArray(base.rowHeights, index, nextRows, DEFAULT_ROW_HEIGHT_MM),
    ...(nextStyles ? { styles: nextStyles } : {}),
    ...(nextCellTypes ? { cellTypes: nextCellTypes } : {}),
  });
  const nextCells = remapCells(cells, nextRows, base.cols, remap);
  return { layout: nextLayout, cells: nextCells };
}

/** 在 at 位置插入一列（0 到 cols 之间）。 */
export function insertCol<T>(layout: TableLayout, cells: CellMap<T>, at: number): {
  layout: TableLayout;
  cells: CellMap<T>;
} {
  const base = requireLayout(layout);
  const cols = base.cols;
  if (cols >= MAX_COLS) throw new Error(`表格最多 ${MAX_COLS} 列`);
  const index = Math.min(cols, Math.max(0, toInt(at, cols)));
  const nextCols = cols + 1;
  const merges = base.merges.map((merge) => {
    if (index <= merge.c1) return { ...merge, c1: merge.c1 + 1, c2: merge.c2 + 1 };
    if (index <= merge.c2) return { ...merge, c2: merge.c2 + 1 };
    return merge;
  });
  const remap = (row: number, col: number): [number, number] =>
    col >= index ? [row, col + 1] : [row, col];
  const nextStyles = base.styles ? remapCells(base.styles, base.rows, nextCols, remap) : undefined;
  const nextCellTypes = base.cellTypes ? remapCells(base.cellTypes, base.rows, nextCols, remap) : undefined;
  const nextLayout = normalizeLayout({
    ...base,
    cols: nextCols,
    merges: sanitizeMerges(merges, base.rows, nextCols),
    colWidths: insertIntoArray(
      base.colWidths,
      index,
      DEFAULT_COL_WIDTH,
      nextCols,
      DEFAULT_COL_WIDTH,
    ),
    ...(nextStyles ? { styles: nextStyles } : {}),
    ...(nextCellTypes ? { cellTypes: nextCellTypes } : {}),
  });
  const nextCells = remapCells(cells, base.rows, nextCols, remap);
  return { layout: nextLayout, cells: nextCells };
}

/** 删除 at 位置的列；只剩一列时清空该列内容但保留 1 列。 */
export function deleteCol<T>(layout: TableLayout, cells: CellMap<T>, at: number): {
  layout: TableLayout;
  cells: CellMap<T>;
} {
  const base = requireLayout(layout);
  const cols = base.cols;
  const index = requireIndex(at, cols - 1, '列');
  const nextCols = Math.max(1, cols - 1);
  const merges = base.merges.flatMap((merge) => {
    if (index < merge.c1) return [{ ...merge, c1: merge.c1 - 1, c2: merge.c2 - 1 }];
    if (index > merge.c2) return [merge];
    if (merge.c1 === merge.c2) return [];
    return [{ ...merge, c2: merge.c2 - 1 }];
  });
  const remap = (row: number, col: number): [number, number] | null => {
    if (col === index) return null;
    return col > index ? [row, col - 1] : [row, col];
  };
  const nextStyles = base.styles ? remapCells(base.styles, base.rows, nextCols, remap) : undefined;
  const nextCellTypes = base.cellTypes ? remapCells(base.cellTypes, base.rows, nextCols, remap) : undefined;
  const nextLayout = normalizeLayout({
    ...base,
    cols: nextCols,
    merges: sanitizeMerges(merges, base.rows, nextCols),
    colWidths: removeFromArray(base.colWidths, index, nextCols, DEFAULT_COL_WIDTH),
    ...(nextStyles ? { styles: nextStyles } : {}),
    ...(nextCellTypes ? { cellTypes: nextCellTypes } : {}),
  });
  const nextCells = remapCells(cells, base.rows, nextCols, remap);
  return { layout: nextLayout, cells: nextCells };
}

/** 把 from 行移动到 to（to 为移动完成后的目标下标）。 */
export function moveRow<T>(layout: TableLayout, cells: CellMap<T>, from: number, to: number): {
  layout: TableLayout;
  cells: CellMap<T>;
} {
  const base = requireLayout(layout);
  const rows = base.rows;
  if (!Number.isInteger(from) || from < 0 || from >= rows || !Number.isInteger(to) || to < 0 || to >= rows) {
    throw new Error('移动行位置超出范围');
  }
  if (from === to) return { layout: base, cells: remapCells(cells, rows, base.cols, (r, c) => [r, c]) };
  const order = moveOrder(rows, from, to);
  const mapping = orderToMap(order);
  const merges = sanitizeMerges(
    base.merges.map((merge) => {
      const a = mapping.get(merge.r1) ?? merge.r1;
      const b = mapping.get(merge.r2) ?? merge.r2;
      return { ...merge, r1: Math.min(a, b), r2: Math.max(a, b) };
    }),
    rows,
    base.cols,
  );
  const nextLayoutBase: TableLayout = {
    ...base,
    merges,
    rowHeights: reorderRowValues(base.rowHeights, order, DEFAULT_ROW_HEIGHT_MM),
  };
  const remap = (row: number, col: number): [number, number] => [mapping.get(row) ?? row, col];
  const nextStyles = base.styles ? remapCells(base.styles, rows, base.cols, remap) : undefined;
  const nextCellTypes = base.cellTypes ? remapCells(base.cellTypes, rows, base.cols, remap) : undefined;
  const nextLayout = normalizeLayout({
    ...nextLayoutBase,
    ...(nextStyles ? { styles: nextStyles } : {}),
    ...(nextCellTypes ? { cellTypes: nextCellTypes } : {}),
  });
  const nextCells = remapCells(cells, rows, base.cols, remap);
  return { layout: nextLayout, cells: nextCells };
}

/** 把 from 列移动到 to（to 为移动完成后的目标下标）。 */
export function moveCol<T>(layout: TableLayout, cells: CellMap<T>, from: number, to: number): {
  layout: TableLayout;
  cells: CellMap<T>;
} {
  const base = requireLayout(layout);
  const cols = base.cols;
  if (!Number.isInteger(from) || from < 0 || from >= cols || !Number.isInteger(to) || to < 0 || to >= cols) {
    throw new Error('移动列位置超出范围');
  }
  if (from === to) return { layout: base, cells: remapCells(cells, base.rows, cols, (r, c) => [r, c]) };
  const order = moveOrder(cols, from, to);
  const mapping = orderToMap(order);
  const merges = sanitizeMerges(
    base.merges.map((merge) => {
      const a = mapping.get(merge.c1) ?? merge.c1;
      const b = mapping.get(merge.c2) ?? merge.c2;
      return { ...merge, c1: Math.min(a, b), c2: Math.max(a, b) };
    }),
    base.rows,
    cols,
  );
  const nextLayoutBase: TableLayout = {
    ...base,
    merges,
    colWidths: reorderRowValues(base.colWidths, order, DEFAULT_COL_WIDTH),
  };
  const remap = (row: number, col: number): [number, number] => [row, mapping.get(col) ?? col];
  const nextStyles = base.styles ? remapCells(base.styles, base.rows, cols, remap) : undefined;
  const nextCellTypes = base.cellTypes ? remapCells(base.cellTypes, base.rows, cols, remap) : undefined;
  const nextLayout = normalizeLayout({
    ...nextLayoutBase,
    ...(nextStyles ? { styles: nextStyles } : {}),
    ...(nextCellTypes ? { cellTypes: nextCellTypes } : {}),
  });
  const nextCells = remapCells(cells, base.rows, cols, remap);
  return { layout: nextLayout, cells: nextCells };
}

/**
 * 校验并新增合并区域。失败时抛出中文 Error，由调用方提示用户。
 * 成功返回包含新合并的 merges（稳定排序，不修改传入布局）。
 */
export function mergeCells(
  layout: TableLayout,
  range: MergeRange,
): { merges: MergeRange[] } {
  const rows = clampInt(layout.rows, 1, MAX_ROWS, 10);
  const cols = clampInt(layout.cols, 1, MAX_COLS, 6);
  const headerRows = clampInt(layout.headerRows ?? 0, 0, rows, 0);
  const { r1, c1, r2, c2 } = range;
  if (![r1, c1, r2, c2].every((n) => Number.isInteger(n))) {
    throw new Error('合并区域坐标必须为整数');
  }
  if (r1 > r2 || c1 > c2) {
    throw new Error('合并区域起点不能大于终点');
  }
  if (r1 < 0 || c1 < 0 || r2 >= rows || c2 >= cols) {
    throw new Error('合并区域超出表格范围');
  }
  if (mergeArea(range) <= 1) {
    throw new Error('合并区域至少包含两个单元格');
  }
  if (mergeArea(range) > MAX_MERGE_CELLS) {
    throw new Error(`单次合并不能超过 ${MAX_MERGE_CELLS} 个单元格`);
  }
  if (r1 < headerRows && r2 >= headerRows) {
    throw new Error('合并区域不能跨越表头行边界');
  }
  const existing = sanitizeMerges(layout.merges ?? [], rows, cols);
  if (existing.some((merge) => rangesOverlap(merge, range))) {
    throw new Error('合并区域与已有合并单元格重叠');
  }
  return { merges: sortMerges([...existing, { r1, c1, r2, c2 }]) };
}

/** 拆分 anchorKey 所在的合并区域；未命中时保持原样。 */
export function splitMerge(layout: TableLayout, anchorKey: string): { merges: MergeRange[] } {
  const pos = parseCellKey(anchorKey);
  if (!pos) return { merges: sortMerges(layout.merges ?? []) };
  return {
    merges: sortMerges(
      (layout.merges ?? []).filter(
        (merge) => !(pos.row >= merge.r1 && pos.row <= merge.r2 && pos.col >= merge.c1 && pos.col <= merge.c2),
      ),
    ),
  };
}

/** 结构校验：返回中文错误信息数组，空数组代表合法。 */
export function validateLayout(layout: TableLayout): string[] {
  const errors: string[] = [];
  const rows = layout.rows;
  const cols = layout.cols;
  if (!Number.isInteger(rows) || rows < 1 || rows > MAX_ROWS) {
    errors.push(`表格行数必须为 1-${MAX_ROWS} 的整数`);
  }
  if (!Number.isInteger(cols) || cols < 1 || cols > MAX_COLS) {
    errors.push(`表格列数必须为 1-${MAX_COLS} 的整数`);
  }
  const safeRows = Number.isInteger(rows) && rows >= 1 ? rows : 1;
  const safeCols = Number.isInteger(cols) && cols >= 1 ? cols : 1;
  const headerRows = layout.headerRows ?? 0;
  if (!Number.isInteger(headerRows) || headerRows < 0 || headerRows > safeRows) {
    errors.push('表头行数必须为 0 到表格行数之间的整数');
  }

  const checkSizes = (values: unknown, expected: number, label: string) => {
    if (values === undefined) return;
    if (!Array.isArray(values) || values.length !== expected) {
      errors.push(`${label}数组长度必须等于${label === '行高' ? '行数' : '列数'}`);
      return;
    }
    if (values.some((n) => typeof n !== 'number' || !Number.isFinite(n) || n <= 0)) {
      errors.push(`${label}必须为正数`);
    }
  };
  checkSizes(layout.rowHeights, safeRows, '行高');
  checkSizes(layout.colWidths, safeCols, '列宽');

  const accepted: MergeRange[] = [];
  (layout.merges ?? []).forEach((merge, index) => {
    if (!isMergeShape(merge)) {
      errors.push(`合并区域 #${index + 1} 坐标无效`);
      return;
    }
    if (merge.r1 < 0 || merge.c1 < 0 || merge.r2 >= safeRows || merge.c2 >= safeCols) {
      errors.push(`合并区域 #${index + 1} 超出表格范围`);
    } else if (merge.r1 > merge.r2 || merge.c1 > merge.c2) {
      errors.push(`合并区域 #${index + 1} 坐标无效`);
    } else {
      if (mergeArea(merge) > MAX_MERGE_CELLS) {
        errors.push(`合并区域 #${index + 1} 超过 ${MAX_MERGE_CELLS} 个单元格`);
      }
      if (merge.r1 < headerRows && merge.r2 >= headerRows) {
        errors.push(`合并区域 #${index + 1} 跨越表头行边界`);
      }
      if (accepted.some((item) => rangesOverlap(item, merge))) {
        errors.push(`合并区域 #${index + 1} 与已有合并单元格重叠`);
      } else {
        accepted.push(merge);
      }
    }
  });

  const checkRefs = (record: Record<string, unknown> | undefined, label: string) => {
    if (!record) return;
    Object.keys(record).forEach((key) => {
      const pos = parseCellKey(key);
      if (!pos || pos.row >= safeRows || pos.col >= safeCols) {
        errors.push(`${label}引用越界: ${key}`);
      }
    });
  };
  checkRefs(layout.styles as Record<string, unknown> | undefined, '单元格样式');
  checkRefs(layout.cellTypes as Record<string, unknown> | undefined, '单元格类型');

  Object.entries(layout.cellTypes ?? {}).forEach(([key, cellType]) => {
    if (!cellType || !CELL_TYPES.includes(cellType.type)) {
      errors.push(`单元格 ${key} 的类型无效`);
      return;
    }
    if (cellType.type === 'select' && (!Array.isArray(cellType.options) || !cellType.options.length)) {
      errors.push(`单元格 ${key} 为选择项但缺少可选项`);
    }
  });

  if (layout.footer !== undefined && typeof layout.footer !== 'string') {
    errors.push('页脚文案必须为字符串');
  }
  return errors;
}
