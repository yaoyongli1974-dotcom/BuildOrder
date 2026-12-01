import type { CSSProperties } from 'react';
import type { CellStyle, FieldDef, MergeRange, PrintConfig, TableLayout } from '../types/api';
import { cellKey, columnLabel, coveredCells, styleToCss } from '../utils/format';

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
  onSelect?: (key: string, shiftKey: boolean) => void;
  onChange?: (key: string, value: string) => void;
  className?: string;
}

export function SheetTable({
  layout,
  cells,
  merges = [],
  editable = false,
  selectedKeys,
  invalidKeys,
  onSelect,
  onChange,
  className,
}: SheetTableProps) {
  const rows = Math.max(1, Math.min(500, layout.rows || 1));
  const cols = Math.max(1, Math.min(100, layout.cols || 1));
  const covered = coveredCells(merges);
  const headerRows = layout.headerRows || 0;

  const tdStyle = (key: string): CSSProperties => {
    const cellStyle = cells[key]?.style || {};
    const templateStyle = layout.styles?.[key] || {};
    return styleToCss({ ...templateStyle, ...cellStyle });
  };

  return (
    <table className={`editor-sheet ${className || ''}`} style={{ width: layout.colWidths?.length ? layout.colWidths.reduce((a, b) => a + b, 0) : cols * 90 }}>
      <colgroup>
        {Array.from({ length: cols }, (_, c) => (
          <col key={c} style={{ width: layout.colWidths?.[c] ? `${layout.colWidths[c]}px` : 90 }} />
        ))}
      </colgroup>
      <tbody>
        {Array.from({ length: rows }, (_, r) => (
          <tr key={r} style={layout.rowHeights?.[r] ? { height: layout.rowHeights[r] } : undefined}>
            {Array.from({ length: cols }, (_, c) => {
              if (covered.has(`${r}:${c}`)) return null;
              const key = cellKey(r, c);
              const merge = merges.find((m) => m.r1 === r && m.c1 === c);
              const cell = cells[key] || { value: '', style: {} };
              const classes = [
                selectedKeys?.has(key) ? 'selected' : '',
                r < headerRows ? 'header-cell' : '',
                invalidKeys?.has(key) ? 'invalid' : '',
              ].filter(Boolean).join(' ');
              return (
                <td
                  key={key}
                  className={classes}
                  style={{ ...tdStyle(key), ...(layout.rowHeights?.[r] ? { height: layout.rowHeights[r] } : {}) }}
                  rowSpan={merge ? merge.r2 - merge.r1 + 1 : undefined}
                  colSpan={merge ? merge.c2 - merge.c1 + 1 : undefined}
                  onClick={(e) => onSelect?.(key, e.shiftKey)}
                  data-cell={key}
                >
                  {editable ? (
                    <input
                      value={cell.value}
                      aria-label={`单元格 ${key}`}
                      onChange={(e) => onChange?.(key, e.target.value)}
                      style={{ textAlign: cell.style.align || 'left' }}
                    />
                  ) : (
                    <span style={{ whiteSpace: 'pre-wrap' }}>{cell.value}</span>
                  )}
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** 只读打印视图：在屏幕中隐藏，仅供 @media print 使用 */
export function PrintSheet({
  title,
  projectInfo,
  fields,
  data,
  layout,
  cells,
  merges,
  printConfig,
}: {
  title: string;
  projectInfo: Record<string, unknown>;
  fields: FieldDef[];
  data: Record<string, unknown>;
  layout: TableLayout;
  cells: Record<string, NormalizedCell>;
  merges: MergeRange[];
  printConfig?: PrintConfig;
}) {
  const infoEntries: Array<[string, unknown]> = [
    ['工程名称', projectInfo.name],
    ['工程编号', projectInfo.code],
    ['建设单位', projectInfo.build_unit],
    ['施工单位', projectInfo.construction_unit],
    ['监理单位', projectInfo.supervision_unit],
    ['项目经理', projectInfo.project_manager],
  ];
  return (
    <div className="print-root print-only print-sheet">
      <h2>{title}</h2>
      <div className="print-info">
        {infoEntries.map(([label, value]) => (
          <div key={String(label)}><strong>{label}：</strong>{String(value ?? '—')}</div>
        ))}
      </div>
      <div style={{ marginBottom: 8, fontSize: '10pt' }}>
        {fields.filter((f) => f.type !== 'dynamic_table').slice(0, 12).map((field) => (
          <span key={field.name} style={{ marginRight: 18 }}>
            {field.label}：{String(data[field.name] ?? '—')}
          </span>
        ))}
      </div>
      <SheetTable layout={layout} cells={cells} merges={merges} className="preview-table" />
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
      {printConfig?.signature && <div className="print-signature">{printConfig.signature}</div>}
    </div>
  );
}

/** 根据打印配置注入 @page 规则，打印结束后移除，避免污染普通页面 */
export function applyPrintConfig(config?: PrintConfig): () => void {
  const style = document.createElement('style');
  style.id = 'zhuxu-print-config';
  const m = config?.margins || { top: 15, bottom: 15, left: 12, right: 12 };
  style.textContent = `@media print { @page { size: ${config?.page_size || 'A4'} ${config?.orientation || 'portrait'}; margin: ${m.top}mm ${m.right}mm ${m.bottom}mm ${m.left}mm; } }`;
  document.head.appendChild(style);
  return () => style.remove();
}

export function columnHeaders(cols: number): string[] {
  return Array.from({ length: cols }, (_, i) => columnLabel(i));
}
