import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Descriptions, Divider, Input, InputNumber, List, message, Modal, Popconfirm,
  Select, Space, Tabs, Tag, Tooltip, Tree, Typography,
} from 'antd';
import type { DataNode } from 'antd/es/tree';
import {
  BoldOutlined,
  CheckCircleOutlined,
  CloudSyncOutlined,
  BorderOuterOutlined,
  CopyOutlined,
  DownOutlined,
  FileTextOutlined,
  FunctionOutlined,
  ItalicOutlined,
  LoadingOutlined,
  PaperClipOutlined,
  PlusOutlined,
  PrinterOutlined,
  RedoOutlined,
  ReloadOutlined,
  SaveOutlined,
  UndoOutlined,
  UnderlineOutlined,
  LinkOutlined,
} from '@ant-design/icons';
import { useNavigate, useParams } from 'react-router-dom';
import { documentsApi, categoriesApi } from '../api/documents';
import { exportsApi, preferences } from '../api/misc';
import { productApi, type AiCheckResult, type AiSuggestion } from '../api/product';
import { ApiException, getErrorMessage } from '../api/client';
import {
  EmptyState, ErrorState, LoadingState, PageHeader, StatusTag,
} from '../components';
import { FieldPanel } from '../components/FieldPanel';
import {
  PrintSheet, SheetTable, applyPrintConfig, type NormalizedCell, type TableRenderMetric,
} from '../components/SheetTable';
import { CopyDocumentModal, MoveDocumentModal } from '../components/DocumentDialogs';
import {
  cellKey, downloadBlob, formatDate, normalizeCell, parseCellKey,
} from '../utils/format';
import {
  DEFAULT_COL_WIDTH, DEFAULT_ROW_HEIGHT_MM,
  deleteCol, deleteRow, insertCol, insertRow, mergeCells, moveCol, moveRow,
  normalizeLayout, resolveLayout, splitMerge,
} from '../utils/tableOps';
import type {
  CellStyle, CellType, CellValue, Category, DocumentDetail, FieldDef, TableLayout,
  ValidationIssue,
} from '../types/api';
import { observeLongTasks, recordPerf } from '../utils/perf';
import { mergeSnapshots } from '../utils/merge';

const { Text } = Typography;

interface Snapshot {
  data: Record<string, unknown>;
  cells: Record<string, NormalizedCell>;
}

interface History {
  past: Snapshot[];
  present: Snapshot;
  future: Snapshot[];
}

type SaveStatus = 'idle' | 'saving' | 'saved' | 'error' | 'conflict';

interface ConflictInfo {
  server_version: number;
  server_data?: Record<string, unknown>;
  server_cells?: Record<string, CellValue>;
  conflict_type?: string;
  server_updated_at?: string | null;
  server_updated_by?: string | null;
  conflicts?: string[];
  merged?: { data: Record<string, unknown>; cells: Record<string, unknown> };
}

const draftKey = (id: string) => `zhuxu.draft.${id}`;

const FALLBACK_LAYOUT: TableLayout = { rows: 10, cols: 6, merges: [] };

function snapshotWithLayout(
  snapshot: Snapshot,
  nextLayout: TableLayout,
  nextCells?: Record<string, NormalizedCell>,
): Snapshot {
  // __layout 为文档级结构覆盖；__merges 继续镜像写入以兼容旧读取方。
  return {
    data: { ...snapshot.data, __layout: nextLayout, __merges: nextLayout.merges },
    cells: nextCells ?? snapshot.cells,
  };
}

function normalizeCells(raw: Record<string, CellValue> | undefined): Record<string, NormalizedCell> {
  const result: Record<string, NormalizedCell> = {};
  Object.entries(raw || {}).forEach(([key, value]) => {
    result[key] = normalizeCell(value as CellValue);
  });
  return result;
}

function snapshotOf(detail: DocumentDetail): Snapshot {
  return { data: { ...(detail.data || {}) }, cells: normalizeCells(detail.cells) };
}

function snapshotJson(snapshot: Snapshot): string {
  return JSON.stringify(snapshot);
}

function selectionRange(
  anchor?: string,
  focus?: string,
): { r1: number; c1: number; r2: number; c2: number } | null {
  const a = anchor ? parseCellKey(anchor) : null;
  const b = focus ? parseCellKey(focus) : null;
  if (!a || !b) return null;
  return {
    r1: Math.min(a.row, b.row),
    c1: Math.min(a.col, b.col),
    r2: Math.max(a.row, b.row),
    c2: Math.max(a.col, b.col),
  };
}

function expandRange(range: { r1: number; c1: number; r2: number; c2: number } | null): Set<string> {
  const set = new Set<string>();
  if (!range) return set;
  for (let r = range.r1; r <= range.r2; r += 1) {
    for (let c = range.c1; c <= range.c2; c += 1) set.add(cellKey(r, c));
  }
  return set;
}

function SaveStatusView({
  status,
  message,
  dirty,
  onRetry,
}: {
  status: SaveStatus;
  message?: string;
  dirty: boolean;
  onRetry?: () => void;
}) {
  if (status === 'saving') {
    return <span className="save-status saving"><LoadingOutlined /> 保存中…</span>;
  }
  if (status === 'error') {
    return (
      <span className="save-status error">
        <Alert type="error" showIcon message={<span>保存失败：{message} <Button size="small" type="link" onClick={onRetry}>重试</Button></span>} style={{ padding: '2px 8px' }} />
      </span>
    );
  }
  if (status === 'conflict') {
    return <span className="save-status conflict"><ReloadOutlined /> 版本冲突，需处理</span>;
  }
  if (dirty) return <span className="save-status conflict"><CloudSyncOutlined /> 有未保存修改</span>;
  return <span className="save-status saved"><CheckCircleOutlined /> 已保存</span>;
}


function AiSuggestionItem({
  item, busy, onAccept, onReject,
}: {
  item: AiSuggestion;
  busy: boolean;
  onAccept: (value: string, reason: string) => void;
  onReject: (reason: string) => void;
}) {
  const [value, setValue] = useState(item.suggestion || '');
  const [reason, setReason] = useState('');
  const clause = (item.source_ref || {}) as Record<string, unknown>;
  const statusColor = item.status === 'accepted' ? 'green' : item.status === 'rejected' ? 'red' : 'gold';
  const statusLabel = item.status === 'accepted' ? '已采纳' : item.status === 'rejected' ? '已拒绝' : '待审核';
  return (
    <List.Item>
      <div style={{ width: '100%' }}>
        <Space wrap size={6} style={{ marginBottom: 6 }}>
          <Tag color="blue">{item.field}</Tag>
          <Tag color={statusColor}>{statusLabel}</Tag>
          <Tag>来源：{item.source || 'local-rules'}</Tag>
          <Tag>{item.provider}/{item.model_version || 'n/a'}</Tag>
          {typeof item.confidence === 'number' && item.confidence > 0 && (
            <Tag color="purple">置信度 {(item.confidence * 100).toFixed(0)}%</Tag>
          )}
        </Space>
        <Typography.Paragraph style={{ marginBottom: 6 }}>{item.rationale}</Typography.Paragraph>
        {clause.clause_no || clause.code ? (
          <Alert
            type="info" showIcon style={{ marginBottom: 8 }}
            message={`依据：${String(clause.code || '')} ${String(clause.clause_no || '')} ${String(clause.title || '')}`}
            description={`${String(clause.source_document || '')}${clause.version ? ` · 版本 ${String(clause.version)}` : ''}`}
          />
        ) : null}
        {item.status === 'pending' ? (
          <>
            <Input.TextArea
              rows={2} value={value} disabled={busy}
              onChange={(e) => setValue(e.target.value)}
              placeholder="可人工修改后采纳"
            />
            <Input
              style={{ marginTop: 8 }} value={reason} disabled={busy}
              onChange={(e) => setReason(e.target.value)}
              placeholder="审核意见（可选，会写入审计记录）" maxLength={500}
            />
            <Space style={{ marginTop: 8 }}>
              <Button type="primary" size="small" loading={busy}
                onClick={() => onAccept(value, reason)}>采纳并写入</Button>
              <Button danger size="small" loading={busy}
                onClick={() => onReject(reason)}>拒绝</Button>
            </Space>
          </>
        ) : (
          <Typography.Text type="secondary">
            处理人 {item.decided_by || '—'} · {formatDate(item.decided_at, true)}
            {item.original_value ? ` · 原文：${item.original_value}` : ''}
          </Typography.Text>
        )}
      </div>
    </List.Item>
  );
}

