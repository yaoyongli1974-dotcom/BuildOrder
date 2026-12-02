import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Form, Input, InputNumber, Modal, Select, Tree, Typography, message } from 'antd';
import { DeleteOutlined, DownOutlined, EditOutlined, PlusOutlined, UpOutlined } from '@ant-design/icons';
import type { DataNode } from 'antd/es/tree';
import { useNavigate, useParams } from 'react-router-dom';
import { categoriesApi } from '../api/documents';
import { getErrorMessage } from '../api/client';
import { ErrorState, LoadingState, PageHeader, ProjectTabs } from '../components';
import { confirmDanger } from '../components/ui';
import { categoryOptions, flattenTree } from '../utils/format';
import type { Category, CategoryInput } from '../types/api';

const { Text } = Typography;

export function CategoryPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<Category | 'new' | null>(null);
  const [form] = Form.useForm<CategoryInput>();

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['categories', id],
    queryFn: () => categoriesApi.list(id),
  });
  const nodes = data || [];
  const flat = flattenTree(nodes);

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['categories', id] });
  const create = useMutation({
    mutationFn: (payload: CategoryInput) => categoriesApi.create(id, payload),
    onSuccess: () => { message.success('目录已创建'); invalidate(); setEditing(null); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const update = useMutation({
    mutationFn: ({ categoryId, payload }: { categoryId: string; payload: CategoryInput }) =>
      categoriesApi.update(categoryId, payload),
    onSuccess: () => { message.success('目录已更新'); invalidate(); setEditing(null); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (categoryId: string) => categoriesApi.remove(categoryId),
    onSuccess: () => { message.success('目录已删除'); invalidate(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const openForm = (node?: Category, parentId?: string) => {
    form.resetFields();
    form.setFieldsValue(
      node
        ? { name: node.name, code: node.code, parent_id: node.parent_id, sort_order: node.sort_order }
        : { parent_id: parentId || null, sort_order: 0 },
    );
    setEditing(node || 'new');
  };

  const submit = async () => {
    const values = await form.validateFields();
    const payload = { ...values, parent_id: values.parent_id || null };
    if (editing && editing !== 'new') update.mutate({ categoryId: editing.id, payload });
    else create.mutate(payload);
  };

  const move = (node: Category, direction: -1 | 1) => {
    const siblings = node.parent_id
      ? (flat.find((n) => n.id === node.parent_id)?.children || [])
      : nodes;
    const ordered = [...siblings].sort((a, b) => a.sort_order - b.sort_order);
    const index = ordered.findIndex((n) => n.id === node.id);
    const target = index + direction;
    if (target < 0 || target >= ordered.length) return;
    const swap = ordered[target];
    Promise.all([
      categoriesApi.update(node.id, { name: node.name, code: node.code, parent_id: node.parent_id, sort_order: swap.sort_order }),
      categoriesApi.update(swap.id, { name: swap.name, code: swap.code, parent_id: swap.parent_id, sort_order: node.sort_order }),
    ]).then(() => { message.success('排序已更新'); invalidate(); }).catch((e) => message.error(getErrorMessage(e)));
  };

  const renderNode = (node: Category): DataNode => ({
    key: node.id,
    title: (
      <span className="tree-node-row tree-node-title">
        <span>{node.name}</span>
        <Text type="secondary" style={{ fontSize: 12 }}>{node.document_count} 份资料</Text>
        <span className="tree-node-actions">
          <Button type="link" size="small" icon={<PlusOutlined />} onClick={(e) => { e.stopPropagation(); openForm(undefined, node.id); }} title="新增子目录" />
          <Button type="link" size="small" icon={<UpOutlined />} onClick={(e) => { e.stopPropagation(); move(node, -1); }} title="上移" />
          <Button type="link" size="small" icon={<DownOutlined />} onClick={(e) => { e.stopPropagation(); move(node, 1); }} title="下移" />
          <Button type="link" size="small" icon={<EditOutlined />} onClick={(e) => { e.stopPropagation(); openForm(node); }} title="编辑" />
          <Button type="link" size="small" danger icon={<DeleteOutlined />}
            onClick={async (e) => {
              e.stopPropagation();
              if (await confirmDanger('删除目录', `确认删除「${node.name}」？目录非空或存在子目录时无法删除。`)) remove.mutate(node.id);
            }}
            title="删除"
          />
          <Button type="link" size="small" onClick={(e) => { e.stopPropagation(); navigate(`/projects/${id}#${node.id}`); }}>查看资料</Button>
        </span>
      </span>
    ),
    children: (node.children || []).map(renderNode),
  });

  return (
    <>
      <PageHeader
        title="资料目录管理"
        subtitle="建立资料分类目录，资料可按目录归档与筛选"
        backTo={`/projects/${id}`}
        extra={<Button type="primary" icon={<PlusOutlined />} onClick={() => openForm()}>新建目录</Button>}
      />
      <ProjectTabs active="categories" />
      {isLoading ? (
        <LoadingState />
      ) : isError ? (
        <ErrorState message="资料目录加载失败" onRetry={() => refetch()} />
      ) : (
        <div style={{ background: '#fff', borderRadius: 10, border: '1px solid var(--border)', padding: 20 }}>
          {nodes.length === 0 ? (
            <div style={{ textAlign: 'center', padding: 40 }}>
              <Text type="secondary">尚未建立资料目录，点击右上角「新建目录」开始</Text>
            </div>
          ) : (
            <Tree treeData={nodes.map(renderNode)} blockNode defaultExpandAll />
          )}
        </div>
      )}

      <Modal
        title={editing && editing !== 'new' ? '编辑目录' : '新建目录'}
        open={Boolean(editing)}
        onCancel={() => setEditing(null)}
        onOk={submit}
        confirmLoading={create.isPending || update.isPending}
        destroyOnHidden
      >
        <Form form={form} layout="vertical" requiredMark={false}>
          <Form.Item label="目录名称" name="name" rules={[{ required: true, message: '请输入目录名称' }]}>
            <Input placeholder="例如：施工管理资料" />
          </Form.Item>
          <Form.Item label="父目录" name="parent_id">
            <Select
              allowClear
              placeholder="根目录"
              options={categoryOptions(nodes).filter((o) => o.value !== (editing && editing !== 'new' ? editing.id : ''))}
            />
          </Form.Item>
          <Form.Item label="目录编码" name="code">
            <Input placeholder="选填" />
          </Form.Item>
          <Form.Item label="排序号" name="sort_order">
            <InputNumber min={0} style={{ width: '100%' }} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
