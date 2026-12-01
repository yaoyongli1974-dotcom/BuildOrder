import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { ClipboardEvent, KeyboardEvent, ReactNode, UIEvent } from 'react';
import type {
  CellStyle, CellType, FieldDef, MergeRange, PrintConfig, TableLayout,
} from '../types/api';
import { cellKey, columnLabel, coveredCells, parseCellKey, styleToCss } from '../utils/format';

export interface NormalizedCell {
  value: string;
  style: CellStyle;
}

interface SheetTableProps {
  layout: TableLayout;
  cells: Record<string, NormalizedCell>;
  merges?: MergeRange[];
  editable?: boolean;
  selectedKeys?: Set<string>;
  invalidKeys?: Set<string>;
  activeKey?: string;
  formulaValues?: Record<string, string>;
  formulaErrors?: Record<string, { code: string; message: string }>;
  onSelect?: (key: string, shiftKey: boolean) => void;
  onChange?: (key: string, value: string) => void;
  onNavigate?: (key: string) => void;
  /** 区域粘贴：值矩阵从 startKey 开始写入 */
  onPasteRange?: (startKey: string, values: string[][]) => void;
  /** 区域复制：返回 TSV 文本；返回 null 时保留浏览器默认复制 */
  onCopyRange?: (keys: Set<string>) => string | null;
  className?: string;
  /** 强制启用/禁用行虚拟化；默认大表格（>= 60 行）自动启用 */
  virtualize?: boolean;
  /** 虚拟滚动视口高度（px） */
  viewportHeight?: number;
  /** 上下预渲染行数 */
  overscan?: number;
  onRenderMetric?: (metric: TableRenderMetric) => void;
}

export interface TableRenderMetric {
  rows: number;
  cols: number;
  renderedRows: number;
  virtualized: boolean;
  durationMs: number;
}

const VIRTUALIZE_THRESHOLD = 60;
const DEFAULT_ROW_PX = 38;

const ROW_HEIGHT_MM_TO_PX = 3.7795;

function rowHeightPixels(heightMm: number | undefined): number | undefined {
  if (typeof heightMm !== 'number' || !Number.isFinite(heightMm) || heightMm <= 0) return undefined;
  return heightMm * ROW_HEIGHT_MM_TO_PX;
}

function nextNavigableKey(
  row: number,
  col: number,
  deltaRow: number,
  deltaCol: number,
  rows: number,
  cols: number,
  covered: Set<string>,
): string | null {
  let r = row + deltaRow;
  let c = col + deltaCol;
  while (r >= 0 && r < rows && c >= 0 && c < cols) {
    if (!covered.has(`${r}:${c}`)) return cellKey(r, c);
    r += deltaRow;
    c += deltaCol;
  }
  return null;
}

interface SheetRowProps {
  row: number;
  cols: number;
  rows: number;
  cells: Record<string, NormalizedCell>;
  covered: Set<string>;
  mergeMap: Map<string, MergeRange>;
  selectedKeys?: Set<string>;
  invalidKeys?: Set<string>;
  activeKey?: string;
  formulaValues?: Record<string, string>;
  formulaErrors?: Record<string, { code: string; message: string }>;
  editable: boolean;
  lazyEditor: boolean;
  isHeader: boolean;
  cellTypes?: Record<string, CellType>;
  templateStyles?: Record<string, CellStyle>;
  heightPx?: number;
  onSelect: (key: string, shiftKey: boolean) => void;
  onChange: (key: string, value: string) => void;
  onNavigate: (key: string) => void;
}

function rowCellsEqual(prev: SheetRowProps, next: SheetRowProps): boolean {
  if (prev.row !== next.row || prev.cols !== next.cols || prev.rows !== next.rows) return false;
  if (prev.editable !== next.editable || prev.isHeader !== next.isHeader) return false;
  if (prev.lazyEditor !== next.lazyEditor) return false;
  if (prev.activeKey !== next.activeKey || prev.heightPx !== next.heightPx) return false;
  if (prev.covered !== next.covered || prev.mergeMap !== next.mergeMap) return false;
  if (prev.selectedKeys !== next.selectedKeys || prev.invalidKeys !== next.invalidKeys) return false;
  if (prev.cellTypes !== next.cellTypes || prev.templateStyles !== next.templateStyles) return false;
  if (prev.formulaValues !== next.formulaValues || prev.formulaErrors !== next.formulaErrors) return false;
  if (prev.onSelect !== next.onSelect || prev.onChange !== next.onChange || prev.onNavigate !== next.onNavigate) return false;
  if (prev.cells === next.cells) return true;
  for (let col = 0; col < prev.cols; col += 1) {
    const key = cellKey(prev.row, col);
    const a = prev.cells[key];
    const b = next.cells[key];
    if (a === b) continue;
    if (!a || !b) return false;
    if (a.value !== b.value || a.style !== b.style) return false;
  }
  return true;
}