export function DocumentEditorPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const prefs = useMemo(() => preferences.read(), []);

  const [history, setHistory] = useState<History | null>(null);
  const [version, setVersion] = useState(0);
  const [saveStatus, setSaveStatus] = useState<SaveStatus>('idle');
  const [dirty, setDirty] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [conflict, setConflict] = useState<ConflictInfo | null>(null);
  /** 本地编辑所基于的服务端快照，用于 409 三方合并；不可用时不自动合并。 */
  const baseSnapshotRef = useRef<Snapshot | null>(null);
  const [issues, setIssues] = useState<ValidationIssue[]>([]);
  const [anchor, setAnchor] = useState<string>();
  const [focus, setFocus] = useState<string>();
  const [selectedCategory, setSelectedCategory] = useState<string>();
  const [copyOpen, setCopyOpen] = useState(false);
  const [moveOpen, setMoveOpen] = useState(false);
  const [aiOpen, setAiOpen] = useState(false);
  const [aiSuggestions, setAiSuggestions] = useState<AiSuggestion[]>([]);
  const [aiCheckOpen, setAiCheckOpen] = useState(false);
  const [aiCheck, setAiCheck] = useState<AiCheckResult | null>(null);
  const aiMutation = useMutation({
    mutationFn: () => productApi.aiSuggestions(doc?.project_id || '', id!),
    onSuccess: async () => {
      const rows = await productApi.listAiSuggestions(doc!.project_id, id!);
      setAiSuggestions(rows);
      setAiOpen(true);
    },
  });
  const acceptAi = useMutation({
    mutationFn: (v: { sid: string; value: string; reason: string }) =>
      productApi.acceptAiSuggestion(doc!.project_id, v.sid, v.value, v.reason),
    onSuccess: async (row) => {
      message.success('建议已由人工确认并写入资料');
      setHistory((prev) => prev ? {
        past: [], future: [],
        present: { ...prev.present, data: { ...prev.present.data, [row.field]: row.suggestion } },
      } : prev);
      setVersion(row.applied_version || version);
      setDirty(false);
      setAiSuggestions(await productApi.listAiSuggestions(doc!.project_id, id!));
      await queryClient.invalidateQueries({ queryKey: ['document', id] });
    },
  });
  const rejectAi = useMutation({
    mutationFn: (v: { sid: string; reason: string }) =>
      productApi.rejectAiSuggestion(doc!.project_id, v.sid, v.reason),
    onSuccess: async () => {
      message.success('已拒绝该建议，资料未被修改');
      setAiSuggestions(await productApi.listAiSuggestions(doc!.project_id, id!));
    },
  });
  const aiCheckMutation = useMutation({
    mutationFn: () => productApi.aiCheck(doc!.project_id, id!),
    onSuccess: (result) => { setAiCheck(result); setAiCheckOpen(true); },
  });
  const [pdfUrl, setPdfUrl] = useState<string>();
  const [typeModalOpen, setTypeModalOpen] = useState(false);
  const [typeOptionsText, setTypeOptionsText] = useState('合格,不合格');
  const [formulaOpen, setFormulaOpen] = useState(false);
  const [formulaText, setFormulaText] = useState('');
  const initializedRef = useRef(false);
  const saveFnRef = useRef<() => Promise<void>>(async () => {});
  const formulaValuesRef = useRef<Record<string, string>>({});
  const noVirtual = typeof window !== 'undefined'
    && new URLSearchParams(window.location.search).get('novirtual') === '1';

  const { data: detail, isLoading, isError, refetch } = useQuery({
    queryKey: ['document', id],
    queryFn: () => documentsApi.get(id),
  });

  const { data: categories } = useQuery({
    queryKey: ['categories', detail?.document.project_id],
    queryFn: () => categoriesApi.list(detail!.document.project_id),
    enabled: Boolean(detail?.document.project_id),
  });

  const { data: categoryDocs } = useQuery({
    queryKey: ['documents', detail?.document.project_id, selectedCategory],
    queryFn: () => documentsApi.list(detail!.document.project_id, { category_id: selectedCategory, page_size: 20 }),
    enabled: Boolean(detail?.document.project_id && selectedCategory),
  });

  const current = history?.present;
  // dirty 使用显式状态，避免每次按键对 5 万单元格做 JSON 序列化导致输入卡顿。
  const fields: FieldDef[] = detail?.template.field_schema?.fields || [];
  const templateLayout = detail?.template.table_layout || FALLBACK_LAYOUT;
  const layout = useMemo(
    () => resolveLayout(templateLayout, current?.data || {}),
    [templateLayout, current?.data],
  );
  const merges = layout.merges;
  const range = useMemo(() => selectionRange(anchor, focus), [anchor, focus]);
  const selectedKeys = useMemo(() => expandRange(range), [range]);
  const anchorPos = useMemo(() => (anchor ? parseCellKey(anchor) : null), [anchor]);
  const activeKey = focus || anchor;

  const commit = useCallback((mutate: (snapshot: Snapshot) => Snapshot) => {
    setDirty(true);
    setHistory((prev) => {
      if (!prev) return prev;
      return {
        past: [...prev.past.slice(-59), prev.present],
        present: mutate(prev.present),
        future: [],
      };
    });
  }, []);

  const setCellValue = useCallback((key: string, value: string) => {
    commit((snap) => ({ ...snap, cells: { ...snap.cells, [key]: { ...(snap.cells[key] || { style: {} }), value } } }));
  }, [commit]);

  const pasteRange = useCallback((startKey: string, values: string[][]) => {
    const start = parseCellKey(startKey);
    if (!start || !values.length) return;
    const started = typeof performance !== 'undefined' ? performance.now() : Date.now();
    let written = 0;
    commit((snap) => {
      const cells = { ...snap.cells };
      values.forEach((line, dr) => {
        line.forEach((value, dc) => {
          const row = start.row + dr;
          const col = start.col + dc;
          if (row < 0 || col < 0 || row >= layout.rows || col >= layout.cols) return;
          const key = cellKey(row, col);
          cells[key] = { ...(cells[key] || { style: {} }), value };
          written += 1;
        });
      });
      return { ...snap, cells };
    });
    const ended = typeof performance !== 'undefined' ? performance.now() : Date.now();
    recordPerf('table.paste', {
      rows: values.length,
      cols: values[0]?.length || 0,
      written,
    }, ended - started);
  }, [commit, layout.rows, layout.cols]);

  const copyRange = useCallback((keys: Set<string>): string | null => {
    if (!current) return null;
    const positions = Array.from(keys).map((key) => parseCellKey(key)).filter(
      (value): value is { row: number; col: number } => value !== null,
    );
    if (!positions.length) return null;
    const minRow = Math.min(...positions.map((p) => p.row));
    const maxRow = Math.max(...positions.map((p) => p.row));
    const minCol = Math.min(...positions.map((p) => p.col));
    const maxCol = Math.max(...positions.map((p) => p.col));
    const lines: string[] = [];
    for (let row = minRow; row <= maxRow; row += 1) {
      const line: string[] = [];
      for (let col = minCol; col <= maxCol; col += 1) {
        const key = cellKey(row, col);
        line.push(formulaValuesRef.current[key] ?? current.cells[key]?.value ?? '');
      }
      lines.push(line.join('\t'));
    }
    recordPerf('table.copy', { cells: (maxRow - minRow + 1) * (maxCol - minCol + 1) });
    return lines.join('\n');
  }, [current]);

  const handleRenderMetric = useCallback((metric: TableRenderMetric) => {
    recordPerf('table.render', {
      rows: metric.rows,
      cols: metric.cols,
      renderedRows: metric.renderedRows,
      virtualized: metric.virtualized,
    }, metric.durationMs);
  }, []);

  useEffect(() => observeLongTasks(), []);

  const patchCellStyle = useCallback((patch: Partial<CellStyle>) => {
    const keys = Array.from(selectedKeys);
    if (!keys.length) {
      message.info('请先点击选择一个单元格');
      return;
    }
    commit((snap) => {
      const cells = { ...snap.cells };
      keys.forEach((key) => {
        const cell = cells[key] || { value: '', style: {} };
        cells[key] = { ...cell, style: { ...cell.style, ...patch } };
      });
      return { ...snap, cells };
    });
  }, [commit, selectedKeys]);

  const setFieldValue = useCallback((name: string, value: unknown) => {
    commit((snap) => ({ ...snap, data: { ...snap.data, [name]: value } }));
  }, [commit]);

  const applyLayout = useCallback((
    nextLayout: TableLayout,
    nextCells?: Record<string, NormalizedCell>,
  ) => {
    commit((snap) => snapshotWithLayout(snap, nextLayout, nextCells));
  }, [commit]);

  /** 结构变更后把选区修正到合法单元格；命中合并区域时落到合并锚点。 */
  const focusCell = useCallback((nextLayout: TableLayout, row: number, col: number) => {
    const r = Math.max(0, Math.min(nextLayout.rows - 1, row));
    const c = Math.max(0, Math.min(nextLayout.cols - 1, col));
    const merge = (nextLayout.merges || []).find(
      (item) => r >= item.r1 && r <= item.r2 && c >= item.c1 && c <= item.c2,
    );
    const key = merge ? cellKey(merge.r1, merge.c1) : cellKey(r, c);
    setAnchor(key);
    setFocus(key);
  }, []);

  const runStructure = useCallback((
    operation: (
      currentLayout: TableLayout,
      currentCells: Record<string, NormalizedCell>,
    ) => { layout: TableLayout; cells: Record<string, NormalizedCell> },
    preferred?: { row: number; col: number },
  ) => {
    if (!current || !anchorPos) {
      message.info('请先选择单元格');
      return;
    }
    try {
      const result = operation(layout, current.cells);
      applyLayout(result.layout, result.cells);
      focusCell(result.layout, preferred?.row ?? anchorPos.row, preferred?.col ?? anchorPos.col);
    } catch (error) {
      message.error(error instanceof Error ? error.message : '表格结构操作失败');
    }
  }, [current, anchorPos, layout, applyLayout, focusCell]);

  const moveRowBy = (delta: number) => {
    if (!anchorPos) return;
    runStructure(
      (currentLayout, currentCells) =>
        moveRow(currentLayout, currentCells, anchorPos.row, anchorPos.row + delta),
      { row: anchorPos.row + delta, col: anchorPos.col },
    );
  };

  const moveColBy = (delta: number) => {
    if (!anchorPos) return;
    runStructure(
      (currentLayout, currentCells) =>
        moveCol(currentLayout, currentCells, anchorPos.col, anchorPos.col + delta),
      { row: anchorPos.row, col: anchorPos.col + delta },
    );
  };

  const currentCellType: CellType | undefined = anchor ? layout.cellTypes?.[anchor] : undefined;

  const applyCellType = useCallback((type: CellType['type'], options?: string[]) => {
    if (!anchor) {
      message.info('请先选择单元格');
      return;
    }
    const cellTypes: Record<string, CellType> = { ...(layout.cellTypes || {}) };
    if (type === 'text') {
      delete cellTypes[anchor];
    } else if (type === 'select') {
      cellTypes[anchor] = { type, options: options ?? cellTypes[anchor]?.options ?? ['合格', '不合格'] };
    } else {
      cellTypes[anchor] = { type };
    }
    applyLayout(normalizeLayout({ ...layout, cellTypes }));
  }, [anchor, layout, applyLayout]);

  const handleCellTypeChange = (type: CellType['type']) => {
    const options = currentCellType?.options ?? ['合格', '不合格'];
    applyCellType(type, type === 'select' ? options : undefined);
    if (type === 'select') {
      setTypeOptionsText(options.join(','));
      setTypeModalOpen(true);
    }
  };

  const setRowHeight = (value: number | null) => {
    if (!anchorPos) return;
    const heights = [
      ...(layout.rowHeights ?? Array.from({ length: layout.rows }, () => DEFAULT_ROW_HEIGHT_MM)),
    ];
    heights[anchorPos.row] = value ?? DEFAULT_ROW_HEIGHT_MM;
    applyLayout(normalizeLayout({ ...layout, rowHeights: heights }));
  };

  const setColWidth = (value: number | null) => {
    if (!anchorPos) return;
    const widths = [
      ...(layout.colWidths ?? Array.from({ length: layout.cols }, () => DEFAULT_COL_WIDTH)),
    ];
    widths[anchorPos.col] = value ?? DEFAULT_COL_WIDTH;
    applyLayout(normalizeLayout({ ...layout, colWidths: widths }));
  };

  // 初始化：从服务端载入，或提示恢复本地草稿
  useEffect(() => {
    if (!detail || initializedRef.current || history) return;
    initializedRef.current = true;
    const server = snapshotOf(detail);
    baseSnapshotRef.current = server;
    setVersion(detail.document.version);
    const draftRaw = localStorage.getItem(draftKey(id));
    if (draftRaw) {
      try {
        const draft = JSON.parse(draftRaw) as Snapshot & { version?: number };
        if (draft.data && draft.cells && snapshotJson({ data: draft.data, cells: draft.cells }) !== snapshotJson(server)) {
          Modal.confirm({
            title: '发现未保存的编辑内容',
            content: `检测到本机保存的草稿（版本 V${draft.version || detail.document.version}），是否恢复？选择“取消”将使用服务器最新版本。`,
            okText: '恢复草稿',
            cancelText: '使用服务器版本',
            onOk: () => {
              setHistory({ past: [], present: { data: draft.data, cells: draft.cells }, future: [] });
              setVersion(draft.version || detail.document.version);
              setDirty(true);
            },
            onCancel: () => {
              setHistory({ past: [], present: server, future: [] });
              localStorage.removeItem(draftKey(id));
            },
          });
          return;
        }
      } catch {
        localStorage.removeItem(draftKey(id));
      }
    }
    setHistory({ past: [], present: server, future: [] });
  }, [detail, history, id]);

  // 本地草稿持久化（刷新恢复）：防抖写入，避免大表格每次按键序列化阻塞主线程。
  useEffect(() => {
    if (!current) return;
    if (!dirty) {
      localStorage.removeItem(draftKey(id));
      return;
    }
    const timer = window.setTimeout(() => {
      try {
        localStorage.setItem(draftKey(id), JSON.stringify({ ...current, version, savedAt: Date.now() }));
      } catch {
        // 存储配额不足时不阻塞编辑，保存仍以服务端为准。
      }
    }, 800);
    return () => window.clearTimeout(timer);
  }, [current, dirty, id, version]);

  const formulaValues = detail?.formula_results || {};
  formulaValuesRef.current = formulaValues;
  const formulaErrors = detail?.formula_errors || {};

  const openFormulaEditor = () => {
    if (!anchor) return;
    const overrides = (current?.data.__formulas || {}) as Record<string, string>;
    setFormulaText(String(overrides[anchor] || detail?.formulas?.[anchor] || ''));
    setFormulaOpen(true);
  };

  const applyFormula = () => {
    if (!anchor) return;
    const expr = formulaText.trim();
    const existing = ((current?.data.__formulas || {}) as Record<string, string>);
    const next = { ...existing };
    if (expr) next[anchor] = expr;
    else delete next[anchor];
    commit((snap) => ({
      ...snap,
      data: { ...snap.data, __formulas: next },
    }));
    setFormulaOpen(false);
    message.success(expr ? `已设置 ${anchor} 公式，保存后由服务端计算` : `已删除 ${anchor} 公式，保存后恢复手工值`);
  };

  const locateIssue = (issue: ValidationIssue) => {
    const ref = issue.coordinate || issue.field;
    const pos = parseCellKey(ref);
    if (!pos) {
      const field = fields.find((item) => item.name === issue.field);
      if (field) message.info(`请在右侧字段面板定位：${field.label}`);
      return;
    }
    setAnchor(ref);
    setFocus(ref);
    focusCell(layout, pos.row, pos.col);
  };

  const doSave = useCallback(
    async (options?: { status?: string; reason?: string; force?: boolean }) => {
      const snapshot = history?.present;
      if (!snapshot || !detail) return;
      setSaveStatus('saving');
      setSaveError('');
      const saveStarted = typeof performance !== 'undefined' ? performance.now() : Date.now();
      try {
        const result = await documentsApi.save(id, {
          version: options?.force && conflict ? conflict.server_version : version,
          data: snapshot.data,
          cells: snapshot.cells,
          status: options?.status,
          reason: options?.reason,
          change_summary: options?.force ? '冲突后显式覆盖保存' : '在线编辑器保存',
        });
        const saveEnded = typeof performance !== 'undefined' ? performance.now() : Date.now();
        recordPerf('document.save', {
          rows: layout.rows, cols: layout.cols,
          cells: Object.keys(snapshot.cells).length, status: 'success',
        }, saveEnded - saveStarted);
        setVersion(result.document.version);
        setDirty(false);
        localStorage.removeItem(draftKey(id));
        setSaveStatus('saved');
        setConflict(null);
        message.success(result.message || '保存成功');
        queryClient.invalidateQueries({ queryKey: ['documents'] });
        const fresh = await documentsApi.get(id);
        queryClient.setQueryData<DocumentDetail>(['document', id], fresh);
        baseSnapshotRef.current = snapshotOf(fresh);
      } catch (error) {
        const saveEnded = typeof performance !== 'undefined' ? performance.now() : Date.now();
        recordPerf('document.save', { status: 'error' }, saveEnded - saveStarted);
        if (error instanceof ApiException && error.status === 409) {
          const details = (error.details || {}) as ConflictInfo;
          const serverVersion = details.server_version || version;
          const serverSnapshot: Snapshot = {
            data: { ...(details.server_data || {}) },
            cells: normalizeCells(details.server_cells),
          };
          const base = baseSnapshotRef.current;
          // 有限重试：仅当双方修改字段不重叠时自动三方合并一次；
          // 冲突字段绝不静默覆盖，必须由用户选择。
          if (base && !options?.force) {
            const merge = mergeSnapshots(base, snapshot, serverSnapshot);
            if (merge.conflicts.length === 0) {
              try {
                const retried = await documentsApi.save(id, {
                  version: serverVersion,
                  data: merge.merged.data,
                  cells: merge.merged.cells,
                  status: options?.status,
                  reason: options?.reason || '冲突自动合并',
                  change_summary: '三方合并保存（仅非冲突字段）',
                });
                const mergedSnapshot: Snapshot = {
                  data: merge.merged.data,
                  cells: normalizeCells(merge.merged.cells as Record<string, CellValue>),
                };
                setHistory({ past: [], present: mergedSnapshot, future: [] });
                setVersion(retried.document.version);
                setDirty(false);
                localStorage.removeItem(draftKey(id));
                setSaveStatus('saved');
                setConflict(null);
                message.success('已合并他人修改并保存');
                queryClient.invalidateQueries({ queryKey: ['documents'] });
                const fresh = await documentsApi.get(id);
                queryClient.setQueryData<DocumentDetail>(['document', id], fresh);
                baseSnapshotRef.current = snapshotOf(fresh);
                return;
              } catch (retryError) {
                if (!(retryError instanceof ApiException && retryError.status === 409)) {
                  setSaveError(getErrorMessage(retryError));
                  setSaveStatus('error');
                  message.error(getErrorMessage(retryError));
                  return;
                }
                const retryDetails = (retryError.details || {}) as ConflictInfo;
                setConflict({
                  ...retryDetails,
                  server_version: retryDetails.server_version || serverVersion,
                  conflicts: merge.conflicts,
                  merged: merge.merged,
                });
                setSaveStatus('conflict');
                message.error('自动合并后再次冲突，请手动处理');
                return;
              }
            }
            setConflict({
              ...details,
              server_version: serverVersion,
              conflicts: merge.conflicts,
              merged: merge.merged,
            });
          } else {
            setConflict({ ...details, server_version: serverVersion });
          }
          setSaveStatus('conflict');
          message.error('保存冲突：资料已被其他用户修改');
        } else {
          setSaveError(getErrorMessage(error));
          setSaveStatus('error');
          message.error(getErrorMessage(error));
        }
      }
    },
    [detail, history, id, version, conflict, queryClient, layout.rows, layout.cols],
  );
  saveFnRef.current = doSave;

  // 防抖自动保存
  useEffect(() => {
    if (!dirty || saveStatus === 'saving' || saveStatus === 'conflict') return;
    const timer = window.setTimeout(() => void saveFnRef.current(), Math.max(1, prefs.autosaveSeconds) * 1000);
    return () => window.clearTimeout(timer);
  }, [current, dirty, saveStatus, prefs.autosaveSeconds]);

  const reloadFromServer = async () => {
    const result = await refetch();
    if (!result.data) return;
    const snapshot = snapshotOf(result.data);
    baseSnapshotRef.current = snapshot;
    setHistory({ past: [], present: snapshot, future: [] });
    setVersion(result.data.document.version);
    setDirty(false);
    localStorage.removeItem(draftKey(id));
    setConflict(null);
    setSaveStatus('saved');
    setIssues([]);
    message.success('已重新加载服务器版本');
  };

  /** 合并保存：保留服务端已修改字段，只提交本地未冲突修改。 */
  const saveMergedConflict = async () => {
    if (!conflict?.merged) return;
    setSaveStatus('saving');
    try {
      const result = await documentsApi.save(id, {
        version: conflict.server_version,
        data: conflict.merged.data,
        cells: conflict.merged.cells,
        reason: '冲突后合并保存',
        change_summary: '保留他人修改并合并本地非冲突修改',
      });
      const mergedSnapshot: Snapshot = {
        data: conflict.merged.data,
        cells: normalizeCells(conflict.merged.cells as Record<string, CellValue>),
      };
      setHistory({ past: [], present: mergedSnapshot, future: [] });
      setVersion(result.document.version);
      setDirty(false);
      localStorage.removeItem(draftKey(id));
      setConflict(null);
      setSaveStatus('saved');
      message.success('已合并保存');
      queryClient.invalidateQueries({ queryKey: ['documents'] });
      const fresh = await documentsApi.get(id);
      queryClient.setQueryData<DocumentDetail>(['document', id], fresh);
      baseSnapshotRef.current = snapshotOf(fresh);
    } catch (error) {
      if (error instanceof ApiException && error.status === 409) {
        const details = (error.details || {}) as ConflictInfo;
        setConflict({ ...details, server_version: details.server_version || conflict.server_version });
        setSaveStatus('conflict');
        message.error('服务器版本再次变化，请重新处理冲突');
      } else {
        setSaveError(getErrorMessage(error));
        setSaveStatus('error');
        message.error(getErrorMessage(error));
      }
    }
  };

  // 快捷键：Ctrl+S 保存，Ctrl+Z / Ctrl+Shift+Z 撤销重做
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey)) return;
      const key = event.key.toLowerCase();
      if (key === 's') {
        event.preventDefault();
        void saveFnRef.current();
      } else if (key === 'z') {
        event.preventDefault();
        setHistory((prev) => {
          if (!prev) return prev;
          if (event.shiftKey) {
            if (!prev.future.length) return prev;
            const next = prev.future[prev.future.length - 1];
            return { past: [...prev.past, prev.present], present: next, future: prev.future.slice(0, -1) };
          }
          if (!prev.past.length) return prev;
          const previous = prev.past[prev.past.length - 1];
          return { past: prev.past.slice(0, -1), present: previous, future: [prev.present, ...prev.future] };
        });
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const undo = () =>
    setHistory((prev) => {
      if (!prev?.past.length) return prev;
      return {
        past: prev.past.slice(0, -1),
        present: prev.past[prev.past.length - 1],
        future: [prev.present, ...prev.future],
      };
    });
  const redo = () =>
    setHistory((prev) => {
      if (!prev?.future.length) return prev;
      return {
        past: [...prev.past, prev.present],
        present: prev.future[0],
        future: prev.future.slice(1),
      };
    });

  const localIssues = useMemo(() => {
    if (!current) return [];
    return fields
      .filter((field) => field.required)
      .filter((field) => {
        const value = current.data[field.name];
        return value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length);
      })
      .map((field) => ({ field: field.name, message: `必填字段「${field.label}」未填写`, severity: 'error' as const }));
  }, [current, fields]);
  const allIssues = useMemo(() => {
    const merged = new Map<string, ValidationIssue>();
    [...localIssues, ...issues].forEach((issue) => merged.set(issue.field, issue));
    return Array.from(merged.values());
  }, [localIssues, issues]);
  const invalidKeys = useMemo(
    () => new Set(allIssues.map((issue) => issue.field).filter((field) => parseCellKey(field))),
    [allIssues],
  );

  const validateMutation = useMutation({
    mutationFn: () => documentsApi.validate(id),
    onSuccess: (result) => {
      setIssues(result.issues);
      message[result.valid ? 'success' : 'warning'](
        result.valid ? '校验通过，所有必填项与规则均满足' : `发现 ${result.issues.length} 项问题`,
      );
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const doExport = async (type: 'pdf' | 'xlsx', preview = false) => {
    try {
      const job = await exportsApi.create(id, type);
      if (job.status !== 'done') {
        message.warning('导出任务尚未完成，请稍后在版本历史页面刷新后重试');
        return;
      }
      const { blob, fileName } = await exportsApi.download(job.id);
      if (preview && type === 'pdf') {
        if (pdfUrl) URL.revokeObjectURL(pdfUrl);
        setPdfUrl(URL.createObjectURL(blob));
      } else {
        downloadBlob(blob, fileName);
        message.success(`${type.toUpperCase()} 文件已下载`);
      }
    } catch (error) {
      message.error(getErrorMessage(error));
    }
  };

  const doPrint = () => {
    const cleanup = applyPrintConfig(detail?.template.print_config, layout);
    window.print();
    window.setTimeout(cleanup, 1000);
  };

  const completeDocument = async () => {
    const validation = await validateMutation.mutateAsync();
    if (!validation.valid || localIssues.length) {
      message.error('请先修正校验问题后再标记完成');
      return;
    }
    const target = detail?.document.status === 'completed' ? 'editing' : 'completed';
    await doSave({ status: target, reason: target === 'completed' ? '编辑完成后标记完成' : '重新打开编辑' });
    refetch();
  };

  const mergeSelection = () => {
    if (!range || (range.r1 === range.r2 && range.c1 === range.c2)) {
      message.info('请按住 Shift 选择多个单元格后再合并');
      return;
    }
    try {
      const { merges: nextMerges } = mergeCells(layout, range);
      const nextLayout = normalizeLayout({ ...layout, merges: nextMerges });
      applyLayout(nextLayout);
      focusCell(nextLayout, range.r1, range.c1);
      message.success('已合并所选单元格');
    } catch (error) {
      message.error(error instanceof Error ? error.message : '合并单元格失败');
    }
  };

  const unmergeSelection = () => {
    if (!anchor || !anchorPos) return;
    const { merges: nextMerges } = splitMerge(layout, anchor);
    if (nextMerges.length === (layout.merges || []).length) {
      message.info('当前单元格不在合并区域内');
      return;
    }
    const nextLayout = normalizeLayout({ ...layout, merges: nextMerges });
    applyLayout(nextLayout);
    focusCell(nextLayout, anchorPos.row, anchorPos.col);
    message.success('已取消合并');
  };

  const categoryTree: DataNode[] = (categories || []).map((category: Category) => ({
    key: category.id,
    title: `${category.name}（${category.document_count}）`,
    children: (category.children || []).map((child) => ({
      key: child.id,
      title: `${child.name}（${child.document_count}）`,
    })),
  }));

  if (isLoading) return <LoadingState />;
  if (isError || !detail || !history || !current) {
    return <ErrorState message="资料详情加载失败" onRetry={() => { initializedRef.current = false; setHistory(null); void refetch(); }} />;
  }

  const doc = detail.document;
  const readonly = doc.status === 'archived' || doc.status === 'completed';

  return (
    <>
      <PageHeader
        title={doc.title}
        subtitle={
          <Space size={8} wrap>
            <StatusTag status={doc.status} />
            <Text type="secondary">版本 V{doc.version} · 模板 {detail.template.template_name} V{detail.template.version}</Text>
          </Space>
        }
        backTo={`/projects/${doc.project_id}`}
        extra={
          <Space wrap>
            <Button size="small" icon={<CopyOutlined />} onClick={() => setCopyOpen(true)}>复制</Button>
            <Button size="small" icon={<PaperClipOutlined />} onClick={() => navigate(`/documents/${id}/attachments`)}>附件</Button>
            <Button size="small" onClick={() => navigate(`/documents/${id}/versions`)}>版本历史</Button>
            <Button size="small" icon={<LinkOutlined />} onClick={() => navigate(`/documents/${id}/relations`)}>关联资料</Button>
            <Button size="small" onClick={() => navigate(`/documents/${id}/approvals`)}>审核记录</Button>
          </Space>
        }
      />

      <Modal open={aiOpen} width={760} title="AI 填写建议（人工审核）" onCancel={() => setAiOpen(false)} footer={null}>
        <Alert type="warning" showIcon style={{ marginBottom: 12 }}
          message="AI 不会直接修改正式资料；所有建议必须人工确认，采纳后按当前版本写入并记录来源。"
          description={dirty ? '当前有未保存修改：采纳会以服务器最新版本为准，建议先保存。' : undefined} />
        <List
          size="small"
          dataSource={aiSuggestions}
          locale={{ emptyText: '暂无建议，点击“生成建议”创建待审核项' }}
          renderItem={(item) => (
            <AiSuggestionItem
              key={item.id} item={item}
              busy={acceptAi.isPending || rejectAi.isPending}
              onAccept={(value, reason) => acceptAi.mutate({ sid: item.id, value, reason })}
              onReject={(reason) => rejectAi.mutate({ sid: item.id, reason })}
            />
          )}
        />
      </Modal>

      <Modal open={aiCheckOpen} width={720} title="资料智能检查（只读）" onCancel={() => setAiCheckOpen(false)} footer={null}>
        <Alert type={aiCheck?.ok ? 'success' : 'warning'} showIcon style={{ marginBottom: 12 }}
          message={aiCheck?.ok ? '未发现阻断性问题' : `发现 ${aiCheck?.counts.error || 0} 项错误、${aiCheck?.counts.warning || 0} 项警告`}
          description="检查基于模板字段与确定性规则，不修改资料，也不替代规范审查。" />
        <List
          size="small"
          dataSource={aiCheck?.issues || []}
          locale={{ emptyText: '暂无问题' }}
          renderItem={(issue) => (
            <List.Item>
              <List.Item.Meta
                title={<Space><Tag color={issue.severity === 'error' ? 'red' : 'gold'}>{issue.code}</Tag>{issue.label || issue.field}</Space>}
                description={issue.message}
              />
            </List.Item>
          )}
        />
      </Modal>

      <div className="editor-page">
        <div className="editor-topbar">
          <div className="editor-title">
            {doc.title}
            <small>工程 {String(detail.project_info.name || '—')} · 最后更新 {formatDate(doc.updated_at, true)}</small>
          </div>
          <SaveStatusView status={saveStatus} message={saveError} dirty={dirty} onRetry={() => void doSave()} />
          <Tooltip title={`快捷键 Ctrl+S，自动保存间隔 ${prefs.autosaveSeconds} 秒`}>
            <Button type="primary" icon={<SaveOutlined />} disabled={readonly} loading={saveStatus === 'saving'} onClick={() => void doSave()}>
              保存
            </Button>
          </Tooltip>
          <Button icon={<UndoOutlined />} disabled={!history.past.length} onClick={undo}>撤销</Button>
          <Button icon={<RedoOutlined />} disabled={!history.future.length} onClick={redo}>重做</Button>
          <Button icon={<ReloadOutlined />} loading={validateMutation.isPending} onClick={() => validateMutation.mutate()}>校验</Button>
          <Button icon={<FunctionOutlined />} disabled={!anchor || readonly} onClick={openFormulaEditor}>公式</Button>
          <Button disabled={readonly} loading={aiMutation.isPending} onClick={() => aiMutation.mutate()}>AI 建议</Button>
          <Button loading={aiCheckMutation.isPending} onClick={() => aiCheckMutation.mutate()}>智能检查</Button>
          <Button onClick={() => { if (dirty) void doSave(); navigate(`/documents/${id}/migrate`); }}>模板迁移</Button>
          <Button icon={<FileTextOutlined />} onClick={async () => { if (dirty) await doSave(); navigate(`/documents/${id}/preview`); }}>预览</Button>
          <Button icon={<ReloadOutlined />} loading={validateMutation.isPending} onClick={() => void doExport('pdf', true)}>PDF 预览</Button>
          <Button icon={<DownOutlined />} onClick={() => void doExport('xlsx')}>导出 Excel</Button>
          <Button icon={<PrinterOutlined />} onClick={doPrint}>打印</Button>
          {doc.status === 'completed' ? (
            <Popconfirm title="重新编辑" description="将资料状态改为编制中，确认继续？" onConfirm={() => void completeDocument()}>
              <Button>重新编辑</Button>
            </Popconfirm>
          ) : (
            <Button type="primary" ghost onClick={() => void completeDocument()}>标记完成</Button>
          )}
          <Button onClick={() => setMoveOpen(true)} disabled={readonly}>移动</Button>
        </div>

        <div className="editor-toolbar-row">
          <Text type="secondary" style={{ fontSize: 12, minWidth: 70 }}>{anchor || '未选择'}</Text>
          <Tooltip title="加粗"><Button size="small" type={current.cells[anchor || '']?.style?.bold ? 'primary' : 'default'} icon={<BoldOutlined />} disabled={!anchor} onClick={() => patchCellStyle({ bold: !current.cells[anchor || '']?.style?.bold })} /></Tooltip>
          <Tooltip title="斜体"><Button size="small" type={current.cells[anchor || '']?.style?.italic ? 'primary' : 'default'} icon={<ItalicOutlined />} disabled={!anchor} onClick={() => patchCellStyle({ italic: !current.cells[anchor || '']?.style?.italic })} /></Tooltip>
          <Tooltip title="下划线"><Button size="small" type={current.cells[anchor || '']?.style?.underline ? 'primary' : 'default'} icon={<UnderlineOutlined />} disabled={!anchor} onClick={() => patchCellStyle({ underline: !current.cells[anchor || '']?.style?.underline })} /></Tooltip>
          <Select
            size="small"
            style={{ width: 92 }}
            placeholder="字号"
            value={current.cells[anchor || '']?.style?.fontSize || undefined}
            disabled={!anchor}
            onChange={(fontSize: number) => patchCellStyle({ fontSize })}
            options={[9, 10, 11, 12, 14, 16, 18].map((v) => ({ value: v, label: `${v} pt` }))}
          />
          <Select
            size="small"
            style={{ width: 92 }}
            placeholder="对齐"
            value={current.cells[anchor || '']?.style?.align || undefined}
            disabled={!anchor}
            onChange={(align: CellStyle['align']) => patchCellStyle({ align })}
            options={[
              { value: 'left', label: '左对齐' },
              { value: 'center', label: '居中' },
              { value: 'right', label: '右对齐' },
            ]}
          />
          <Tooltip title="边框"><Button size="small" type={current.cells[anchor || '']?.style?.border ? 'primary' : 'default'} icon={<BorderOuterOutlined />} disabled={!anchor} onClick={() => patchCellStyle({ border: !current.cells[anchor || '']?.style?.border })} /></Tooltip>
          <label style={{ fontSize: 12 }}>
            背景
            <input
              type="color"
              disabled={!anchor}
              style={{ width: 28, height: 24, marginLeft: 4, verticalAlign: 'middle' }}
              value={current.cells[anchor || '']?.style?.background || '#ffffff'}
              onChange={(e) => patchCellStyle({ background: e.target.value })}
            />
          </label>
          <Divider type="vertical" style={{ margin: '0 2px' }} />
          <Button
            size="small"
            disabled={!anchorPos || readonly}
            onClick={() => runStructure((l, c) => insertRow(l, c, anchorPos?.row ?? 0))}
          >
            插入行
          </Button>
          <Button
            size="small"
            disabled={!anchorPos || readonly}
            onClick={() => runStructure((l, c) => deleteRow(l, c, anchorPos?.row ?? 0))}
          >
            删除行
          </Button>
          <Button
            size="small"
            disabled={!anchorPos || readonly}
            onClick={() => runStructure((l, c) => insertCol(l, c, anchorPos?.col ?? 0))}
          >
            插入列
          </Button>
          <Button
            size="small"
            disabled={!anchorPos || readonly}
            onClick={() => runStructure((l, c) => deleteCol(l, c, anchorPos?.col ?? 0))}
          >
            删除列
          </Button>
          <Button size="small" disabled={!anchorPos || readonly || anchorPos.row <= 0} onClick={() => moveRowBy(-1)}>上移行</Button>
          <Button size="small" disabled={!anchorPos || readonly || anchorPos.row >= layout.rows - 1} onClick={() => moveRowBy(1)}>下移行</Button>
          <Button size="small" disabled={!anchorPos || readonly || anchorPos.col <= 0} onClick={() => moveColBy(-1)}>左移列</Button>
          <Button size="small" disabled={!anchorPos || readonly || anchorPos.col >= layout.cols - 1} onClick={() => moveColBy(1)}>右移列</Button>
          <Divider type="vertical" style={{ margin: '0 2px' }} />
          <label style={{ fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 4 }}>
            行高(mm)
            <InputNumber
              size="small"
              min={5}
              max={80}
              step={1}
              style={{ width: 74 }}
              disabled={!anchorPos || readonly}
              value={anchorPos ? layout.rowHeights?.[anchorPos.row] ?? DEFAULT_ROW_HEIGHT_MM : undefined}
              onChange={setRowHeight}
            />
          </label>
          <label style={{ fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 4 }}>
            列宽权重
            <InputNumber
              size="small"
              min={20}
              max={300}
              step={5}
              style={{ width: 74 }}
              disabled={!anchorPos || readonly}
              value={anchorPos ? layout.colWidths?.[anchorPos.col] ?? DEFAULT_COL_WIDTH : undefined}
              onChange={setColWidth}
            />
          </label>
          <Select
            size="small"
            style={{ width: 108 }}
            placeholder="单元格类型"
            value={anchor ? currentCellType?.type || 'text' : undefined}
            disabled={!anchor || readonly}
            onChange={handleCellTypeChange}
            options={[
              { value: 'text', label: '文本' },
              { value: 'date', label: '日期' },
              { value: 'number', label: '数值' },
              { value: 'signature', label: '签名' },
              { value: 'select', label: '选择项' },
            ]}
          />
          <Button
            size="small"
            disabled={!anchor || readonly || currentCellType?.type !== 'select'}
            onClick={() => {
              setTypeOptionsText((currentCellType?.options ?? ['合格', '不合格']).join(','));
              setTypeModalOpen(true);
            }}
          >
            选项
          </Button>
          <Divider type="vertical" style={{ margin: '0 2px' }} />
          <Button size="small" disabled={!anchor || readonly} onClick={mergeSelection}>合并单元格</Button>
          <Button size="small" disabled={!anchor || readonly} onClick={unmergeSelection}>取消合并</Button>
          <Text type="secondary" style={{ fontSize: 11 }}>Shift 点击可选择区域</Text>
        </div>

        <div className="editor-body">
          <aside className="editor-panel">
            <div className="editor-panel-head">
              <span>资料目录</span>
              <Tooltip title="在项目资料页新建资料"><Button size="small" type="text" icon={<PlusOutlined />} onClick={() => navigate(`/projects/${doc.project_id}/categories`)} /></Tooltip>
            </div>
            <div className="editor-panel-body">
              <Tree
                treeData={categoryTree}
                blockNode
                defaultExpandAll
                selectedKeys={selectedCategory ? [selectedCategory] : []}
                onSelect={(keys) => setSelectedCategory(String(keys[0] || ''))}
              />
              <Divider style={{ margin: '12px 0' }} />
              <Text type="secondary" style={{ fontSize: 12 }}>{selectedCategory ? '当前目录资料' : '选择一个目录查看资料'}</Text>
              {selectedCategory && (
                <List
                  size="small"
                  style={{ marginTop: 8 }}
                  dataSource={categoryDocs?.items || []}
                  locale={{ emptyText: '该目录暂无资料' }}
                  renderItem={(item) => (
                    <List.Item>
                      <Button
                        type="link"
                        size="small"
                        style={{ padding: 0, textAlign: 'left' }}
                        onClick={() => navigate(`/documents/${item.id}/edit`)}
                      >
                        {item.title}
                      </Button>
                    </List.Item>
                  )}
                />
              )}
            </div>
          </aside>

          <main className="editor-center">
            <div className="editor-sheet-wrap">
              <SheetTable
                layout={layout}
                cells={current.cells}
                merges={merges}
                editable={!readonly}
                selectedKeys={selectedKeys}
                invalidKeys={invalidKeys}
                activeKey={activeKey}
                formulaValues={formulaValues}
                formulaErrors={formulaErrors}
                onSelect={(key, shift) => {
                  if (shift) setFocus(key);
                  else { setAnchor(key); setFocus(key); }
                }}
                onChange={setCellValue}
                onNavigate={(key) => { setAnchor(key); setFocus(key); }}
                onPasteRange={pasteRange}
                onCopyRange={copyRange}
                onRenderMetric={handleRenderMetric}
                virtualize={noVirtual ? false : undefined}
              />
            </div>
            {allIssues.length > 0 && (
              <Alert
                type="warning"
                showIcon
                message={`发现 ${allIssues.length} 项校验提示`}
                description={
                  <div className="issue-list">
                    {allIssues.map((issue, index) => (
                      <button type="button" className={`issue-item ${issue.severity}`} key={`${issue.field}-${index}`} onClick={() => locateIssue(issue)}>
                        {issue.coordinate || issue.field}：{issue.message}
                      </button>
                    ))}
                  </div>
                }
              />
            )}
          </main>

          <aside className="editor-panel right-panel">
            <div className="editor-panel-head">
              <span>工程信息与字段</span>
              <Tag>{fields.length} 个字段</Tag>
            </div>
            <Tabs
              size="small"
              items={[
                {
                  key: 'fields',
                  label: '字段填写',
                  children: (
                    <div className="editor-panel-body">
                      {readonly ? (
                        <Alert type="info" showIcon message="当前资料为只读状态，无法修改内容" />
                      ) : null}
                      <FieldPanel
                        fields={fields}
                        data={current.data}
                        computed={detail.computed || {}}
                        issues={allIssues}
                        disabled={readonly}
                        showTips={prefs.showFieldTips}
                        onChange={setFieldValue}
                      />
                    </div>
                  ),
                },
                {
                  key: 'info',
                  label: '工程信息',
                  children: (
                    <div className="editor-panel-body">
                      <Descriptions column={1} size="small" bordered>
                        {Object.entries(detail.project_info || {}).filter(([, v]) => typeof v !== 'object').map(([key, value]) => (
                          <Descriptions.Item key={key} label={key}>{String(value ?? '—')}</Descriptions.Item>
                        ))}
                      </Descriptions>
                    </div>
                  ),
                },
                {
                  key: 'issues',
                  label: `校验 (${allIssues.length})`,
                  children: (
                    <div className="editor-panel-body">
                      {allIssues.length === 0 ? (
                        <EmptyState description="暂无校验问题" />
                      ) : (
                        <div className="issue-list">
                          {allIssues.map((issue, index) => (
                            <button type="button" className={`issue-item ${issue.severity}`} key={`${issue.field}-${index}`} onClick={() => locateIssue(issue)}>
                              <strong>{issue.coordinate || issue.field}</strong>：{issue.message}
                              {issue.actual_value !== null && issue.actual_value !== undefined && (
                                <span className="issue-actual">（实际：{issue.actual_value}）</span>
                              )}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  ),
                },
              ]}
            />
          </aside>
        </div>
      </div>

      <PrintSheet
        title={doc.title}
        projectInfo={detail.project_info || {}}
        fields={fields}
        data={current.data}
        computed={detail.computed || {}}
        layout={layout}
        cells={current.cells}
        merges={merges}
        printConfig={detail.template.print_config}
        formulaValues={formulaValues}
        formulaErrors={formulaErrors}
      />

      <Modal
        title={`单元格公式 ${anchor || ''}`}
        open={formulaOpen}
        onCancel={() => setFormulaOpen(false)}
        onOk={applyFormula}
        okText="应用公式"
        destroyOnHidden
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message="支持 + - * / 括号、SUM/COUNT/MIN/MAX/AVERAGE/ROUND，禁止脚本或函数调用；保存后由服务端校验并计算。"
        />
        <Input.TextArea
          rows={3}
          value={formulaText}
          onChange={(e) => setFormulaText(e.target.value)}
          placeholder="例如：=SUM(B2:B10) 或 =ROUND(C2*D2,2)"
          style={{ fontFamily: 'monospace' }}
        />
        <div style={{ marginTop: 8, fontSize: 12, color: '#666' }}>
          清空后保存可删除该单元格公式；公式单元格在表格中只读显示计算结果。
        </div>
      </Modal>

      <Modal
        title="保存冲突"
        open={Boolean(conflict)}
        onCancel={() => setConflict(null)}
        footer={[
          <Button key="reload" icon={<ReloadOutlined />} onClick={() => void reloadFromServer()}>重新加载服务器版本</Button>,
          ...(conflict?.merged ? [
            <Button key="merge" type="primary" onClick={() => void saveMergedConflict()}>
              合并保存（保留他人修改）
            </Button>,
          ] : []),
          <Button
            key="overwrite"
            danger
            onClick={() => {
              Modal.confirm({
                title: '确认强制覆盖？',
                content: '这会用本地内容覆盖服务器最新版本，其他用户的修改将丢失。仅在确认对方修改不需要保留时使用。',
                okText: '确认覆盖',
                okButtonProps: { danger: true },
                cancelText: '取消',
                onOk: () => { setConflict(null); void doSave({ force: true, reason: '冲突后显式强制覆盖' }); },
              });
            }}
          >
            强制覆盖服务器版本
          </Button>,
        ]}
        width={640}
      >
        <Alert
          type="error"
          showIcon
          message={`服务器当前版本为 V${conflict?.server_version || '?'}，本地基于 V${version} 修改`}
          description="系统只会自动合并双方未同时修改的字段。存在冲突字段时必须选择：重新加载服务器版本、合并保存（保留他人修改），或显式强制覆盖。"
        />
        {conflict?.conflicts && conflict.conflicts.length > 0 && (
          <Alert
            style={{ marginTop: 12 }}
            type="warning"
            showIcon
            message={`检测到 ${conflict.conflicts.length} 个冲突字段`}
            description={conflict.conflicts.slice(0, 20).join('、')}
          />
        )}
        {conflict?.server_data && (
          <div style={{ marginTop: 12 }}>
            <Text type="secondary">服务器数据摘要：</Text>
            <pre style={{ maxHeight: 200, overflow: 'auto', background: '#f5f7f9', padding: 10, fontSize: 12 }}>
              {JSON.stringify(conflict.server_data, null, 2)}
            </pre>
          </div>
        )}
      </Modal>

      <Modal
        title="PDF 预览（后端生成）"
        open={Boolean(pdfUrl)}
        onCancel={() => { if (pdfUrl) URL.revokeObjectURL(pdfUrl); setPdfUrl(undefined); }}
        footer={null}
        width={900}
        destroyOnHidden
      >
        {pdfUrl && <iframe className="pdf-frame" src={pdfUrl} title="PDF 预览" />}
      </Modal>

      <Modal
        title="选择项设置"
        open={typeModalOpen}
        onCancel={() => setTypeModalOpen(false)}
        okText="保存"
        cancelText="取消"
        onOk={() => {
          const options = typeOptionsText.split(/[,，]/).map((item) => item.trim()).filter(Boolean);
          if (!options.length) {
            message.error('请至少填写一个选项');
            return;
          }
          applyCellType('select', options);
          setTypeModalOpen(false);
        }}
      >
        <Text type="secondary">使用英文或中文逗号分隔多个选项，例如：合格,不合格</Text>
        <Input
          style={{ marginTop: 8 }}
          value={typeOptionsText}
          placeholder="合格,不合格"
          onChange={(event) => setTypeOptionsText(event.target.value)}
        />
      </Modal>

      <CopyDocumentModal
        documentId={id}
        open={copyOpen}
        onClose={() => setCopyOpen(false)}
        onDone={(newDoc) => navigate(`/documents/${newDoc.id}/edit`)}
      />
      <MoveDocumentModal
        documentId={id}
        currentCategoryId={doc.category_id}
        open={moveOpen}
        onClose={() => setMoveOpen(false)}
        onDone={() => refetch()}
      />
    </>
  );
}
