import { memo, useCallback, useEffect, useMemo, useRef } from 'react';
import type { KeyboardEvent, ReactNode } from 'react';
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
  className?: string;
}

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
  className,
}: SheetTableProps) {
  const rows = Math.max(1, Math.min(500, layout.rows || 1));
  const cols = Math.max(1, Math.min(100, layout.cols || 1));
  const headerRows = Math.max(0, Math.min(rows, layout.headerRows || 0));
  const repeatHeader = layout.repeatHeader !== false;
  const splitHeader = headerRows > 0 && repeatHeader;
  const theadRows = splitHeader ? headerRows : 0;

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
  const prevActiveRef = useRef<string | undefined>();
  useEffect(() => {
    if (!activeKey || prevActiveRef.current === activeKey) return;
    prevActiveRef.current = activeKey;
    const scope = tableRef.current;
    if (!scope) return;
    const target = scope.querySelector<HTMLElement>(
      `[data-cell="${activeKey}"] input, [data-cell="${activeKey}"] select`,
    );
    target?.focus();
  }, [activeKey]);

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
      isHeader={row < headerRows}
      cellTypes={layout.cellTypes}
      templateStyles={layout.styles}
      heightPx={rowHeightPixels(layout.rowHeights?.[row])}
      onSelect={handleSelect}
      onChange={handleChange}
      onNavigate={handleNavigate}
    />
  );

  return (
    <table
      ref={tableRef}
      className={`editor-sheet ${className || ''}`}
      style={{ width: '100%', tableLayout: 'fixed' }}
    >
      <colgroup>
        {Array.from({ length: cols }, (_, c) => (
          <col key={c} style={{ width: colPercent(c) }} />
        ))}
      </colgroup>
      {splitHeader ? (
        <>
          <thead>
            {Array.from({ length: theadRows }, (_, row) => renderRow(row))}
          </thead>
          <tbody>
            {Array.from({ length: rows - theadRows }, (_, index) => renderRow(index + theadRows))}
          </tbody>
        </>
      ) : (
        <tbody>
          {Array.from({ length: rows }, (_, row) => renderRow(row))}
        </tbody>
      )}
    </table>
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