const SheetRow = memo(function SheetRow({
  row,
  cols,
  rows,
  cells,
  covered,
  mergeMap,
  selectedKeys,
  invalidKeys,
  activeKey,
  formulaValues,
  formulaErrors,
  editable,
  lazyEditor,
  isHeader,
  cellTypes,
  templateStyles,
  heightPx,
  onSelect,
  onChange,
  onNavigate,
}: SheetRowProps) {
  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement | HTMLSelectElement>, key: string) => {
    // 不拦截 Ctrl/Cmd/Alt 组合键，保证复制粘贴等系统快捷键正常。
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    let target: string | null = null;
    if (event.key === 'Enter') {
      target = nextNavigableKey(row, parseCellKey(key)?.col ?? 0, event.shiftKey ? -1 : 1, 0, rows, cols, covered);
    } else if (event.key === 'Tab') {
      target = nextNavigableKey(row, parseCellKey(key)?.col ?? 0, 0, event.shiftKey ? -1 : 1, rows, cols, covered);
    }
    if (!target) return;
    event.preventDefault();
    onNavigate(target);
  };

  return (
    <tr style={heightPx ? { height: heightPx } : undefined}>
      {Array.from({ length: cols }, (_, col) => {
        if (covered.has(`${row}:${col}`)) return null;
        const key = cellKey(row, col);
        const merge = mergeMap.get(`${row}:${col}`);
        const cell = cells[key] || { value: '', style: {} };
        const formulaValue = formulaValues?.[key];
        const formulaError = formulaErrors?.[key];
        const displayValue = formulaValue ?? cell.value;
        const templateStyle = templateStyles?.[key] || {};
        const cellType = cellTypes?.[key];
        const classes = [
          selectedKeys?.has(key) ? 'selected' : '',
          activeKey === key ? 'active' : '',
          isHeader ? 'header-cell' : '',
          invalidKeys?.has(key) ? 'invalid' : '',
          formulaValue !== undefined ? 'formula-cell' : '',
          formulaError ? 'formula-error' : '',
        ].filter(Boolean).join(' ');
        const tdStyle = styleToCss({ ...templateStyle, ...cell.style });
        if (heightPx) tdStyle.height = heightPx;
        const commonProps = {
          'aria-label': `单元格 ${key}`,
          value: displayValue,
          onChange: (event: { target: { value: string } }) => onChange(key, event.target.value),
          onKeyDown: (event: KeyboardEvent<HTMLInputElement | HTMLSelectElement>) => handleKeyDown(event, key),
          style: { textAlign: cell.style.align || 'left' as const },
        };
        let editor: ReactNode = null;
        if (formulaValue !== undefined || formulaError) {
          editor = (
            <span
              title={formulaError ? `公式错误：${formulaError.message}` : '公式计算结果（在右侧“公式”中修改）'}
              style={{ whiteSpace: 'pre-wrap', color: formulaError ? '#cf1322' : '#0958d9' }}
            >
              {formulaError ? `#${formulaError.code}` : displayValue}
            </span>
          );
        } else if (editable && lazyEditor && activeKey !== key) {
          editor = <span className="cell-display" style={{ whiteSpace: 'pre-wrap', display: 'block', minHeight: 28 }}>{displayValue}</span>;
        } else if (editable) {
          if (cellType?.type === 'date') {
            editor = <input {...commonProps} type="date" />;
          } else if (cellType?.type === 'number') {
            editor = <input {...commonProps} type="number" step="any" />;
          } else if (cellType?.type === 'select') {
            const options = cellType.options?.length ? cellType.options : ['合格', '不合格'];
            const hasValue = cell.value === '' || options.includes(cell.value);
            editor = (
              <select {...commonProps}>
                <option value="">请选择</option>
                {!hasValue && <option value={cell.value}>{cell.value}</option>}
                {options.map((option) => <option key={option} value={option}>{option}</option>)}
              </select>
            );
          } else if (cellType?.type === 'signature') {
            editor = <input {...commonProps} type="text" className="signature-cell" />;
          } else {
            editor = <input {...commonProps} type="text" />;
          }
        } else {
          editor = <span style={{ whiteSpace: 'pre-wrap' }}>{displayValue}</span>;
        }
        return (
          <td
            key={key}
            className={classes}
            style={tdStyle}
            rowSpan={merge ? merge.r2 - merge.r1 + 1 : undefined}
            colSpan={merge ? merge.c2 - merge.c1 + 1 : undefined}
            onClick={(event) => onSelect(key, event.shiftKey)}
            data-cell={key}
          >
            {editor}
          </td>
        );
      })}
    </tr>
  );
}, rowCellsEqual);

