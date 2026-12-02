import { useMemo, useState } from 'react';
import {
  Alert, Button, Card, Descriptions, Drawer, Empty, Form, Input,
  message, Modal, Popconfirm, Select, Space, Table, Tabs, Tag, Typography,
} from 'antd';
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { PageHeader } from '../components';
import { standardsApi, standardSetsApi } from '../api/standards';
import type {
  StandardMeta, StandardSet, StandardSetSummary, StandardVersion,
} from '../types/api';

const { Text, Paragraph } = Typography;

const CATEGORY_LABEL: Record<string, string> = {
  national: '国家标准', industry: '行业标准', local: '地方标准',
  group: '团体标准', enterprise: '企业标准',
};

const VERIFY_META: Record<string, { color: string; label: string }> = {
  unverified: { color: 'orange', label: '待核实' },
  verified: { color: 'green', label: '已核实' },
  disputed: { color: 'red', label: '有争议' },
};

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿', active: '现行', superseded: '被替代', withdrawn: '废止',
};

function useStandards(search: string, category: string) {
  return useQuery({
    queryKey: ['standards', search, category],
    queryFn: () => standardsApi.list({ search, category, page_size: 100 }),
  });
}

function StandardsTab() {
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [detail, setDetail] = useState<StandardMeta | null>(null);
  const [form] = Form.useForm();

  const { data, isLoading } = useStandards(search, category);
  const versionsQuery = useQuery({
    queryKey: ['standard-versions', detail?.id],
    queryFn: () => standardsApi.versions(detail!.id),
    enabled: Boolean(detail?.id),
  });

  const create = useMutation({
    mutationFn: (values: Record<string, unknown>) =>
      standardsApi.create(values as { code: string; name: string }),
    onSuccess: () => {
      message.success('标准已创建（默认待核实、草稿）');
      setCreateOpen(false);
      form.resetFields();
      qc.invalidateQueries({ queryKey: ['standards'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const addVersion = useMutation({
    mutationFn: (values: { version_label: string; notes?: string }) =>
      standardsApi.addVersion(detail!.id, values),
    onSuccess: () => {
      message.success('版本已添加（草稿）');
      qc.invalidateQueries({ queryKey: ['standard-versions'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const publishVersion = useMutation({
    mutationFn: (v: StandardVersion) =>
      standardsApi.publishVersion(detail!.id, v.id),
    onSuccess: () => {
      message.success('版本已发布');
      qc.invalidateQueries({ queryKey: ['standard-versions'] });
      qc.invalidateQueries({ queryKey: ['standards'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const columns = useMemo(() => [
    {
      title: '编号', dataIndex: 'code', width: 190,
      render: (v: string, r: StandardMeta) => (
        <a onClick={() => setDetail(r)}>{v}</a>
      ),
    },
    { title: '名称', dataIndex: 'name', ellipsis: true },
    {
      title: '类别', dataIndex: 'category', width: 100,
      render: (v: string) => CATEGORY_LABEL[v] || v,
    },
    {
      title: '地区/专业', width: 170,
      render: (_: unknown, r: StandardMeta) =>
        [r.region_code || '全国', r.professional].filter(Boolean).join(' · '),
    },
    {
      title: '核实', dataIndex: 'verification_state', width: 90,
      render: (v: string) => {
        const meta = VERIFY_META[v] || { color: 'default', label: v };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    {
      title: '状态', dataIndex: 'status', width: 90,
      render: (v: string) => STATUS_LABEL[v] || v,
    },
  ], []);

  return (
    <div className="page-stack">
      <Alert
        type="warning"
        showIcon
        message="未经核实的标准不得用于合规声明"
        description="“待核实”指尚未在库内存放官方原文与实施日期证据。发布标准包前必须由管理员核对来源并改为“已核实”。"
      />
      <Card>
        <Space style={{ marginBottom: 16 }} wrap>
          <Input.Search
            allowClear
            placeholder="按编号或名称搜索"
            style={{ width: 280 }}
            onSearch={setSearch}
          />
          <Select
            allowClear
            placeholder="标准类别"
            style={{ width: 150 }}
            value={category || undefined}
            onChange={(v) => setCategory(v || '')}
            options={Object.entries(CATEGORY_LABEL).map(([value, label]) => ({ value, label }))}
          />
          <Button icon={<ReloadOutlined />} onClick={() => qc.invalidateQueries({ queryKey: ['standards'] })}>
            刷新
          </Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
            新建标准
          </Button>
        </Space>
        <Table
          rowKey="id"
          size="small"
          loading={isLoading}
          dataSource={data?.items || []}
          columns={columns}
          pagination={{ pageSize: 20, total: data?.total || 0 }}
          locale={{ emptyText: <Empty description="暂无标准数据，可先运行 seed_standard_package.py" /> }}
        />
      </Card>

      <Modal
        title="新建标准"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={create.isPending}
        destroyOnClose
      >
        <Form form={form} layout="vertical" onFinish={(v) => create.mutate(v)}
          initialValues={{ category: 'local', status: 'draft', verification_state: 'unverified' }}>
          <Form.Item name="code" label="标准编号" rules={[{ required: true }]}>
            <Input placeholder="如 DB 61/T 5121-2025" />
          </Form.Item>
          <Form.Item name="name" label="标准名称" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="category" label="类别">
            <Select options={Object.entries(CATEGORY_LABEL).map(([value, label]) => ({ value, label }))} />
          </Form.Item>
          <Form.Item name="region_code" label="地区代码">
            <Input placeholder="如 610000；国家标准留空" />
          </Form.Item>
          <Form.Item name="professional" label="专业">
            <Input placeholder="如 房屋建筑" />
          </Form.Item>
          <Form.Item name="issuer" label="发布主体">
            <Input placeholder="未核实可留空" />
          </Form.Item>
          <Form.Item name="verification_note" label="核实说明">
            <Input.TextArea rows={3} placeholder="记录核实状态与未取得的信息，便于审计" />
          </Form.Item>
        </Form>
      </Modal>

      <Drawer
        width={640}
        open={Boolean(detail)}
        onClose={() => setDetail(null)}
        title={detail ? `${detail.code} ${detail.name}` : ''}
      >
        {detail && (
          <>
            <Descriptions column={1} size="small" bordered>
              <Descriptions.Item label="类别">{CATEGORY_LABEL[detail.category] || detail.category}</Descriptions.Item>
              <Descriptions.Item label="地区/专业">
                {[detail.region_code || '全国', detail.professional].filter(Boolean).join(' · ')}
              </Descriptions.Item>
              <Descriptions.Item label="发布主体">{detail.issuer || '—'}</Descriptions.Item>
              <Descriptions.Item label="实施日期">{detail.effective_date || '—'}</Descriptions.Item>
              <Descriptions.Item label="核实状态">
                <Tag color={(VERIFY_META[detail.verification_state] || {}).color}>
                  {(VERIFY_META[detail.verification_state] || {}).label || detail.verification_state}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="核实说明">
                <Paragraph style={{ margin: 0 }}>{detail.verification_note || '—'}</Paragraph>
              </Descriptions.Item>
              <Descriptions.Item label="适用范围">
                <Paragraph style={{ margin: 0 }}>{detail.scope_note || '—'}</Paragraph>
              </Descriptions.Item>
            </Descriptions>

            <Typography.Title level={5} style={{ marginTop: 24 }}>版本</Typography.Title>
            <Table
              rowKey="id"
              size="small"
              pagination={false}
              loading={versionsQuery.isLoading}
              dataSource={versionsQuery.data || []}
              columns={[
                { title: '版本标识', dataIndex: 'version_label' },
                { title: '状态', dataIndex: 'status', width: 90 },
                {
                  title: '操作', width: 100,
                  render: (_: unknown, v: StandardVersion) => v.status === 'published' ? (
                    <Text type="secondary">已发布</Text>
                  ) : (
                    <Popconfirm title="确认发布该版本？" onConfirm={() => publishVersion.mutate(v)}>
                      <Button size="small" type="link">发布</Button>
                    </Popconfirm>
                  ),
                },
              ]}
            />
            <VersionForm onSubmit={(v) => addVersion.mutate(v)} pending={addVersion.isPending} />
          </>
        )}
      </Drawer>
    </div>
  );
}

function VersionForm({ onSubmit, pending }: {
  onSubmit: (v: { version_label: string; notes?: string }) => void;
  pending: boolean;
}) {
  const [form] = Form.useForm();
  return (
    <Form form={form} layout="inline" style={{ marginTop: 12 }}
      onFinish={(v) => { onSubmit(v); form.resetFields(); }}>
      <Form.Item name="version_label" rules={[{ required: true, message: '请填写版本标识' }]}>
        <Input placeholder="版本标识，如 2025 版" style={{ width: 200 }} />
      </Form.Item>
      <Form.Item name="notes">
        <Input placeholder="备注（可选）" style={{ width: 200 }} />
      </Form.Item>
      <Button htmlType="submit" loading={pending}>添加版本</Button>
    </Form>
  );
}

function SetsTab() {
  const qc = useQueryClient();
  const [createOpen, setCreateOpen] = useState(false);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [form] = Form.useForm();

  const list = useQuery({ queryKey: ['standard-sets'], queryFn: () => standardSetsApi.list() });
  const standards = useQuery({
    queryKey: ['standards', '', ''],
    queryFn: () => standardsApi.list({ page_size: 100 }),
  });
  const detail = useQuery({
    queryKey: ['standard-set', detailId],
    queryFn: () => standardSetsApi.get(detailId!),
    enabled: Boolean(detailId),
  });

  const create = useMutation({
    mutationFn: (values: { code: string; name: string; region_code?: string; professional?: string; engineering_type?: string; description?: string; member_codes: string[] }) =>
      standardSetsApi.create({
        code: values.code, name: values.name, region_code: values.region_code,
        professional: values.professional, engineering_type: values.engineering_type,
        description: values.description,
        members: (values.member_codes || []).map((code, i) => {
          const std = (standards.data?.items || []).find((s) => s.code === code);
          return {
            standard_code: code, standard_name: std?.name || '',
            standard_id: std?.id || null, mandatory: true, sort_order: i + 1,
          };
        }),
      }),
    onSuccess: (set: StandardSet) => {
      message.success('标准包已创建（草稿，需核对后发布）');
      setCreateOpen(false);
      form.resetFields();
      qc.invalidateQueries({ queryKey: ['standard-sets'] });
      setDetailId(set.id);
    },
    onError: (e: Error) => message.error(e.message),
  });

  const publish = useMutation({
    mutationFn: (id: string) => standardSetsApi.publish(id),
    onSuccess: () => {
      message.success('标准包已发布');
      qc.invalidateQueries({ queryKey: ['standard-sets'] });
      qc.invalidateQueries({ queryKey: ['standard-set'] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  return (
    <div className="page-stack">
      <Card>
        <Space style={{ marginBottom: 16 }}>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
            新建标准包
          </Button>
          <Button icon={<ReloadOutlined />} onClick={() => qc.invalidateQueries({ queryKey: ['standard-sets'] })}>
            刷新
          </Button>
        </Space>
        <Table
          rowKey="id"
          size="small"
          loading={list.isLoading}
          dataSource={list.data || []}
          columns={[
            { title: '编码', dataIndex: 'code', width: 170 },
            { title: '名称', dataIndex: 'name' },
            { title: '版本', dataIndex: 'version', width: 70 },
            { title: '地区/专业', width: 170, render: (_: unknown, r: StandardSetSummary) => [r.region_code || '全国', r.professional].filter(Boolean).join(' · ') },
            { title: '标准数', dataIndex: 'member_count', width: 80 },
            { title: '状态', dataIndex: 'status', width: 90 },
            {
              title: '操作', width: 120,
              render: (_: unknown, r: StandardSetSummary) => (
                <Space size={4}>
                  <Button size="small" type="link" onClick={() => setDetailId(r.id)}>详情</Button>
                  {r.status !== 'published' && (
                    <Popconfirm title="确认发布？发布后旧版本将被归档" onConfirm={() => publish.mutate(r.id)}>
                      <Button size="small" type="link">发布</Button>
                    </Popconfirm>
                  )}
                </Space>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title="新建标准包"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={create.isPending}
        destroyOnClose
      >
        <Form form={form} layout="vertical" onFinish={(v) => create.mutate(v as never)}>
          <Form.Item name="code" label="编码" rules={[{ required: true }]}>
            <Input placeholder="如 SS-SN-FJ-2025" />
          </Form.Item>
          <Form.Item name="name" label="名称" rules={[{ required: true }]}>
            <Input placeholder="如 陕西省房屋建筑工程资料标准包" />
          </Form.Item>
          <Form.Item name="region_code" label="地区代码">
            <Input placeholder="如 610000" />
          </Form.Item>
          <Form.Item name="professional" label="专业">
            <Input placeholder="如 房屋建筑" />
          </Form.Item>
          <Form.Item name="engineering_type" label="工程类型">
            <Input placeholder="如 房屋建筑工程" />
          </Form.Item>
          <Form.Item name="member_codes" label="包含标准" rules={[{ required: true, message: '至少选择一项' }]}>
            <Select
              mode="multiple"
              placeholder="选择标准编号"
              options={(standards.data?.items || []).map((s) => ({
                value: s.code, label: `${s.code} ${s.name}`,
              }))}
            />
          </Form.Item>
          <Form.Item name="description" label="说明">
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
      </Modal>

      <Drawer width={560} open={Boolean(detailId)} onClose={() => setDetailId(null)}
        title={detail.data ? `${detail.data.code} v${detail.data.version}` : '标准包'}>
        {detail.data && (
          <>
            <Descriptions column={1} size="small" bordered>
              <Descriptions.Item label="名称">{detail.data.name}</Descriptions.Item>
              <Descriptions.Item label="状态">{detail.data.status}</Descriptions.Item>
              <Descriptions.Item label="地区/专业">
                {[detail.data.region_code || '全国', detail.data.professional].filter(Boolean).join(' · ')}
              </Descriptions.Item>
              <Descriptions.Item label="说明">{detail.data.description || '—'}</Descriptions.Item>
            </Descriptions>
            <Typography.Title level={5} style={{ marginTop: 20 }}>包含标准</Typography.Title>
            <Table rowKey="id" size="small" pagination={false} dataSource={detail.data.members}
              columns={[
                { title: '编号', dataIndex: 'standard_code' },
                { title: '名称', dataIndex: 'standard_name' },
                { title: '强制', dataIndex: 'mandatory', width: 70, render: (v: boolean) => (v ? '是' : '否') },
              ]} />
          </>
        )}
      </Drawer>
    </div>
  );
}

export default function StandardsPage() {
  return (
    <div className="page-stack">
      <PageHeader title="标准规范" subtitle="地区与专业标准主数据、版本与标准包（待核实标准不得用于合规声明）" />
      <Tabs
        items={[
          { key: 'standards', label: '标准主数据', children: <StandardsTab /> },
          { key: 'sets', label: '标准包', children: <SetsTab /> },
        ]}
      />
    </div>
  );
}
