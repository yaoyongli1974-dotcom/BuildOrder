import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Form, Input, Modal, Select, Space, Table, Typography, message,
} from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { templatesApi, type TemplateInput } from '../api/templates';
import { getErrorMessage } from '../api/client';
import { useAuthStore } from '../store/auth';
import { ErrorState, PageHeader, StatusTag } from '../components/ui';
import { formatDate } from '../utils/format';
import type { TemplateMeta } from '../types/api';

const { Text, Paragraph } = Typography;

const DEFAULT_SCHEMA = JSON.stringify({
  fields: [
    { name: 'project_name', label: '工程名称', type: 'autofill', autoFill: true },
    { name: 'doc_date', label: '日期', type: 'date', required: true },
  ],
}, null, 2);

const DEFAULT_LAYOUT = JSON.stringify({
  rows: 8,
  cols: 6,
  merges: [{ r1: 0, c1: 0, r2: 0, c2: 5 }],
  headerRows: 1,
}, null, 2);

const DEFAULT_PRINT = JSON.stringify({
  page_size: 'A4',
  orientation: 'portrait',
  margins: { top: 15, bottom: 15, left: 12, right: 12 },
  font_size: 10,
}, null, 2);

function JsonField({
  label,
  name,
  defaultValue,
  required,
}: {
  label: string;
  name: string;
  defaultValue: string;
  required?: boolean;
}) {
  return (
    <Form.Item
      label={label}
      name={name}
      initialValue={defaultValue}
      rules={[
        ...(required ? [{ required: true, message: `请填写${label}` }] : []),
        {
          validator: (_, value: string) => {
            if (!value) return Promise.resolve();
            try {
              JSON.parse(value);
              return Promise.resolve();
            } catch {
              return Promise.reject(new Error('JSON 格式不正确'));
            }
          },
        },
      ]}
    >
      <Input.TextArea rows={5} style={{ fontFamily: 'monospace', fontSize: 12 }} />
    </Form.Item>
  );
}

