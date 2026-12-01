import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Card, Col, Form, Input, InputNumber, Row, Select, Table, Tabs, Tag, Typography, message,
} from 'antd';
import { CloudDownloadOutlined, PlayCircleOutlined, ReloadOutlined } from '@ant-design/icons';
import { useParams } from 'react-router-dom';
import { categoriesApi, documentsApi } from '../api/documents';
import { templatesApi } from '../api/templates';
import {
  downloadExportBatch, productApi, type ExportBatch, type GenerationJob,
} from '../api/product';
import { getErrorMessage } from '../api/client';
import { PageHeader, ProjectTabs } from '../components';
import { SectionCard } from '../components/ui';
import { formatDate } from '../utils/format';

const { Text } = Typography;

const JOB_STATUS: Record<string, string> = {
  queued: '排队中', running: '执行中', completed: '已完成',
  partial_failed: '部分失败', failed: '失败', cancelled: '已取消',
};

function saveBlob(blob: Blob, fileName: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = fileName; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

export function BatchCenterPage() {
  const { id = '' } = useParams();
  const queryClient = useQueryClient();
  const [templateId, setTemplateId] = useState<string>();

  const templates = useQuery({
    queryKey: ['templates', 'effective'],
    queryFn: () => templatesApi.list({ effective_only: true, page_size: 100 }),
  });
  const templateDetail = useQuery({
    queryKey: ['template', templateId],
    queryFn: () => templatesApi.get(templateId!),
    enabled: Boolean(templateId),
  });
  const categories = useQuery({ queryKey: ['categories', id], queryFn: () => categoriesApi.list(id) });
  const docs = useQuery({
    queryKey: ['documents', id, 'batch-options'],
    queryFn: () => documentsApi.list(id, { page: 1, page_size: 200 }),
  });
  const genJobs = useQuery({
    queryKey: ['generation-jobs', id],
    queryFn: () => productApi.generationJobs(id),
    refetchInterval: (q) => (q.state.data || []).some((j) => ['queued', 'running'].includes(j.status)) ? 2500 : false,
  });
  const exportBatches = useQuery({
    queryKey: ['export-batches', id],
    queryFn: () => productApi.exportBatches(id),
    refetchInterval: (q) => (q.state.data || []).some((b) => ['queued', 'running'].includes(b.status)) ? 2500 : false,
  });
  const entitlements = useQuery({
    queryKey: ['entitlements', id],
    queryFn: () => import('../api/billing').then((m) => m.billingApi.entitlements(undefined, id)),
  });

  const gen = useMutation({
    mutationFn: (values: { template_version_id: string; count: number; title_prefix?: string; title_start?: number; category_id?: string; common_data?: string }) => {
      let commonData: Record<string, unknown> = {};
      if (values.common_data?.trim()) commonData = JSON.parse(values.common_data);
      return productApi.createGenerationJob(id, {
        template_version_id: values.template_version_id,
        count: values.count,
        title_prefix: values.title_prefix,
        title_start: values.title_start,
        category_id: values.category_id,
        common_data: commonData,
      });
    },
    onSuccess: (job) => {
      message.success(`批量编制任务已创建（${job.total_count} 份），后台执行中`);
      queryClient.invalidateQueries({ queryKey: ['generation-jobs', id] });
      queryClient.invalidateQueries({ queryKey: ['workbench', id] });
    },
    onError: (e) => message.error(e instanceof SyntaxError ? '公共字段不是合法 JSON' : getErrorMessage(e)),
  });

  const exp = useMutation({
    mutationFn: (values: { export_format: 'pdf' | 'xlsx'; document_ids?: string[]; category_id?: string; status?: string }) =>
      productApi.createExportBatch(id, values),
    onSuccess: (batch) => {
      message.success(`批量导出任务已创建（${batch.total_count} 份），后台打包中`);
      queryClient.invalidateQueries({ queryKey: ['export-batches', id] });
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const download = useMutation({
    mutationFn: (b: ExportBatch) => downloadExportBatch(id, b.id),
    onSuccess: ({ blob, fileName }) => saveBlob(blob, fileName),
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const versions = useMemo(
    () => (templateDetail.data?.versions || []).filter((v) => ['published', 'active'].includes(v.status)),
    [templateDetail.data],
  );

  const exportColumns = [
    { title: '时间', dataIndex: 'created_at', width: 165, render: (v: string) => formatDate(v, true) },
    { title: '格式', dataIndex: 'export_format', width: 80, render: (v: string) => <Tag>{v.toUpperCase()}</Tag> },
    { title: '资料数', dataIndex: 'total_count', width: 90 },
    { title: '成功/失败', width: 110, render: (_: unknown, b: ExportBatch) => `${b.succeeded_count}/${b.failed_count}` },
    { title: '状态', dataIndex: 'status', width: 100, render: (v: string) => <Tag color={v === 'completed' ? 'green' : v === 'failed' ? 'red' : 'blue'}>{JOB_STATUS[v] || v}</Tag> },
    { title: '文件', dataIndex: 'file_name', ellipsis: true },
    {
      title: '操作', width: 110,
      render: (_: unknown, b: ExportBatch) => (
        <Button
          size="small" icon={<CloudDownloadOutlined />} loading={download.isPending}
          disabled={!['completed', 'partial_failed'].includes(b.status)}
          onClick={() => download.mutate(b)}
        >下载</Button>
      ),
    },
  ];

  return (
    <>
      <PageHeader title="批量编制与导出" subtitle="大批量任务在后台执行，可关闭页面后回到任务列表查看结果" />
      <ProjectTabs active="batches" />

      {entitlements.data && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message={`当前套餐：${entitlements.data.plan_name}（${entitlements.data.status}）`}
          description="批量生成/导出受套餐额度限制，超额时后端会返回明确提示。"
        />
      )}

      <Tabs
        items={[
          {
            key: 'generation',
            label: '批量编制',
            children: (
              <Row gutter={[16, 16]}>
                <Col xs={24} lg={9}>
                  <Card title="创建批量编制任务">
                    <Form layout="vertical" onFinish={(values) => gen.mutate(values)} initialValues={{ count: 5, title_start: 1 }}>
                      <Form.Item label="资料模板" required>
                        <Select
                          showSearch optionFilterProp="label" placeholder="选择已启用模板"
                          value={templateId} onChange={(v) => setTemplateId(v)}
                          options={(templates.data?.items || []).map((t) => ({ value: t.id, label: `${t.template_name}（${t.template_code}）` }))}
                        />
                      </Form.Item>
                      <Form.Item name="template_version_id" label="模板版本" rules={[{ required: true, message: '请选择模板版本' }]}>
                        <Select
                          placeholder={templateId ? '选择已发布版本' : '请先选择模板'}
                          options={versions.map((v) => ({ value: v.id, label: `V${v.version} · ${v.status}` }))}
                        />
                      </Form.Item>
                      <Row gutter={12}>
                        <Col span={12}>
                          <Form.Item name="count" label="生成数量" rules={[{ required: true }]}>
                            <InputNumber min={1} max={200} style={{ width: '100%' }} />
                          </Form.Item>
                        </Col>
                        <Col span={12}>
                          <Form.Item name="title_start" label="起始序号">
                            <InputNumber min={1} style={{ width: '100%' }} />
                          </Form.Item>
                        </Col>
                      </Row>
                      <Form.Item name="title_prefix" label="标题前缀">
                        <Input placeholder="例如：隐蔽工程验收记录-" maxLength={120} />
                      </Form.Item>
                      <Form.Item name="category_id" label="资料目录">
                        <Select allowClear placeholder="默认目录" options={(categories.data || []).map((c) => ({ value: c.id, label: c.name }))} />
                      </Form.Item>
                      <Form.Item name="common_data" label="公共字段（JSON）" tooltip={'写入所有新资料的字段，例如 {"施工单位":"某某公司"}'}>
                        <Input.TextArea rows={3} placeholder='{"字段名": "值"}' />
                      </Form.Item>
                      <Button type="primary" htmlType="submit" block icon={<PlayCircleOutlined />} loading={gen.isPending}>
                        创建并开始生成
                      </Button>
                    </Form>
                  </Card>
                </Col>
                <Col xs={24} lg={15}>
                  <SectionCard title="生成任务" bodyStyle={{ padding: 0 }}>
                    <Table<GenerationJob>
                      rowKey="id" size="small" loading={genJobs.isLoading}
                      dataSource={genJobs.data || []} pagination={{ pageSize: 8 }}
                      columns={[
                        { title: '时间', dataIndex: 'created_at', width: 160, render: (v: string) => formatDate(v, true) },
                        { title: '数量', dataIndex: 'total_count', width: 80 },
                        { title: '成功/失败', width: 100, render: (_: unknown, j: GenerationJob) => `${j.succeeded_count}/${j.failed_count}` },
                        { title: '状态', dataIndex: 'status', width: 100, render: (v: string) => <Tag color={v === 'completed' ? 'green' : v === 'failed' ? 'red' : 'blue'}>{JOB_STATUS[v] || v}</Tag> },
                        { title: '进度', dataIndex: 'progress', width: 90, render: (v: number) => `${v}%` },
                        {
                          title: '操作', width: 100,
                          render: (_: unknown, j: GenerationJob) => j.failed_count > 0
                            ? <Button size="small" icon={<ReloadOutlined />} onClick={async () => {
                                await productApi.retryGenerationJob(id, j.id);
                                message.success('已重新排队失败项');
                                queryClient.invalidateQueries({ queryKey: ['generation-jobs', id] });
                              }}>重试</Button>
                            : <Text type="secondary">—</Text>,
                        },
                      ]}
                    />
                  </SectionCard>
                </Col>
              </Row>
            ),
          },
          {
            key: 'export',
            label: '批量导出',
            children: (
              <Row gutter={[16, 16]}>
                <Col xs={24} lg={9}>
                  <Card title="创建批量导出">
                    <Form layout="vertical" onFinish={(values) => exp.mutate(values)} initialValues={{ export_format: 'pdf' }}>
                      <Form.Item name="export_format" label="导出格式" rules={[{ required: true }]}>
                        <Select options={[{ value: 'pdf', label: 'PDF' }, { value: 'xlsx', label: 'Excel' }]} />
                      </Form.Item>
                      <Form.Item name="status" label="按资料状态筛选">
                        <Select allowClear placeholder="全部状态" options={[
                          { value: 'draft', label: '待编制' }, { value: 'editing', label: '编制中' },
                          { value: 'completed', label: '已完成' }, { value: 'archived', label: '已归档' },
                        ]} />
                      </Form.Item>
                      <Form.Item name="category_id" label="按资料目录筛选">
                        <Select allowClear placeholder="全部目录" options={(categories.data || []).map((c) => ({ value: c.id, label: c.name }))} />
                      </Form.Item>
                      <Form.Item name="document_ids" label="指定资料（可选）">
                        <Select mode="multiple" allowClear placeholder="不选则按筛选条件导出全部"
                          options={(docs.data?.items || []).map((d) => ({ value: d.id, label: d.title }))} />
                      </Form.Item>
                      <Button type="primary" htmlType="submit" block icon={<CloudDownloadOutlined />} loading={exp.isPending}>
                        创建并开始打包
                      </Button>
                    </Form>
                  </Card>
                </Col>
                <Col xs={24} lg={15}>
                  <SectionCard title="导出任务" bodyStyle={{ padding: 0 }}>
                    <Table<ExportBatch>
                      rowKey="id" size="small" loading={exportBatches.isLoading}
                      dataSource={exportBatches.data || []} pagination={{ pageSize: 8 }}
                      columns={exportColumns} scroll={{ x: 760 }}
                    />
                  </SectionCard>
                </Col>
              </Row>
            ),
          },
        ]}
      />
    </>
  );
}