export function SheetTable({
  layout,
  cells,
  merges = [],
  editable = false,
  selectedKeys,
  invalidKeys,
  activeKey,
  formulaValues,
  formulaErrors,
  onSelect,
  onChange,
  onNavigate,
  onPasteRange,
  onCopyRange,
  className,
  virtualize,
  viewportHeight = 360,
  overscan = 1,
  onRenderMetric,
}: SheetTableProps) {
  const rows = Math.max(1, Math.min(5000, layout.rows || 1));
  const cols = Math.max(1, Math.min(100, layout.cols || 1));
  const headerRows = Math.max(0, Math.min(rows, layout.headerRows || 0));
  const repeatHeader = layout.repeatHeader !== false;
  const splitHeader = headerRows > 0 && repeatHeader;
  const theadRows = splitHeader ? headerRows : 0;
  const bodyStart = theadRows;
  const bodyCount = rows - bodyStart;

  // 跨 thead/tbody 的合并无法用合法 HTML 表达；渲染时忽略（编辑时由校验拦截）。
  const visualMerges = useMemo(
    () => (splitHeader
      ? merges.filter((merge) => merge.r2 < headerRows || merge.r1 >= headerRows)
      : merges),
    [merges, splitHeader, headerRows],
  );
  const covered = useMemo(() => coveredCells(visualMerges), [visualMerges]);
  const mergeMap = useMemo(() => {
    const map = new Map<string, MergeRange>();
    visualMerges.forEach((merge) => map.set(`${merge.r1}:${merge.c1}`, merge));
    return map;
  }, [visualMerges]);

  // 通过 ref 保持回调引用稳定，避免父组件内联函数导致整表 memo 失效。
  const onSelectRef = useRef(onSelect);
  const onChangeRef = useRef(onChange);
  const onNavigateRef = useRef(onNavigate);
  onSelectRef.current = onSelect;
  onChangeRef.current = onChange;
  onNavigateRef.current = onNavigate;
  const handleSelect = useCallback((key: string, shiftKey: boolean) => onSelectRef.current?.(key, shiftKey), []);
  const handleChange = useCallback((key: string, value: string) => onChangeRef.current?.(key, value), []);
  const handleNavigate = useCallback((key: string) => onNavigateRef.current?.(key), []);

  const tableRef = useRef<HTMLTableElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const prevActiveRef = useRef<string | undefined>();
  const pendingFocusRef = useRef<string | undefined>();

  // 行高预算：优先使用 layout 行高（mm→px），用于虚拟滚动定位与撑开占位行。
  const rowHeightsPx = useMemo(
    () => Array.from({ length: bodyCount }, (_, index) =>
      rowHeightPixels(layout.rowHeights?.[bodyStart + index]) || DEFAULT_ROW_PX),
    [layout.rowHeights, bodyStart, bodyCount],
  );
  const offsets = useMemo(() => {
    const values = [0];
    for (const height of rowHeightsPx) values.push(values[values.length - 1] + height);
    return values;
  }, [rowHeightsPx]);

  const activeVirtual = virtualize ?? rows >= VIRTUALIZE_THRESHOLD;
  const virtualized = activeVirtual && bodyCount > VIRTUALIZE_THRESHOLD;
  const [scrollTop, setScrollTop] = useState(0);
  const [measuredHeight, setMeasuredHeight] = useState(viewportHeight);

  const windowRange = useMemo(() => {
    if (!virtualized) return { start: 0, end: bodyCount, top: 0, bottom: 0 };
    const height = measuredHeight || viewportHeight;
    let start = 0;
    while (start < bodyCount - 1 && offsets[start + 1] <= scrollTop) start += 1;
    let end = start;
    while (end < bodyCount && offsets[end] < scrollTop + height) end += 1;
    start = Math.max(0, start - overscan);
    end = Math.min(bodyCount, end + overscan);
    // 合并单元格锚点可能位于窗口上方；扩展窗口保证 rowSpan 合法且不丢内容。
    for (const merge of visualMerges) {
      const anchor = merge.r1 - bodyStart;
      const last = merge.r2 - bodyStart;
      if (last < 0) continue;
      if (anchor < start && last >= start) start = Math.max(0, anchor);
    }
    return {
      start,
      end,
      top: offsets[start],
      bottom: offsets[bodyCount] - offsets[end],
    };
  }, [virtualized, measuredHeight, viewportHeight, offsets, bodyCount, scrollTop, overscan, visualMerges, bodyStart]);

  useEffect(() => {
    if (!virtualized) return;
    const node = scrollRef.current;
    if (node && node.clientHeight) setMeasuredHeight(node.clientHeight);
  }, [virtualized]);

  const focusActive = useCallback(() => {
    const scope = tableRef.current;
    if (!scope || !activeKey) return false;
    const target = scope.querySelector<HTMLElement>(
      `[data-cell="${activeKey}"] input, [data-cell="${activeKey}"] select, [data-cell="${activeKey}"]`,
    );
    target?.focus();
    return Boolean(target && target.matches('input,select'));
  }, [activeKey]);

  useEffect(() => {
    if (!activeKey || prevActiveRef.current === activeKey) {
      if (activeKey && pendingFocusRef.current === activeKey) {
        if (focusActive()) pendingFocusRef.current = undefined;
      }
      return;
    }
    prevActiveRef.current = activeKey;
    if (focusActive()) return;
    const position = parseCellKey(activeKey);
    if (position && virtualized) {
      const bodyIndex = Math.max(0, Math.min(bodyCount - 1, position.row - bodyStart));
      const node = scrollRef.current;
      if (node) {
        node.scrollTop = Math.max(0, offsets[bodyIndex] - (measuredHeight || viewportHeight) / 3);
        setScrollTop(node.scrollTop);
      }
      pendingFocusRef.current = activeKey;
    }
  }, [activeKey, virtualized, bodyStart, bodyCount, offsets, measuredHeight, viewportHeight, focusActive]);

  const handleScroll = useCallback((event: UIEvent<HTMLDivElement>) => {
    const node = event.currentTarget;
    setScrollTop(node.scrollTop);
    if (node.clientHeight) setMeasuredHeight(node.clientHeight);
  }, []);

  const handlePaste = useCallback((event: ClipboardEvent<HTMLTableElement>) => {
    if (!onPasteRange) return;
    const text = event.clipboardData?.getData('text/plain') ?? '';
    if (!text) return;
    const key = activeKey || Array.from(selectedKeys || [])[0] || 'A1';
    const values = text.replace(/\r/g, '').split('\n').filter((line, index, all) =>
      !(index === all.length - 1 && line === '')).map((line) => line.split('\t'));
    if (!values.length) return;
    if (values.length === 1 && values[0].length === 1) return; // 单值交给浏览器输入框
    event.preventDefault();
    onPasteRange(key, values);
  }, [onPasteRange, activeKey, selectedKeys]);

  const handleCopy = useCallback((event: ClipboardEvent<HTMLTableElement>) => {
    if (!onCopyRange) return;
    const selection = typeof window !== 'undefined' ? window.getSelection()?.toString() : '';
    if (selection) return;
    const keys = selectedKeys && selectedKeys.size ? selectedKeys : new Set(activeKey ? [activeKey] : []);
    if (!keys.size) return;
    const text = onCopyRange(keys);
    if (text === null) return;
    event.preventDefault();
    event.clipboardData.setData('text/plain', text);
  }, [onCopyRange, selectedKeys, activeKey]);

  // colWidths 是相对权重（与后端 PDF/XLSX 一致），前端按百分比分配总宽。
  const colWeights = Array.from({ length: cols }, (_, index) =>
    Math.max(0, Number(layout.colWidths?.[index]) || 0),
  );
  const totalWeight = colWeights.reduce((sum, value) => sum + value, 0);
  const colPercent = (index: number) =>
    `${totalWeight > 0 ? ((colWeights[index] || 0) / totalWeight) * 100 : 100 / cols}%`;

  const renderRow = (row: number) => (
    <SheetRow
      key={row}
      row={row}
      rows={rows}
      cols={cols}
      cells={cells}
      covered={covered}
      mergeMap={mergeMap}
      selectedKeys={selectedKeys}
      invalidKeys={invalidKeys}
      activeKey={activeKey}
      formulaValues={formulaValues}
      formulaErrors={formulaErrors}
      editable={editable}
      lazyEditor={virtualized}
      isHeader={row < headerRows}
      cellTypes={layout.cellTypes}
      templateStyles={layout.styles}
      heightPx={rowHeightPixels(layout.rowHeights?.[row])}
      onSelect={handleSelect}
      onChange={handleChange}
      onNavigate={handleNavigate}
    />
  );

  const renderedCount = splitHeader
    ? theadRows + (windowRange.end - windowRange.start)
    : windowRange.end - windowRange.start;
  useLayoutEffect(() => {
    if (!onRenderMetric) return;
    // 渲染耗时由浏览器 PerformanceObserver（longtask）与交互指标补充；
    // 组件内不调用 performance.now() 以免破坏 React 渲染纯度。
    onRenderMetric({
      rows, cols, renderedRows: renderedCount, virtualized, durationMs: 0,
    });
  }, [onRenderMetric, rows, cols, renderedCount, virtualized]);

  const table = (
    <table
      ref={tableRef}
      className={`editor-sheet ${className || ''}`}
      style={{ width: '100%', tableLayout: 'fixed' }}
      onPaste={handlePaste}
      onCopy={handleCopy}
    >
      <colgroup>
        {Array.from({ length: cols }, (_, c) => (
          <col key={c} style={{ width: colPercent(c) }} />
        ))}
      </colgroup>
      {splitHeader ? (
        <>
          <thead style={virtualized ? { position: 'sticky', top: 0, zIndex: 2 } : undefined}>
            {Array.from({ length: theadRows }, (_, row) => renderRow(row))}
          </thead>
          <tbody>
            {virtualized && windowRange.top > 0 && (
              <tr aria-hidden="true" style={{ height: windowRange.top }}>
                <td colSpan={cols} style={{ padding: 0, border: 0 }} />
              </tr>
            )}
            {Array.from({ length: windowRange.end - windowRange.start }, (_, index) =>
              renderRow(bodyStart + windowRange.start + index))}
            {virtualized && windowRange.bottom > 0 && (
              <tr aria-hidden="true" style={{ height: windowRange.bottom }}>
                <td colSpan={cols} style={{ padding: 0, border: 0 }} />
              </tr>
            )}
          </tbody>
        </>
      ) : (
        <tbody>
          {virtualized && windowRange.top > 0 && (
            <tr aria-hidden="true" style={{ height: windowRange.top }}>
              <td colSpan={cols} style={{ padding: 0, border: 0 }} />
            </tr>
          )}
          {Array.from({ length: windowRange.end - windowRange.start }, (_, index) =>
            renderRow(windowRange.start + index))}
          {virtualized && windowRange.bottom > 0 && (
            <tr aria-hidden="true" style={{ height: windowRange.bottom }}>
              <td colSpan={cols} style={{ padding: 0, border: 0 }} />
            </tr>
          )}
        </tbody>
      )}
    </table>
  );

  if (!virtualized) return table;
  return (
    <div
      ref={scrollRef}
      className="sheet-virtual-scroll"
      style={{ maxHeight: viewportHeight, overflow: 'auto', position: 'relative' }}
      onScroll={handleScroll}
      data-virtualized="true"
      data-rendered-rows={renderedCount}
    >
      {table}
    </div>
  );
}

