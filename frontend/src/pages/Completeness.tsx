import { useState } from 'react'
import { Button, Select, Space, Statistic, Table, Tag } from 'antd'
import { CheckCircleOutlined, ReloadOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import { EmptyState, ErrorState, LoadingState, PageHeader, ProjectTabs } from '../components'
import { getErrorMessage } from '../api/client'
import { plansApi } from '../api/plans'
import { completenessApi, type CompletenessIssue } from '../api/relations'

const RULE_LABEL: Record<string, string> = {
  plan_missing: '计划缺项',
  unscheduled_document: '计划外资料',
  broken_link: '必填关联缺失',
  consistency_conflict: '部位不一致',
}

const SEVERITY_META: Record<string, { color: string; text: string }> = {
  error: { color: 'red', text: '错误' },
  warning: { color: 'orange', text: '警告' },
  info: { color: 'blue', text: '提示' },
}

export default function CompletenessPage() {
  const { id: projectId = '' } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [planId, setPlanId] = useState<string | undefined>()

  const plansQuery = useQuery({
    queryKey: ['plans', projectId],
    queryFn: () => plansApi.list(projectId),
    enabled: Boolean(projectId),
  })

  const runsQuery = useQuery({
    queryKey: ['completeness-runs', projectId],
    queryFn: () => completenessApi.runs(projectId),
    enabled: Boolean(projectId),
  })

  const checkMutation = useMutation({
    mutationFn: () => completenessApi.check(projectId, planId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['completeness-runs', projectId] })
    },
  })

  const result = checkMutation.data ?? null
  const issues = result?.issues ?? []

  const columns = [
    {
      title: '级别',
      dataIndex: 'severity',
      width: 80,
      render: (v: string) => {
        const meta = SEVERITY_META[v] ?? { color: 'default', text: v }
        return <Tag color={meta.color}>{meta.text}</Tag>
      },
    },
    {
      title: '问题类型',
      dataIndex: 'rule_code',
      width: 140,
      render: (v: string) => RULE_LABEL[v] ?? v,
    },
    { title: '资料', dataIndex: 'document_title', width: 200, render: (v?: string) => v || '—' },
    { title: '说明', dataIndex: 'message' },
    { title: '建议', dataIndex: 'suggestion', render: (v?: string) => v || '—' },
    {
      title: '操作',
      width: 100,
      render: (_: unknown, row: CompletenessIssue) =>
        row.document_id ? (
          <Button type="link" size="small" onClick={() => navigate(`/documents/${row.document_id}/edit`)}>
            打开资料
          </Button>
        ) : (
          '—'
        ),
    },
  ]

  return (
    <div>
      <PageHeader
        title="完整性检查"
        subtitle="以资料计划为基准，检查缺项、计划外资料、必填关联缺失与部位不一致。结果写入质量检查记录，可追溯。"
        extra={
          <Space>
            <Select
              allowClear
              style={{ width: 220 }}
              placeholder="全部计划"
              value={planId}
              onChange={setPlanId}
              options={(plansQuery.data ?? []).map((p) => ({
                value: p.id,
                label: `${p.code} v${p.version}`,
              }))}
            />
            <Button
              type="primary"
              icon={<CheckCircleOutlined />}
              loading={checkMutation.isPending}
              onClick={() => checkMutation.mutate()}
            >
              执行检查
            </Button>
            <Button icon={<ReloadOutlined />} onClick={() => void runsQuery.refetch()}>刷新历史</Button>
          </Space>
        }
      />
      <ProjectTabs active="completeness" />

      {checkMutation.isError && (
        <ErrorState
          message={getErrorMessage(checkMutation.error)}
          onRetry={() => checkMutation.mutate()}
        />
      )}

      {checkMutation.isPending && <LoadingState />}

      {result && (
        <>
          <Space size="large" style={{ margin: '12px 0 16px' }}>
            <Statistic title="检查资料" value={result.run.checked_count} />
            <Statistic title="错误" value={result.run.error_count} valueStyle={{ color: '#cf1322' }} />
            <Statistic title="警告" value={result.run.warning_count} valueStyle={{ color: '#d46b08' }} />
            <Statistic title="提示" value={result.run.info_count} valueStyle={{ color: '#0958d9' }} />
          </Space>

          {issues.length === 0 ? (
            <EmptyState description="未发现完整性问题。注意：这仅代表当前规则集通过，不代表验收合格。" />
          ) : (
            <Table
              rowKey="id"
              size="small"
              dataSource={issues}
              columns={columns as never}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
            />
          )}
        </>
      )}

      {!result && !checkMutation.isPending && (
        <EmptyState description="尚未执行检查。选择计划后点击「执行检查」，系统将按计划项与必填关联生成缺项清单。" />
      )}

      <div style={{ marginTop: 24 }}>
        <h4>检查历史</h4>
        <Table
          rowKey="id"
          size="small"
          loading={runsQuery.isLoading}
          dataSource={runsQuery.data ?? []}
          pagination={false}
          columns={[
            { title: '时间', dataIndex: 'created_at', width: 200 },
            { title: '状态', dataIndex: 'status', width: 100 },
            { title: '错误', dataIndex: 'error', width: 80 },
            { title: '警告', dataIndex: 'warning', width: 80 },
            { title: '提示', dataIndex: 'info', width: 80 },
            { title: '检查资料数', dataIndex: 'checked', width: 110 },
          ]}
        />
      </div>
    </div>
  )
}
