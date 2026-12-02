import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Form, Input, InputNumber, Modal, Select, Tree, Typography, message } from 'antd';
import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  DeleteOutlined,
  EditOutlined,
  PlusOutlined,
} from '@ant-design/icons';
import { useParams } from 'react-router-dom';
import type { DataNode } from 'antd/es/tree';
import { structuresApi } from '../api/documents';
import { getErrorMessage } from '../api/client';
import { ErrorState, LoadingState, PageHeader, ProjectTabs } from '../components';
import { confirmDanger } from '../components/ui';
import { flattenTree, structureOptions } from '../utils/format';
import type { StructureNode, StructureNodeInput } from '../types/api';

const { Text } = Typography;

// 与后端 STRUCTURE_NODE_TYPES 对齐；保留 legacy 值（subpart/batch/other）仅用于渲染历史节点。
const NODE_TYPES = [
  { value: 'unit', label: '单位工程' },
  { value: 'branch', label: '分部工程' },
  { value: 'subbranch', label: '子分部工程' },
  { value: 'subitem', label: '分项工程' },
  { value: 'inspection', label: '检验批' },
  { value: 'building', label: '楼栋' },
  { value: 'floor', label: '楼层' },
  { value: 'zone', label: '施工区域' },
  { value: 'part', label: '施工部位' },
  { value: 'other', label: '其他' },
];

const LEGACY_NODE_TYPES: Record<string, string> = {
  subpart: '分项工程（旧）',
  batch: '检验批（旧）',
};

const nodeTypeLabel = (value: string) =>
  NODE_TYPES.find((t) => t.value === value)?.label || LEGACY_NODE_TYPES[value] || value;

type StructureFormValues = Omit<StructureNodeInput, 'attributes'> & { attributes_text?: string };