/** 只读打印视图：在屏幕中隐藏，仅供 @media print 使用 */
export function PrintSheet({
  title,
  projectInfo,
  fields,
  data,
  computed,
  layout,
  cells,
  merges,
  printConfig,
  formulaValues,
  formulaErrors,
}: {
  title: string;
  projectInfo: Record<string, unknown>;
  fields: FieldDef[];
  data: Record<string, unknown>;
  computed?: Record<string, unknown>;
  layout: TableLayout;
  cells: Record<string, NormalizedCell>;
  merges: MergeRange[];
  printConfig?: PrintConfig;
  formulaValues?: Record<string, string>;
  formulaErrors?: Record<string, { code: string; message: string }>;
}) {
  const infoEntries: Array<[string, unknown]> = [
    ['工程名称', projectInfo.name],
    ['工程编号', projectInfo.code],
    ['建设单位', projectInfo.build_unit],
    ['施工单位', projectInfo.construction_unit],
    ['监理单位', projectInfo.supervision_unit],
    ['项目经理', projectInfo.project_manager],
  ];
  const fieldValue = (field: FieldDef): unknown => {
    if (field.type === 'autofill') return computed?.[field.name] ?? data[field.name];
    return data[field.name] ?? computed?.[field.name];
  };
  const scalarFields = fields
    .filter((field) => field.type !== 'dynamic_table')
    .filter((field) => {
      const value = fieldValue(field);
      return value !== undefined && value !== null && String(value) !== '';
    });
  return (
    <div className="print-root print-only print-sheet">
      <h2>{title}</h2>
      <div className="print-info">
        {infoEntries.map(([label, value]) => (
          <div key={String(label)}><strong>{label}：</strong>{String(value ?? '—')}</div>
        ))}
      </div>
      <div style={{ marginBottom: 8, fontSize: '10pt' }}>
        {scalarFields.map((field) => (
          <span key={field.name} style={{ marginRight: 18 }}>
            {field.label || field.name}：{String(fieldValue(field) ?? '—')}
          </span>
        ))}
      </div>
      <SheetTable layout={layout} cells={cells} merges={merges} className="preview-table"
        formulaValues={formulaValues} formulaErrors={formulaErrors} />
      {fields.filter((f) => f.type === 'dynamic_table' && Array.isArray(data[f.name]) && (data[f.name] as unknown[]).length > 0).map((field) => {
        const rows = (data[field.name] as Array<Record<string, unknown>>) || [];
        const columns = field.columns || [];
        return (
          <div key={field.name} style={{ marginTop: 10, fontSize: '10pt' }}>
            <div style={{ marginBottom: 4 }}><strong>{field.label}：</strong></div>
            <table className="preview-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead>
                <tr>{columns.map((col) => <th key={col.name} style={{ border: '1px solid #000', padding: 4 }}>{col.label || col.name}</th>)}</tr>
              </thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr key={index}>{columns.map((col) => <td key={col.name} style={{ border: '1px solid #000', padding: 4 }}>{String(row[col.name] ?? '')}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      })}
      {layout.footer && <div className="print-footer">{layout.footer}</div>}
      {printConfig?.signature && <div className="print-signature">{printConfig.signature}</div>}
    </div>
  );
}

/** 打印页码配置：与纸张规则一起注入，打印结束后移除，避免污染普通页面 */
export interface PrintPageOptions {
  showPageNumbers?: boolean;
  showTotalPages?: boolean;
}

/** 根据打印配置注入 @page 规则，打印结束后移除，避免污染普通页面 */
export function applyPrintConfig(
  config?: PrintConfig,
  options?: PrintPageOptions | TableLayout,
): () => void {
  const style = document.createElement('style');
  style.id = 'zhuxu-print-config';
  const m = config?.margins || { top: 15, bottom: 15, left: 12, right: 12 };
  const showPageNumbers = options?.showPageNumbers !== false;
  const showTotalPages = options?.showTotalPages !== false;
  let pageNumberRule = '';
  if (showPageNumbers) {
    const content = showTotalPages
      ? '第 " counter(page) " 页 / 共 " counter(pages) " 页'
      : '第 " counter(page) " 页';
    pageNumberRule = ` @bottom-center { content: "${content}"; }`;
  }
  style.textContent = `@media print { @page { size: ${config?.page_size || 'A4'} ${config?.orientation || 'portrait'}; margin: ${m.top}mm ${m.right}mm ${m.bottom}mm ${m.left}mm;${pageNumberRule} } }`;
  document.head.appendChild(style);
  return () => style.remove();
}

export function columnHeaders(cols: number): string[] {
  return Array.from({ length: cols }, (_, i) => columnLabel(i));
}
