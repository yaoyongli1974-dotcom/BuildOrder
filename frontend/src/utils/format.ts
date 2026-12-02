import dayjs from 'dayjs';
import type { CSSProperties } from 'react';
import type { CellStyle, CellValue, Category, StructureNode } from '../types/api';

export function formatDate(value?: string | null, withTime = false): string {
  if (!value) return '—';
  const d = dayjs(value);
  if (!d.isValid()) return value;
  return d.format(withTime ? 'YYYY-MM-DD HH:mm' : 'YYYY-MM-DD');
}

export function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}

export const STATUS_LABELS: Record<string, string> = {
  active: '进行中',
  archived: '已归档',
  draft: '草稿',
  editing: '编制中',
  completed: '已完成',
  published: '已发布',
  review: '审核中',
  deprecated: '已废止',
  disabled: '已停用',
};

export const ROLE_LABELS: Record<string, string> = {
  owner: '负责人',
  editor: '编辑者',
  viewer: '只读',
  system_admin: '系统管理员',
};

export function columnLabel(index: number): string {
  let n = index;
  let label = '';
  do {
    label = String.fromCharCode(65 + (n % 26)) + label;
    n = Math.floor(n / 26) - 1;
  } while (n >= 0);
  return label;
}

export function cellKey(row: number, col: number): string {
  return `${columnLabel(col)}${row + 1}`;
}

export function parseCellKey(key: string): { row: number; col: number } | null {
  const match = /^([A-Z]+)(\d+)$/.exec(key.trim().toUpperCase());
  if (!match) return null;
  let col = 0;
  for (const ch of match[1]) col = col * 26 + (ch.charCodeAt(0) - 64);
  return { row: Number(match[2]) - 1, col: col - 1 };
}

/** 兼容后端 cells 的两种形态：字符串或 {value, style} */
export function normalizeCell(value: CellValue | undefined): { value: string; style: CellStyle } {
  if (value === undefined || value === null) return { value: '', style: {} };
  if (typeof value === 'string') return { value, style: {} };
  return { value: String(value.value ?? ''), style: { ...(value.style || {}) } };
}

export function styleToCss(style: CellStyle): CSSProperties {
  return {
    fontWeight: style.bold ? 700 : undefined,
    fontStyle: style.italic ? 'italic' : undefined,
    textDecoration: style.underline ? 'underline' : undefined,
    textAlign: style.align,
    verticalAlign: style.valign,
    fontSize: (style.fontSize ?? style.font_size) ? `${style.fontSize ?? style.font_size}pt` : undefined,
    color: style.color,
    backgroundColor: style.background,
  };
}

export interface TreeWithCount<T> {
  id: string;
  document_count: number;
  children: T[];
}

/** 汇总树中所有节点的资料数量 */
export function sumTreeCount<T extends TreeWithCount<T>>(nodes: T[]): number {
  return nodes.reduce((sum, node) => sum + node.document_count + sumTreeCount(node.children || []), 0);
}

export function flattenTree<T extends { id: string; children: T[] }>(nodes: T[]): T[] {
  const result: T[] = [];
  const walk = (items: T[]) => {
    items.forEach((item) => {
      result.push(item);
      walk(item.children || []);
    });
  };
  walk(nodes);
  return result;
}

export function findNode<T extends { id: string; children: T[] }>(
  nodes: T[],
  id: string | null | undefined,
): T | null {
  if (!id) return null;
  return flattenTree(nodes).find((n) => n.id === id) || null;
}

export function categoryOptions(nodes: Category[], prefix = ''): Array<{ value: string; label: string }> {
  return nodes.flatMap((node) => [
    { value: node.id, label: `${prefix}${node.name}` },
    ...categoryOptions(node.children || [], `${prefix}${node.name} / `),
  ]);
}

export function structureOptions(
  nodes: StructureNode[],
  prefix = '',
): Array<{ value: string; label: string }> {
  return nodes.flatMap((node) => [
    { value: node.id, label: `${prefix}${node.name}` },
    ...structureOptions(node.children || [], `${prefix}${node.name} / `),
  ]);
}

export function downloadBlob(blob: Blob, fileName: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = fileName;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** 将合并区域展开为单元格坐标 Set，便于渲染时跳过被覆盖单元格 */
export function coveredCells(merges: Array<{ r1: number; c1: number; r2: number; c2: number }>): Set<string> {
  const set = new Set<string>();
  merges.forEach((m) => {
    for (let r = m.r1; r <= m.r2; r += 1) {
      for (let c = m.c1; c <= m.c2; c += 1) {
        if (r !== m.r1 || c !== m.c1) set.add(`${r}:${c}`);
      }
    }
  });
  return set;
}
