import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Form, Input, Modal, Select, Space, Table, Tag, Typography, message,
} from 'antd';
import { AppstoreAddOutlined, CloudUploadOutlined, ImportOutlined } from '@ant-design/icons';
import { productApi, type Catalog, type CatalogItem } from '../api/product';
import { standardsApi } from '../api/standards';
import { projectsApi } from '../api/projects';
import { getErrorMessage } from '../api/client';
import { PageHeader, SectionCard } from '../components';
import { useAuthStore } from '../store/auth';
import { formatDate } from '../utils/format';

const { Text, Paragraph } = Typography;

const SAMPLE = `[
  {"code": "01", "name": "工程准备阶段资料"},
  {"code": "01.01", "name": "立项文件", "parent_code": "01"},
  {"code": "02", "name": "监理资料"}
]`;

export function CatalogCenterPage() {
  const queryClient = useQueryClient();
  const role = useAuthStore((s) => s.user?.role);
  const [createOpen, setCreateOpen] = useState(false);
  const [applyOpen, setApplyOpen] = useState(false);
  const [selected, setSelected] = useState<Catalog>();

  const catalogs = useQuery({
    queryKey: ['catalogs'],
    queryFn: () => productApi.catalogs({ include_drafts: role === 'system_admin' }),
  });
  const standards = useQuery({
    queryKey: ['standards', 'catalog-form'],
    queryFn: () => standardsApi.list({ page: 1, page_size: 100 }),
    enabled: createOpen,
  });
  const projects = useQuery({
    queryKey: ['projects', 'catalog-apply'],
    queryFn: () => projectsApi.list({ page: 1, page_size: 100 }),
    enabled: applyOpen,
  });

  const create = useMutation({
    mutationFn: (values: {
      code: string; name: string; engineering_type?: string; description?: string;
      region_code?: string; professional_category?: string; standard_id?: string; items: string;
    }) =>
      productApi.createCatalog({
        code: values.code, name: values.name,
        engineering_type: values.engineering_type || '',
        description: values.description || '',
        region_code: values.region_code || '',
        professional_category: values.professional_category || '',
        standard_id: values.standard_id || null,
        items: JSON.parse(values.items),
      }),
    onSuccess: () => {
      message.success('目录模板已创建为草稿');
      setCreateOpen(false);
      queryClient.invalidateQueries({ queryKey: ['catalogs'] });
    },
    onError: (e) => message.error(e instanceof SyntaxError ? '目录节点不是合法 JSON' : getErrorMessage(e)),
  });
  const publish = useMutation({
    mutationFn: (id: string) => productApi.publishCatalog(id),
    onSuccess: () => {
      message.success('目录模板已发布');
      queryClient.invalidateQueries({ queryKey: ['catalogs'] });
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const apply = useMutation({
    mutationFn: (values: { project_id: string; catalog_id: string; mode: 'merge' | 'preview' }) =>
      productApi.applyCatalog(values.project_id, values.catalog_id, values.mode),
    onSuccess: (result) => {
      message.success(`目录已应用：新增 ${result.created}，更新 ${result.updated}，保留 ${result.kept}`);
      setApplyOpen(false);
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  return (
    <>
      <PageHeader
        title="资料目录模板"
        subtitle="按工程类型维护可复用目录；应用时按编码合并，不删除已有资料，历史资料不受影响"
        extra={role === 'system_admin' ? (
          <Space>
            <Button icon={<ImportOutlined />} onClick={() => setApplyOpen(true)}>应用到工程</Button>
            <Button type="primary" icon={<AppstoreAddOutlined />} onClick={() => setCreateOpen(true)}>新建目录模板</Button>
          </Space>
        ) : <Button icon={<ImportOutlined />} onClick={() => setApplyOpen(true)}>应用到工程</Button>}
      />
      <Alert
        type="info" showIcon style={{ marginBottom: 16 }}
        message="目录调整不会破坏历史资料"
        description="合并应用只新增缺失分类并更新同名分类；已存在的资料仍保留原分类与模板版本。"
      />
      <SectionCard bodyStyle={{ padding: 0 }}>
        <Table<Catalog>
          rowKey="id"
          loading={catalogs.isLoading}
          dataSource={catalogs.data || []}
          pagination={{ pageSize: 20 }}
          columns={[
            { title: '目录编码', dataIndex: 'code', width: 140, render: (v: string) => <Text className="mono-xs">{v}</Text> },
            { title: '名称', dataIndex: 'name' },
            { title: '工程类型', dataIndex: 'engineering_type', width: 140, render: (v: string) => v || '通用' },
            { title: '地区', dataIndex: 'region_code', width: 100, render: (v?: string) => v || '全国' },
            { title: '标准', dataIndex: 'standard_id', width: 120, render: (v?: string | null) => v ? <Tag color="blue">已关联</Tag> : <Tag>未关联</Tag> },
            { title: '版本', dataIndex: 'version', width: 90, render: (v: number, row) => `V${v}${row.latest_version !== v ? `（最新 V${row.latest_version}）` : ''}` },
            { title: '节点数', dataIndex: 'items', width: 90, render: (items: CatalogItem[]) => items?.length || 0 },
            { title: '状态', dataIndex: 'status', width: 90, render: (v: string) => <Tag color={v === 'published' ? 'green' : 'default'}>{v === 'published' ? '已发布' : '草稿'}</Tag> },
            { title: '发布时间', dataIndex: 'published_at', width: 160, render: (v: string) => v ? formatDate(v, true) : '—' },
            ...(role === 'system_admin' ? [{
              title: '操作', width: 170,
              render: (_: unknown, row: Catalog) => (
                <Space>
                  {row.status !== 'published' && (
                    <Button size="small" icon={<CloudUploadOutlined />} loading={publish.isPending}
                      onClick={() => publish.mutate(row.id)}>发布</Button>
                  )}
                  <Button size="small" onClick={() => { setSelected(row); setApplyOpen(true); }}>应用</Button>
                </Space>
              ),
            }] : []),
          ]}
        />
      </SectionCard>

      <Modal
        title="新建资料目录模板"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        footer={null}
        destroyOnClose
      >
        <Form layout="vertical" onFinish={(v) => create.mutate(v)} initialValues={{ items: SAMPLE }}>
          <Form.Item name="code" label="目录编码" rules={[{ required: true }, { pattern: /^[A-Za-z0-9_-]+$/, message: '仅字母、数字、下划线、连字符' }]}>
            <Input placeholder="例如 HOUSE-2026" />
          </Form.Item>
          <Form.Item name="name" label="名称" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="engineering_type" label="适用工程类型"><Input placeholder="例如 房屋建筑工程" /></Form.Item>
          <Form.Item name="region_code" label="地区编码" tooltip="GB/T 2260 六位行政区划码，例如 610000 表示陕西省">
            <Input placeholder="610000" maxLength={12} />
          </Form.Item>
          <Form.Item name="professional_category" label="专业分类"><Input placeholder="例如 房屋建筑" maxLength={50} /></Form.Item>
          <Form.Item name="standard_id" label="关联标准" tooltip="有地区语义的目录必须关联标准才能发布">
            <Select
              allowClear
              showSearch
              placeholder="选择标准（可选）"
              optionFilterProp="label"
              options={(standards.data?.items || []).map((s) => ({
                value: s.id,
                label: `${s.code} ${s.name}${s.verification_state === 'unverified' ? '（未核实）' : ''}`,
              }))}
            />
          </Form.Item>
          <Form.Item name="description" label="说明"><Input.TextArea rows={2} /></Form.Item>
          <Form.Item name="items" label="目录节点（JSON，支持 children 嵌套）" rules={[{ required: true }]}>
            <Input.TextArea rows={8} className="mono" />
          </Form.Item>
          <Paragraph type="secondary">创建后为草稿，发布后其他用户才能应用。</Paragraph>
          <Button type="primary" htmlType="submit" block loading={create.isPending}>创建草稿</Button>
        </Form>
      </Modal>

      <Modal
        title="应用目录模板到工程"
        open={applyOpen}
        onCancel={() => setApplyOpen(false)}
        footer={null}
        destroyOnClose
      >
        <Form layout="vertical" onFinish={(v) => apply.mutate(v)} initialValues={{ catalog_id: selected?.id }}>
          <Form.Item name="project_id" label="目标工程" rules={[{ required: true }]}>
            <Select showSearch optionFilterProp="label" placeholder="选择工程"
              options={(projects.data?.items || []).map((p) => ({ value: p.id, label: `${p.name}（${p.code}）` }))} />
          </Form.Item>
          <Form.Item name="catalog_id" label="目录模板" rules={[{ required: true }]}>
            <Select placeholder="选择已发布目录"
              options={(catalogs.data || []).filter((c) => c.status === 'published').map((c) => ({ value: c.id, label: `${c.name} V${c.version}` }))} />
          </Form.Item>
          <Form.Item name="mode" label="应用方式" initialValue="merge">
            <Select options={[{ value: 'merge', label: '合并应用' }, { value: 'preview', label: '仅预览' }]} />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={apply.isPending}>执行</Button>
        </Form>
      </Modal>
    </>
  );
}
