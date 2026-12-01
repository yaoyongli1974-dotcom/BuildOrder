import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Col, Row, Select, Space, Statistic, Table, Tag, Typography, message } from 'antd';
import { CheckCircleOutlined, SafetyCertificateOutlined, WarningOutlined } from '@ant-design/icons';
import { useParams } from 'react-router-dom';
import { categoriesApi } from '../api/documents';
import { productApi, type QualityIssue, type QualityRun } from '../api/product';
import { getErrorMessage } from '../api/client';
import { PageHeader, ProjectTabs } from '../components';
import { ErrorState, LoadingState, SectionCard } from '../components/ui';
import { formatDate } from '../utils/format';

const { Text } = Typography;

const SEVERITY: Record<string, { color: string; label: string }> = {
  error: { color: 'red', label: '错误' },
  warning: { color: 'gold', label: '警告' },
  info: { color: 'blue', label: '提示' },
};

export function QualityCenterPage() {
  const { id = '' } = useParams();
  const queryClient = useQueryClient();
  const [categoryId, setCategoryId] = useState<string>();
  const [severity, setSeverity] = useState<string>();

  const summary = useQuery({ queryKey: ['quality-summary', id], queryFn: () => productApi.qualitySummary(id) });
  const issues = useQuery({
    queryKey: ['quality-issues', id, severity],
    queryFn: () => productApi.qualityIssues(id, { severity, status: 'open' }),
  });
  const runs = useQuery({ queryKey: ['quality-runs', id], queryFn: () => productApi.qualityRuns(id) });
  const categories = useQuery({ queryKey: ['categories', id], queryFn: () => categoriesApi.list(id) });

  const check = useMutation({
    mutationFn: () => productApi.qualityCheck(id, categoryId ? { category_id: categoryId } : {}),
    onSuccess: (result) => {
      message.success(`检查完成：${result.run.checked_count} 份资料，发现 ${result.issues.length} 个问题`);
      queryClient.invalidateQueries({ queryKey: ['quality-issues', id] });
      queryClient.invalidateQueries({ queryKey: ['quality-runs', id] });
      queryClient.invalidateQueries({ queryKey: ['quality-summary', id] });
      queryClient.invalidateQueries({ queryKey: ['workbench', id] });
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const resolve = useMutation({
    mutationFn: (issueId: string) => productApi.resolveIssue(id, issueId),
    onSuccess: () => {
      message.success('已标记为处理');
      queryClient.invalidateQueries({ queryKey: ['quality-issues', id] });
      queryClient.invalidateQueries({ queryKey: ['quality-summary', id] });
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  if (summary.isLoading) return <LoadingState />;
  if (summary.isError) return <ErrorState message="质量检查数据加载失败" onRetry={() => summary.refetch()} />;
  const open = summary.data?.open_by_severity || {};

  return (
    <>
      <PageHeader
        title="资料质量检查"
        subtitle="规则引擎基于模板字段、表格规则与工程资料关联关系检查；结果仅用于辅助人工复核"
        extra={
          <Space wrap>
            <Select
              allowClear
              placeholder="全部资料目录"
              style={{ width: 200 }}
              value={categoryId}
              onChange={setCategoryId}
              options={(categories.data || []).map((c) => ({ value: c.id, label: c.name }))}
            />
            <Button type="primary" icon={<SafetyCertificateOutlined />} loading={check.isPending} onClick={() => check.mutate()}>
              执行检查
            </Button>
          </Space>
        }
      />
      <ProjectTabs active="quality" />

      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        <Col xs={8}><Card><Statistic title="错误" value={open.error ?? 0} valueStyle={{ color: '#cf1322' }} prefix={<WarningOutlined />} /></Card></Col>
        <Col xs={8}><Card><Statistic title="警告" value={open.warning ?? 0} valueStyle={{ color: '#d48806' }} /></Card></Col>
        <Col xs={8}><Card><Statistic title="已处理" value={summary.data?.resolved_count ?? 0} prefix={<CheckCircleOutlined />} /></Card></Col>
      </Row>

      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="检查结论不等于合规认定"
        description="质量检查基于可配置规则与资料数据，不能替代注册执业人员、监理或主管部门的法定审查。"
      />

      <SectionCard
        title={`待处理问题（${issues.data?.length ?? 0}）`}
        extra={
          <Select
            allowClear
            placeholder="全部级别"
            style={{ width: 130 }}
            value={severity}
            onChange={setSeverity}
            options={Object.entries(SEVERITY).map(([value, v]) => ({ value, label: v.label }))}
          />
        }
        bodyStyle={{ padding: 0 }}
      >
        <Table<QualityIssue>
          rowKey="id"
          size="small"
          loading={issues.isLoading}
          dataSource={issues.data || []}
          pagination={{ pageSize: 20 }}
          scroll={{ x: 1000 }}
          columns={[
            { title: '级别', dataIndex: 'severity', width: 90, render: (v: string) => <Tag color={SEVERITY[v]?.color}>{SEVERITY[v]?.label || v}</Tag> },
            { title: '资料', dataIndex: 'document_title', width: 200, ellipsis: true },
            { title: '规则', dataIndex: 'rule_name', width: 180, render: (v: string, row) => <Space direction="vertical" size={0}><Text>{v}</Text><Text type="secondary" className="mono-xs">{row.rule_code}</Text></Space> },
            { title: '问题', dataIndex: 'message', ellipsis: true },
            { title: '修复建议', dataIndex: 'suggestion', ellipsis: true },
            { title: '发现时间', dataIndex: 'created_at', width: 160, render: (v: string) => formatDate(v, true) },
            {
              title: '操作', width: 100,
              render: (_, row) => <Button size="small" loading={resolve.isPending} onClick={() => resolve.mutate(row.id)}>标记处理</Button>,
            },
          ]}
        />
      </SectionCard>

      <SectionCard title="检查历史" bodyStyle={{ padding: 0 }}>
        <Table<QualityRun>
          rowKey="id"
          size="small"
          loading={runs.isLoading}
          dataSource={runs.data || []}
          pagination={{ pageSize: 10 }}
          columns={[
            { title: '检查时间', dataIndex: 'created_at', render: (v: string) => formatDate(v, true) },
            { title: '范围', dataIndex: 'scope', width: 100 },
            { title: '资料数', dataIndex: 'checked_count', width: 90 },
            { title: '错误', dataIndex: 'error_count', width: 80 },
            { title: '警告', dataIndex: 'warning_count', width: 80 },
            { title: '提示', dataIndex: 'info_count', width: 80 },
            { title: '规则版本', dataIndex: 'rule_version', width: 110 },
          ]}
        />
      </SectionCard>
    </>
  );
}