export function StructurePage() {
  const { id = '' } = useParams();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<StructureNode | 'new' | null>(null);
  const [form] = Form.useForm<StructureFormValues>();

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['structure', id],
    queryFn: () => structuresApi.list(id),
  });
  const nodes = data || [];
  const flat = useMemo(() => flattenTree(nodes), [nodes]);

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['structure', id] });
  const create = useMutation({
    mutationFn: (payload: StructureNodeInput) => structuresApi.create(id, payload),
    onSuccess: () => { message.success('节点已创建'); invalidate(); setEditing(null); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const update = useMutation({
    mutationFn: ({ nodeId, payload }: { nodeId: string; payload: StructureNodeInput }) =>
      structuresApi.update(nodeId, payload),
    onSuccess: () => { message.success('节点已更新'); invalidate(); setEditing(null); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (nodeId: string) => structuresApi.remove(nodeId),
    onSuccess: () => { message.success('节点已删除'); invalidate(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const reorder = useMutation({
    mutationFn: (nodeIds: string[]) => structuresApi.reorder(id, nodeIds),
    onSuccess: () => invalidate(),
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const openForm = (node?: StructureNode, parentId?: string) => {
    form.resetFields();
    form.setFieldsValue(
      node
        ? { name: node.name, code: node.code, node_type: node.node_type, parent_id: node.parent_id, sort_order: node.sort_order, remark: node.remark, attributes_text: JSON.stringify(node.attributes || {}, null, 2) }
        : { parent_id: parentId || null, node_type: 'unit', sort_order: 0, attributes_text: '{}' },
    );
    setEditing(node || 'new');
  };

  const submit = async () => {
    const { attributes_text, ...values } = await form.validateFields();
    let attributes: Record<string, unknown> = {};
    if (attributes_text && attributes_text.trim()) {
      try {
        const parsed = JSON.parse(attributes_text);
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          message.error('扩展属性必须是 JSON 对象');
          return;
        }
        attributes = parsed as Record<string, unknown>;
      } catch {
        message.error('扩展属性不是合法 JSON');
        return;
      }
    }
    const payload: StructureNodeInput = {
      ...values,
      parent_id: values.parent_id || null,
      attributes,
    };
    if (editing && editing !== 'new') update.mutate({ nodeId: editing.id, payload });
    else create.mutate(payload);
  };

  const move = (node: StructureNode, direction: -1 | 1) => {
    const siblings = node.parent_id
      ? (flat.find((n) => n.id === node.parent_id)?.children || [])
      : nodes;
    const ids = siblings.map((n) => n.id);
    const index = ids.indexOf(node.id);
    const target = index + direction;
    if (target < 0 || target >= ids.length) return;
    [ids[index], ids[target]] = [ids[target], ids[index]];
    reorder.mutate(ids);
  };

  const renderNode = (node: StructureNode): DataNode => ({
    key: node.id,
    title: (
      <span className="tree-node-row tree-node-title">
        <span>{node.name}</span>
        <Text type="secondary" style={{ fontSize: 12 }}>
          {nodeTypeLabel(node.node_type)} · {node.document_count} 份资料
        </Text>
        <span className="tree-node-actions">
          <Button type="link" size="small" icon={<PlusOutlined />} onClick={(e) => { e.stopPropagation(); openForm(undefined, node.id); }} title="新增子节点" />
          <Button type="link" size="small" icon={<ArrowUpOutlined />} onClick={(e) => { e.stopPropagation(); move(node, -1); }} title="上移" />
          <Button type="link" size="small" icon={<ArrowDownOutlined />} onClick={(e) => { e.stopPropagation(); move(node, 1); }} title="下移" />
          <Button type="link" size="small" icon={<EditOutlined />} onClick={(e) => { e.stopPropagation(); openForm(node); }} title="编辑" />
          <Button type="link" size="small" danger icon={<DeleteOutlined />}
            onClick={async (e) => {
              e.stopPropagation();
              if (await confirmDanger('删除结构节点', `确认删除「${node.name}」？节点下存在资料时将无法删除。`)) remove.mutate(node.id);
            }}
            title="删除"
          />
        </span>
      </span>
    ),
    children: (node.children || []).map(renderNode),
  });
  const treeData: DataNode[] = nodes.map(renderNode);
  return (
    <>
      <PageHeader
        title="工程结构管理"
        subtitle="按单位工程、分部工程等层级组织资料，支持排序与层级调整"
        backTo={`/projects/${id}`}
        extra={<Button type="primary" icon={<PlusOutlined />} onClick={() => openForm()}>新建节点</Button>}
      />
      <ProjectTabs active="structure" />
      {isLoading ? (
        <LoadingState />
      ) : isError ? (
        <ErrorState message="工程结构加载失败" onRetry={() => refetch()} />
      ) : (
        <div style={{ background: '#fff', borderRadius: 10, border: '1px solid var(--border)', padding: 20 }}>
          {nodes.length === 0 ? (
            <div style={{ textAlign: 'center', padding: 40 }}>
              <Text type="secondary">尚未建立工程结构，点击右上角「新建节点」开始</Text>
            </div>
          ) : (
            <Tree treeData={treeData} blockNode defaultExpandAll />
          )}
        </div>
      )}

      <Modal
        title={editing && editing !== 'new' ? '编辑结构节点' : '新建结构节点'}
        open={Boolean(editing)}
        onCancel={() => setEditing(null)}
        onOk={submit}
        confirmLoading={create.isPending || update.isPending}
        destroyOnHidden
      >
        <Form form={form} layout="vertical" requiredMark={false}>
          <Form.Item label="节点名称" name="name" rules={[{ required: true, message: '请输入节点名称' }]}>
            <Input placeholder="例如：地基与基础分部工程" />
          </Form.Item>
          <Form.Item label="节点类型" name="node_type">
            <Select options={NODE_TYPES} />
          </Form.Item>
          <Form.Item label="父节点" name="parent_id">
            <Select
              allowClear
              placeholder="顶级节点"
              options={structureOptions(nodes).filter((o) => o.value !== (editing && editing !== 'new' ? editing.id : ''))}
            />
          </Form.Item>
          <Form.Item label="编码" name="code">
            <Input placeholder="选填" />
          </Form.Item>
          <Form.Item label="排序号" name="sort_order">
            <InputNumber min={0} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="备注" name="remark">
            <Input.TextArea rows={2} />
          </Form.Item>
          <Form.Item
            label="扩展属性（JSON）"
            name="attributes_text"
            extra="用于记录楼层、面积、标高、部位编码等工程属性；仅存事实数据，不参与自动填充结论。"
          >
            <Input.TextArea rows={4} style={{ fontFamily: 'monospace' }} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