export function TemplateListPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'system_admin';
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState<string | undefined>();
  const [category, setCategory] = useState<string | undefined>();
  const [professional, setProfessional] = useState<string | undefined>();
  const [region, setRegion] = useState<string | undefined>();
  const [standardVersion, setStandardVersion] = useState<string | undefined>();
  const [tag, setTag] = useState<string | undefined>();
  const [stage, setStage] = useState<string | undefined>();
  const [effectiveOnly, setEffectiveOnly] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [createOpen, setCreateOpen] = useState(false);
  const [validation, setValidation] = useState<{ valid: boolean; errors: string[]; warnings: string[] } | null>(null);
  const [form] = Form.useForm<TemplateInput>();

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['templates', search, status, category, professional, region, standardVersion, tag, stage, effectiveOnly, page, pageSize],
    queryFn: () => templatesApi.list({
      search: search || undefined, status, category, professional_type: professional,
      region, standard_version: standardVersion, tag, stage,
      effective_only: effectiveOnly,
      page, page_size: pageSize,
    }),
  });
  const { data: meta } = useQuery({ queryKey: ['templates', 'meta'], queryFn: () => templatesApi.meta() });

  const parseForm = async (): Promise<TemplateInput> => {
    const values = await form.validateFields();
    return {
      ...values,
      field_schema: JSON.parse(String(values.field_schema)),
      table_layout: JSON.parse(String(values.table_layout)),
      validation_rules: JSON.parse(String(values.validation_rules || '{}')),
      print_config: JSON.parse(String(values.print_config || '{}')),
      formulas: JSON.parse(String(values.formulas || '{}')),
      standard_effective_date: values.standard_effective_date || null,
      standard_expiry_date: values.standard_expiry_date || null,
    };
  };

  const validate = useMutation({
    mutationFn: () => parseForm().then((payload) => templatesApi.validate(payload)),
    onSuccess: (result) => {
      setValidation(result);
      if (result.valid) message.success('模板结构校验通过');
      else message.error(`校验未通过：${result.errors.join('；')}`);
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const create = useMutation({
    mutationFn: () => parseForm().then((payload) => templatesApi.create(payload)),
    onSuccess: (tpl) => {
      message.success('模板已创建');
      queryClient.invalidateQueries({ queryKey: ['templates'] });
      setCreateOpen(false);
      form.resetFields();
      setValidation(null);
      navigate(`/templates/${tpl.id}`);
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  return (
    <>
      <PageHeader
        title="资料模板"
        subtitle="管理资料模板及其版本，模板定义字段、表格布局、校验规则与打印配置"
        extra={
          isAdmin && (
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>新建模板</Button>
          )
        }
      />
      <Space style={{ marginBottom: 12 }}>
        <Input.Search
          allowClear
          placeholder="搜索模板名称或编码"
          style={{ width: 280 }}
          value={search}
          onChange={(e) => { setSearch(e.target.value); setPage(1); }}
          onSearch={(v) => { setSearch(v); setPage(1); }}
        />
        <Select
          allowClear
          placeholder="状态筛选"
          style={{ width: 140 }}
          value={status}
          onChange={(v) => { setStatus(v); setPage(1); }}
          options={[
            { value: 'published', label: '已发布' },
            { value: 'draft', label: '草稿' },
            { value: 'review', label: '审核中' },
            { value: 'deprecated', label: '已废止' },
            { value: 'disabled', label: '已停用' },
          ]}
        />
        <Select allowClear placeholder="分类" style={{ width: 140 }} value={category}
          onChange={(v) => { setCategory(v); setPage(1); }}
          options={(meta?.categories || []).map((v) => ({ value: v, label: v }))} />
        <Select allowClear placeholder="专业" style={{ width: 130 }} value={professional}
          onChange={(v) => { setProfessional(v); setPage(1); }}
          options={(meta?.professional_types || []).map((v) => ({ value: v, label: v }))} />
        <Select allowClear placeholder="地区" style={{ width: 140 }} value={region}
          onChange={(v) => { setRegion(v); setPage(1); }}
          options={(meta?.regions || []).map((v) => ({ value: v, label: v }))} />
        <Select allowClear placeholder="标准版本" style={{ width: 130 }} value={standardVersion}
          onChange={(v) => { setStandardVersion(v); setPage(1); }}
          options={(meta?.standard_versions || []).map((v) => ({ value: v, label: v }))} />
        <Select allowClear placeholder="标签" style={{ width: 120 }} value={tag}
          onChange={(v) => { setTag(v); setPage(1); }}
          options={(meta?.tags || []).map((v) => ({ value: v, label: v }))} />
        <Select allowClear placeholder="适用阶段" style={{ width: 130 }} value={stage}
          onChange={(v) => { setStage(v); setPage(1); }}
          options={(meta?.stages || []).map((v) => ({ value: v, label: v }))} />
        <Button type={effectiveOnly ? 'primary' : 'default'} onClick={() => { setEffectiveOnly(!effectiveOnly); setPage(1); }}>
          仅当前有效
        </Button>
      </Space>
      {isError ? (
        <ErrorState message="模板列表加载失败" onRetry={() => refetch()} />
      ) : (
        <Table<TemplateMeta>
          rowKey="id"
          loading={isLoading}
          dataSource={data?.items || []}
          scroll={{ x: 1150 }}
          pagination={{
            current: page,
            pageSize,
            total: data?.total || 0,
            showSizeChanger: true,
            showTotal: (total) => `共 ${total} 个模板`,
            onChange: (p, ps) => { setPage(p); setPageSize(ps); },
          }}
          columns={[
            {
              title: '模板名称',
              dataIndex: 'template_name',
              render: (name: string, record) => (
                <Button type="link" style={{ padding: 0 }} onClick={() => navigate(`/templates/${record.id}`)}>{name}</Button>
              ),
            },
            { title: '模板编码', dataIndex: 'template_code', width: 160 },
            { title: '分类', dataIndex: 'category', width: 130, render: (v: string) => v || '—' },
            { title: '标签/阶段', width: 170, render: (_: unknown, r) => [r.tags, r.stages].filter(Boolean).join(' / ') || '—' },
            { title: '专业类型', dataIndex: 'professional_type', width: 110, render: (v: string) => v || '—' },
            { title: '标准编号', dataIndex: 'standard_code', width: 150, render: (v: string, r) => v || r.standard_reference || '—' },
            { title: '标准版本', dataIndex: 'standard_version', width: 100, render: (v: string) => v || '—' },
            { title: '地区', dataIndex: 'applicable_region', width: 130, render: (v: string) => v || '—' },
            { title: '当前版本', dataIndex: 'current_version', width: 100, render: (v: number) => `V${v}` },
            { title: '状态', dataIndex: 'status', width: 100, render: (v: string) => <StatusTag status={v} /> },
            { title: '更新时间', dataIndex: 'updated_at', width: 150, render: (v: string) => formatDate(v, true) },
          ]}
          locale={{ emptyText: '暂无模板，管理员可创建模板' }}
        />
      )}

      <Modal
        title="新建资料模板"
        open={createOpen}
        onCancel={() => { setCreateOpen(false); setValidation(null); }}
        onOk={() => create.mutate()}
        okText="创建模板"
        confirmLoading={create.isPending || validate.isPending}
        width={720}
        destroyOnHidden
      >
        <Paragraph type="secondary">
          模板由字段定义、表格布局、校验规则与打印配置组成。填写后请先校验结构再创建。
        </Paragraph>
        <Form form={form} layout="vertical" requiredMark={false}>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Form.Item label="模板编码" name="template_code" rules={[{ required: true, message: '请输入模板编码' }]}>
              <Input placeholder="例如：GB50300-A1" />
            </Form.Item>
            <Form.Item label="模板名称" name="template_name" rules={[{ required: true, message: '请输入模板名称' }]}>
              <Input placeholder="例如：检验批质量验收记录" />
            </Form.Item>
            <Form.Item label="分类" name="category"><Input placeholder="例如：施工资料" /></Form.Item>
            <Form.Item label="专业类型" name="professional_type"><Input placeholder="例如：土建" /></Form.Item>
            <Form.Item label="资料类型" name="document_type"><Input placeholder="例如：检验批" /></Form.Item>
            <Form.Item label="工程类型" name="project_type"><Input placeholder="例如：住宅" /></Form.Item>
            <Form.Item label="适用地区" name="applicable_region"><Input /></Form.Item>
            <Form.Item label="参考标准" name="standard_reference"><Input /></Form.Item>
            <Form.Item label="标准编号" name="standard_code"><Input placeholder="例如：GB 50300-2013" /></Form.Item>
            <Form.Item label="标准名称" name="standard_name"><Input /></Form.Item>
            <Form.Item label="标准版本" name="standard_version"><Input placeholder="例如：2013版" /></Form.Item>
            <Form.Item label="可见性" name="visibility" initialValue="public">
              <Select options={[{ value: 'public', label: '公开' }, { value: 'private', label: '私有' }]} />
            </Form.Item>
            <Form.Item label="标准实施日期" name="standard_effective_date"><Input type="date" /></Form.Item>
            <Form.Item label="标准失效日期" name="standard_expiry_date"><Input type="date" /></Form.Item>
          </div>
          <Form.Item label="关键词" name="keywords"><Input placeholder="逗号分隔，用于检索" /></Form.Item>
          <Form.Item label="适用范围" name="applicable_scope"><Input.TextArea rows={2} /></Form.Item>
          <Form.Item label="描述" name="description"><Input.TextArea rows={2} /></Form.Item>
          <JsonField label="字段定义 field_schema（JSON）" name="field_schema" defaultValue={DEFAULT_SCHEMA} required />
          <JsonField label="表格布局 table_layout（JSON）" name="table_layout" defaultValue={DEFAULT_LAYOUT} required />
          <JsonField label="校验规则 validation_rules（JSON）" name="validation_rules" defaultValue="{}" />
          <JsonField label="打印配置 print_config（JSON）" name="print_config" defaultValue={DEFAULT_PRINT} />
          <JsonField label={'公式 formulas（JSON，例如 {"D2": "=SUM(B2:B10)"}）'} name="formulas" defaultValue="{}" />
          <Form.Item label="发布设置" name="publish" initialValue>
            <Select
              options={[
                { value: true, label: '创建后立即发布' },
                { value: false, label: '仅保存为草稿' },
              ]}
            />
          </Form.Item>
          <Button onClick={() => validate.mutate()} loading={validate.isPending}>校验结构</Button>
          {validation && (
            <Alert
              style={{ marginTop: 12 }}
              type={validation.valid ? 'success' : 'error'}
              showIcon
              message={validation.valid ? '结构校验通过' : '结构校验失败'}
              description={
                <div>
                  {validation.errors.map((e, i) => <div key={i}>{e}</div>)}
                  {validation.warnings.map((w, i) => <Text key={i} type="warning">{w}</Text>)}
                </div>
              }
            />
          )}
        </Form>
      </Modal>
    </>
  );
}
