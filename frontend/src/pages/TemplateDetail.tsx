import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Card, Descriptions, Form, Input, Modal, Select, Space, Table, Typography, message,
} from 'antd';
import { CopyOutlined, PlusOutlined } from '@ant-design/icons';
import { useNavigate, useParams } from 'react-router-dom';
import { templatesApi } from '../api/templates';
import { projectsApi } from '../api/projects';
import { categoriesApi, documentsApi } from '../api/documents';
import { getErrorMessage } from '../api/client';
import { useAuthStore } from '../store/auth';
import { ErrorState, LoadingState, PageHeader, StatusTag } from '../components';
import { categoryOptions, formatDate } from '../utils/format';
import type { TemplateVersion } from '../types/api';

const { Text, Title, Paragraph } = Typography;

export function TemplateDetailPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const isAdmin = useAuthStore((s) => s.user?.role === 'system_admin');
  const [versionOpen, setVersionOpen] = useState(false);
  const [useOpen, setUseOpen] = useState(false);
  const [useProjectId, setUseProjectId] = useState<string>();
  const [form] = Form.useForm<{
    field_schema: string;
    table_layout: string;
    validation_rules: string;
    print_config: string;
    change_summary?: string;
    publish: boolean;
  }>();
  const [useForm] = Form.useForm<{ project_id: string; category_id?: string; title: string; version_id: string }>();

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['template', id],
    queryFn: () => templatesApi.get(id),
  });
  const { data: projects } = useQuery({
    queryKey: ['projects', 'template-use'],
    queryFn: () => projectsApi.list({ page: 1, page_size: 200, status: 'active' }),
    enabled: useOpen,
  });

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['template', id] });
  const publish = useMutation({
    mutationFn: (versionId: string) => templatesApi.publish(id, versionId),
    onSuccess: () => { message.success('版本已发布'); refresh(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const createVersion = useMutation({
    mutationFn: async () => {
      const values = await form.validateFields();
      return templatesApi.createVersion(id, {
        field_schema: JSON.parse(values.field_schema),
        table_layout: JSON.parse(values.table_layout),
        validation_rules: JSON.parse(values.validation_rules || '{}'),
        print_config: JSON.parse(values.print_config || '{}'),
        change_summary: values.change_summary,
        publish: values.publish,
      });
    },
    onSuccess: () => { message.success('新版本已创建'); setVersionOpen(false); refresh(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const createDoc = useMutation({
    mutationFn: async () => {
      const values = await useForm.validateFields();
      return documentsApi.create(values.project_id, {
        template_version_id: values.version_id,
        title: values.title,
        category_id: values.category_id || null,
      });
    },
    onSuccess: (doc) => { message.success('资料已创建'); setUseOpen(false); navigate(`/documents/${doc.id}/edit`); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  if (isLoading) return <LoadingState />;
  if (isError || !data) return <ErrorState message="模板详情加载失败" onRetry={() => refetch()} />;

  const { template, versions } = data;
  const activeVersions = versions.filter((v) => v.status === 'active');
  const openVersionForm = (version?: TemplateVersion) => {
    form.resetFields();
    form.setFieldsValue({
      field_schema: version ? JSON.stringify(version.field_schema, null, 2) : '{\n  "fields": []\n}',
      table_layout: version ? JSON.stringify(version.table_layout, null, 2) : '{\n  "rows": 8,\n  "cols": 6,\n  "merges": []\n}',
      validation_rules: version ? JSON.stringify(version.validation_rules, null, 2) : '{}',
      print_config: version ? JSON.stringify(version.print_config, null, 2) : '{"page_size":"A4","orientation":"portrait","margins":{"top":15,"bottom":15,"left":12,"right":12}}',
      change_summary: undefined,
      publish: true,
    });
    setVersionOpen(true);
  };

  return (
    <>
      <PageHeader
        title={template.template_name}
        subtitle={`模板编码 ${template.template_code} · 当前版本 V${template.current_version}`}
        backTo="/templates"
        extra={
          <Space>
            <Button icon={<CopyOutlined />} onClick={() => { useForm.resetFields(); useForm.setFieldsValue({ version_id: activeVersions[0]?.id }); setUseProjectId(undefined); setUseOpen(true); }} disabled={!activeVersions.length}>
              基于此模板创建资料
            </Button>
            {isAdmin && <Button type="primary" icon={<PlusOutlined />} onClick={() => openVersionForm(versions[0])}>新建版本</Button>}
          </Space>
        }
      />
      <Card style={{ marginBottom: 16 }}>
        <Descriptions bordered column={{ xs: 1, md: 2 }} size="small">
          <Descriptions.Item label="模板编码">{template.template_code}</Descriptions.Item>
          <Descriptions.Item label="状态"><StatusTag status={template.status} /></Descriptions.Item>
          <Descriptions.Item label="分类">{template.category || '—'}</Descriptions.Item>
          <Descriptions.Item label="专业类型">{template.professional_type || '—'}</Descriptions.Item>
          <Descriptions.Item label="适用地区">{template.applicable_region || '—'}</Descriptions.Item>
          <Descriptions.Item label="参考标准">{template.standard_reference || '—'}</Descriptions.Item>
          <Descriptions.Item label="描述" span={2}>{template.description || '—'}</Descriptions.Item>
          <Descriptions.Item label="来源说明" span={2}>{template.source_note || '—'}</Descriptions.Item>
          <Descriptions.Item label="创建时间">{formatDate(template.created_at, true)}</Descriptions.Item>
          <Descriptions.Item label="更新时间">{formatDate(template.updated_at, true)}</Descriptions.Item>
        </Descriptions>
      </Card>

      <Card title={<Title level={5} style={{ margin: 0 }}>版本记录</Title>}>
        <Table<TemplateVersion>
          rowKey="id"
          dataSource={versions}
          pagination={false}
          columns={[
            { title: '版本', dataIndex: 'version', width: 80, render: (v: number) => `V${v}` },
            { title: '状态', dataIndex: 'status', width: 100, render: (v: string) => <StatusTag status={v} /> },
            { title: '变更说明', dataIndex: 'change_summary', render: (v: string) => v || '—' },
            { title: '创建时间', dataIndex: 'created_at', width: 160, render: (v: string) => formatDate(v, true) },
            {
              title: '操作',
              key: 'actions',
              width: 220,
              render: (_, record) => (
                <Space>
                  <Button size="small" type="link" onClick={() => openVersionForm(record)}>查看配置</Button>
                  {isAdmin && record.status !== 'active' && (
                    <Button size="small" type="link" loading={publish.isPending} onClick={() => publish.mutate(record.id)}>发布此版本</Button>
                  )}
                </Space>
              ),
            },
          ]}
        />
      </Card>

      {versions[0] && (
        <Card title={<Title level={5} style={{ margin: 0 }}>字段定义（最新版本）</Title>} style={{ marginTop: 16 }}>
          <Paragraph type="secondary">共 {versions[0].field_schema?.fields?.length || 0} 个字段，表格 {versions[0].table_layout?.rows || 0} 行 × {versions[0].table_layout?.cols || 0} 列，合并区域 {versions[0].table_layout?.merges?.length || 0} 处。</Paragraph>
          <Space wrap>
            {(versions[0].field_schema?.fields || []).map((field) => (
              <Text key={field.name} code>{field.label}（{field.name} / {field.type}）</Text>
            ))}
          </Space>
        </Card>
      )}

      <Modal
        title="模板版本配置"
        open={versionOpen}
        onCancel={() => setVersionOpen(false)}
        onOk={() => createVersion.mutate()}
        okText="保存为新版本"
        width={720}
        destroyOnClose
      >
        <Alert type="info" showIcon message="修改配置后将创建全新版本，不影响已有资料" style={{ marginBottom: 12 }} />
        <Form form={form} layout="vertical" requiredMark={false}>
          <Form.Item label="变更说明" name="change_summary"><Input placeholder="说明本次调整内容" /></Form.Item>
          <JsonArea label="字段定义 field_schema" name="field_schema" />
          <JsonArea label="表格布局 table_layout" name="table_layout" />
          <JsonArea label="校验规则 validation_rules" name="validation_rules" />
          <JsonArea label="打印配置 print_config" name="print_config" />
          <Form.Item label="发布设置" name="publish" initialValue>
            <Select options={[{ value: true, label: '保存并发布' }, { value: false, label: '仅保存为草稿' }]} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="基于此模板创建资料"
        open={useOpen}
        onCancel={() => setUseOpen(false)}
        onOk={() => createDoc.mutate()}
        confirmLoading={createDoc.isPending}
        destroyOnClose
      >
        <Form form={useForm} layout="vertical" requiredMark={false}>
          <Form.Item label="目标项目" name="project_id" rules={[{ required: true, message: '请选择项目' }]}>
            <Select
              options={(projects?.items || []).map((p) => ({ value: p.id, label: p.name }))}
              onChange={(v: string) => { setUseProjectId(v); useForm.setFieldsValue({ category_id: undefined }); }}
            />
          </Form.Item>
          <Form.Item label="模板版本" name="version_id" rules={[{ required: true, message: '请选择版本' }]}>
            <Select options={activeVersions.map((v) => ({ value: v.id, label: `V${v.version}` }))} />
          </Form.Item>
          <CategoryField projectId={useProjectId} />
          <Form.Item label="资料标题" name="title" rules={[{ required: true, message: '请输入标题' }]}>
            <Input placeholder="请输入资料标题" />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

function JsonArea({ label, name }: { label: string; name: string }) {
  return (
    <Form.Item
      label={label}
      name={name}
      rules={[{
        validator: (_, value: string) => {
          try { JSON.parse(value); return Promise.resolve(); } catch { return Promise.reject(new Error('JSON 格式不正确')); }
        },
      }]}
    >
      <Input.TextArea rows={4} style={{ fontFamily: 'monospace', fontSize: 12 }} />
    </Form.Item>
  );
}

function CategoryField({ projectId }: { projectId?: string }) {
  const { data } = useQuery({
    queryKey: ['categories', projectId, 'template-use'],
    queryFn: () => categoriesApi.list(projectId!),
    enabled: Boolean(projectId),
  });
  if (!projectId) return null;
  return (
    <Form.Item label="所属目录" name="category_id">
      <Select allowClear options={categoryOptions(data || [])} placeholder="根目录" />
    </Form.Item>
  );
}
