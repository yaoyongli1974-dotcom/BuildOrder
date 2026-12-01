import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Card, Descriptions, Form, Modal, Progress, Select, Space, Table, Tag, Typography, message,
} from 'antd';
import { useParams } from 'react-router-dom';
import { documentsApi } from '../api/documents';
import { templatesApi } from '../api/templates';
import { getErrorMessage } from '../api/client';
import { ErrorState, LoadingState, PageHeader, ProjectTabs } from '../components';
import { formatDate } from '../utils/format';
import type { BatchAssessment, MigrationJob, MigrationJobItem } from '../types/api';

const { Text } = Typography;

const STATUS_COLORS: Record<string, string> = {
  queued: 'blue', running: 'processing', completed: 'green', partial_failed: 'orange',
  failed: 'red', cancelled: 'default', succeeded: 'green', skipped: 'default',
  conflict: 'orange', pending: 'blue',
};

export function MigrationJobsPage() {
  const { id = '' } = useParams();
  const queryClient = useQueryClient();
  const [form] = Form.useForm<{
    template_id: string;
    target_template_version_id: string;
    document_ids?: string[];
  }>();
  const [assessment, setAssessment] = useState<BatchAssessment | null>(null);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [selectedTemplate, setSelectedTemplate] = useState<string>();

  const templates = useQuery({
    queryKey: ['templates', 'migration-targets'],
    queryFn: () => templatesApi.list({ page: 1, page_size: 100, status: 'published' }),
  });
  const templateDetail = useQuery({
    queryKey: ['template', selectedTemplate, 'migration'],
    queryFn: () => templatesApi.get(selectedTemplate!),
    enabled: Boolean(selectedTemplate),
  });
  const documents = useQuery({
    queryKey: ['documents', id, 'migration-jobs'],
    queryFn: () => documentsApi.list(id, { page: 1, page_size: 200 }),
  });
  const jobs = useQuery({
    queryKey: ['migration-jobs', id],
    queryFn: () => documentsApi.migrationJobs(id),
    refetchInterval: (query) => (query.state.data || []).some(
      (job) => job.status === 'running' || job.status === 'queued',
    ) ? 3000 : false,
  });
  const detail = useQuery({
    queryKey: ['migration-job', detailId],
    queryFn: () => documentsApi.migrationJob(detailId!, 1, 200),
    enabled: Boolean(detailId),
    refetchInterval: (query) => query.state.data?.job.status === 'running' ? 3000 : false,
  });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['migration-jobs', id] });
    if (detailId) queryClient.invalidateQueries({ queryKey: ['migration-job', detailId] });
  };

  const assess = useMutation({
    mutationFn: async () => {
      const values = await form.validateFields(['target_template_version_id', 'document_ids']);
      return documentsApi.assessBatch(id, {
        target_template_version_id: values.target_template_version_id,
        document_ids: values.document_ids,
      });
    },
    onSuccess: (data) => { setAssessment(data); message.success('只读评估完成'); },
    onError: (error) => message.error(getErrorMessage(error)),
  });
  const createJob = useMutation({
    mutationFn: async () => {
      const values = await form.validateFields(['target_template_version_id', 'document_ids']);
      return documentsApi.createMigrationJob(id, {
        target_template_version_id: values.target_template_version_id,
        document_ids: values.document_ids,
        idempotency_key: `batch-${id}-${values.target_template_version_id}-${Date.now()}`,
        auto_start: true,
      });
    },
    onSuccess: (result) => {
      message.success('迁移任务已创建并开始执行');
      setDetailId(result.job.id);
      refresh();
    },
    onError: (error) => message.error(getErrorMessage(error)),
  });
  const runJob = useMutation({
    mutationFn: (jobId: string) => documentsApi.runMigrationJob(jobId),
    onSuccess: () => { message.success('任务已执行'); refresh(); },
    onError: (error) => message.error(getErrorMessage(error)),
  });
  const retryJob = useMutation({
    mutationFn: (jobId: string) => documentsApi.retryMigrationJob(jobId),
    onSuccess: () => { message.success('已重置失败资料'); refresh(); },
    onError: (error) => message.error(getErrorMessage(error)),
  });
  const cancelJob = useMutation({
    mutationFn: (jobId: string) => documentsApi.cancelMigrationJob(jobId),
    onSuccess: () => { message.success('任务已取消'); refresh(); },
    onError: (error) => message.error(getErrorMessage(error)),
  });

  const targetVersions = useMemo(
    () => (templateDetail.data?.versions || []).filter(
      (version) => version.status === 'published' || version.status === 'active'),
    [templateDetail.data],
  );

  if (jobs.isLoading && !jobs.data) return <LoadingState />;
  if (jobs.isError) return <ErrorState message="迁移任务加载失败" onRetry={() => jobs.refetch()} />;

  return (
    <>
      <PageHeader
        title="批量模板迁移"
        subtitle="跨模板/跨版本只读评估、持久化任务、逐资料失败隔离与恢复"
        backTo={`/projects/${id}`}
      />
      <ProjectTabs active="migration-jobs" />
      <Card title="迁移评估与任务" style={{ marginBottom: 16 }}>
        <Form form={form} layout="vertical" requiredMark={false}>
          <Space wrap align="end" style={{ width: '100%' }}>
            <Form.Item label="目标模板" name="template_id" rules={[{ required: true, message: '请选择目标模板' }]}
              style={{ minWidth: 260 }}>
              <Select
                showSearch optionFilterProp="label"
                options={(templates.data?.items || []).map((item) => ({
                  value: item.id, label: `${item.template_name}（${item.template_code}）`,
                }))}
                onChange={(value) => {
                  setSelectedTemplate(value);
                  form.setFieldsValue({ target_template_version_id: undefined });
                  setAssessment(null);
                }}
              />
            </Form.Item>
            <Form.Item label="目标版本" name="target_template_version_id"
              rules={[{ required: true, message: '请选择目标版本' }]} style={{ minWidth: 180 }}>
              <Select options={targetVersions.map((version) => ({
                value: version.id, label: `V${version.version}`,
              }))} />
            </Form.Item>
            <Form.Item label="资料范围（留空=全工程）" name="document_ids" style={{ minWidth: 360 }}>
              <Select mode="multiple" allowClear optionFilterProp="label" maxTagCount="responsive"
                options={(documents.data?.items || []).map((doc) => ({
                  value: doc.id, label: doc.title,
                }))} />
            </Form.Item>
            <Form.Item>
              <Space>
                <Button onClick={() => assess.mutate()} loading={assess.isPending}>只读评估</Button>
                <Button type="primary" onClick={() => createJob.mutate()} loading={createJob.isPending}>创建迁移任务</Button>
              </Space>
            </Form.Item>
          </Space>
        </Form>

        {assessment && (
          <div style={{ marginTop: 8 }}>
            <Alert
              type={assessment.summary.blocked ? 'warning' : 'success'}
              showIcon
              message={`评估 ${assessment.summary.total} 份：可迁移 ${assessment.summary.migratable}，需人工 ${assessment.summary.needs_manual}，阻断 ${assessment.summary.blocked}，已在目标版本 ${assessment.summary.already_current}`}
              description={`字段映射 ${assessment.summary.field_mappings} 项 · 类型转换 ${assessment.summary.type_conversions} 项 · 冲突 ${assessment.summary.conflicts} · 校验错误 ${assessment.summary.validation_errors} · 预计 ${assessment.summary.estimated_seconds}s / ${assessment.summary.estimated_cells} 单元格`}
            />
            <Table
              style={{ marginTop: 12 }}
              rowKey="document_id"
              size="small"
              dataSource={assessment.items}
              pagination={{ pageSize: 10 }}
              columns={[
                { title: '资料', dataIndex: 'title' },
                { title: '结果', dataIndex: 'status', width: 120, render: (value: string) => (
                  <Tag color={STATUS_COLORS[value] || 'default'}>{value}</Tag>
                ) },
                { title: '风险/阻断', key: 'risk', render: (_, record) => {
                  const conflicts = (record.conflicts as unknown[] | undefined)?.length || 0;
                  const errors = (record.errors as unknown[] | undefined)?.length || 0;
                  const lost = (record.lost_cells as unknown[] | undefined)?.length || 0;
                  return <Text type={conflicts + errors + lost ? 'danger' : 'secondary'}>
                    冲突 {conflicts} · 错误 {errors} · 丢失单元格 {lost}
                  </Text>;
                } },
                { title: '说明', key: 'reason', render: (_, record) => String(record.reason || record.error || '—') },
              ]}
            />
          </div>
        )}
      </Card>

      <Card title="迁移任务">
        <Table<MigrationJob>
          rowKey="id"
          dataSource={jobs.data || []}
          pagination={{ pageSize: 10 }}
          onRow={(record) => ({ onClick: () => setDetailId(record.id) })}
          columns={[
            { title: '任务', dataIndex: 'id', width: 110, render: (value: string) => <Text code>{value.slice(0, 8)}</Text> },
            { title: '状态', dataIndex: 'status', width: 120, render: (value: string) => (
              <Tag color={STATUS_COLORS[value] || 'default'}>{value}</Tag>
            ) },
            { title: '进度', key: 'progress', width: 180, render: (_, record) => (
              <Progress percent={record.progress} size="small" status={record.status === 'failed' ? 'exception' : undefined} />
            ) },
            { title: '成功/失败/冲突/跳过', key: 'counts', render: (_, record) =>
              `${record.succeeded_count} / ${record.failed_count} / ${record.conflict_count} / ${record.skipped_count}` },
            { title: '创建时间', dataIndex: 'created_at', width: 170, render: (value: string) => formatDate(value, true) },
            { title: '操作', key: 'actions', width: 220, render: (_, record) => (
              <Space onClick={(event) => event.stopPropagation()}>
                {(record.status === 'queued' || record.status === 'failed' || record.status === 'partial_failed') && (
                  <Button size="small" onClick={() => runJob.mutate(record.id)}>执行/恢复</Button>
                )}
                {(record.status === 'failed' || record.status === 'partial_failed' || record.status === 'cancelled') && (
                  <Button size="small" onClick={() => retryJob.mutate(record.id)}>重试</Button>
                )}
                {!['completed', 'failed', 'cancelled'].includes(record.status) && (
                  <Button size="small" danger onClick={() => cancelJob.mutate(record.id)}>取消</Button>
                )}
              </Space>
            ) },
          ]}
        />
      </Card>

      <Modal
        title={`迁移任务 ${detailId?.slice(0, 8) || ''}`}
        open={Boolean(detailId)}
        onCancel={() => setDetailId(null)}
        footer={null}
        width={960}
        destroyOnHidden
      >
        {detail.data ? (
          <>
            <Descriptions size="small" bordered column={3} style={{ marginBottom: 12 }}>
              <Descriptions.Item label="状态"><Tag color={STATUS_COLORS[detail.data.job.status]}>{detail.data.job.status}</Tag></Descriptions.Item>
              <Descriptions.Item label="进度"><Progress percent={detail.data.job.progress} size="small" /></Descriptions.Item>
              <Descriptions.Item label="总数">{detail.data.job.total_count}</Descriptions.Item>
              <Descriptions.Item label="成功">{detail.data.job.succeeded_count}</Descriptions.Item>
              <Descriptions.Item label="失败">{detail.data.job.failed_count}</Descriptions.Item>
              <Descriptions.Item label="冲突">{detail.data.job.conflict_count}</Descriptions.Item>
              <Descriptions.Item label="跳过">{detail.data.job.skipped_count}</Descriptions.Item>
              <Descriptions.Item label="取消">{detail.data.job.cancelled_count}</Descriptions.Item>
              <Descriptions.Item label="错误">{detail.data.job.error || '—'}</Descriptions.Item>
            </Descriptions>
            <Table<MigrationJobItem>
              rowKey="id"
              size="small"
              dataSource={detail.data.items}
              pagination={false}
              columns={[
                { title: '资料', dataIndex: 'document_title' },
                { title: '版本', dataIndex: 'document_version', width: 80 },
                { title: '结果', dataIndex: 'status', width: 110, render: (value: string) => (
                  <Tag color={STATUS_COLORS[value] || 'default'}>{value}</Tag>
                ) },
                { title: '尝试', dataIndex: 'attempt_count', width: 70 },
                { title: '错误', key: 'error', render: (_, record) =>
                  record.error_code ? `${record.error_code}: ${record.error_message}` : '—' },
              ]}
            />
          </>
        ) : <LoadingState />}
      </Modal>
    </>
  );
}
