import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Alert, Button, Card, Descriptions, Input, Progress, Space, Statistic, Table, Tabs, Tag, Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ReloadOutlined, SearchOutlined } from '@ant-design/icons';
import { useParams } from 'react-router-dom';
import {
  assistApi,
  type AssistBudget,
  type AssistUsageItem,
  type ClauseItem,
  type ClauseQueryParams,
  type ExplanationItem,
  type TemplateCandidate,
  type TemplateRecommendationItem,
} from '../api/assist';
import { getErrorMessage } from '../api/client';
import {
  EmptyState, ErrorState, Hint, LoadingState, PageHeader, ProjectTabs,
} from '../components';

const { Text, Paragraph } = Typography;

const RULE_LABEL: Record<string, string> = {
  plan_missing: '计划缺项',
  unscheduled_document: '计划外资料',
  broken_link: '必填关联缺失',
  consistency_conflict: '部位不一致',
};

const CONFLICT_RULES = new Set(['consistency_conflict', 'broken_link']);

const SCOPE_LABEL: Record<string, string> = {
  global: '全局',
  user: '用户',
  organization: '企业',
};

/** 金额口径：micro-cents，1 元 = 100 分 = 100_000_000 micros。 */
const MICROS_PER_YUAN = 100_000_000;

function formatMicros(value: number): string {
  return `¥${(value / MICROS_PER_YUAN).toFixed(2)}`;
}

function RulesBadge() {
  return <Tag color="blue">规则推导，非 AI 生成</Tag>;
}

function RenderCandidates({ candidates }: { candidates: TemplateCandidate[] }) {
  if (!candidates.length) return <Text type="secondary">无候选</Text>;
  return (
    <Space direction="vertical" size={2} style={{ display: 'flex' }}>
      {candidates.map((item) => (
        <div key={item.template_code}>
          <Text code>{item.template_code}</Text>{' '}
          <Text>{item.template_name}</Text>{' '}
          <Tag color="blue">{item.score} 分</Tag>
          <Text type="secondary">{item.match_reason}</Text>
        </div>
      ))}
    </Space>
  );
}

const TEMPLATE_COLUMNS: ColumnsType<TemplateRecommendationItem> = [
  { title: '目录编码', dataIndex: 'category_code', width: 140 },
  { title: '资料名称', dataIndex: 'category_name', width: 180, render: (v?: string) => v || '—' },
  {
    title: '当前模板',
    dataIndex: 'current_template_code',
    width: 150,
    render: (v?: string) => v || '—',
  },
  {
    title: '推荐候选',
    dataIndex: 'candidates',
    render: (candidates: TemplateCandidate[]) => <RenderCandidates candidates={candidates} />,
  },
  {
    title: '说明',
    dataIndex: 'note',
    width: 220,
    render: (v?: string) => v || '—',
  },
];

function TemplateTab({ projectId }: { projectId: string }) {
  const query = useQuery({
    queryKey: ['assist-template-recommendations', projectId],
    queryFn: () => assistApi.templateRecommendations(projectId),
    enabled: Boolean(projectId),
  });

  if (query.isPending) return <LoadingState />;
  if (query.isError) {
    return <ErrorState message={getErrorMessage(query.error)} onRetry={() => void query.refetch()} />;
  }
  const data = query.data;

  return (
    <Card
      title="模板推荐"
      extra={
        <Space>
          <RulesBadge />
          <Button size="small" icon={<ReloadOutlined />} onClick={() => void query.refetch()}>
            刷新
          </Button>
        </Space>
      }
    >
      <Hint>
        按专业、名称与标准编码对计划项做规则匹配，仅列出尚未关联有效模板的计划项。
      </Hint>
      <div style={{ marginTop: 12 }}>
        {!data || data.total === 0 ? (
          <EmptyState description="模板库无匹配项，需先创建或关联模板" />
        ) : (
          <Table
            rowKey={(row) => row.plan_item_id || row.category_code}
            size="small"
            dataSource={data.items}
            columns={TEMPLATE_COLUMNS}
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
          />
        )}
      </div>
    </Card>
  );
}

function ExplanationTab({ projectId, kind }: { projectId: string; kind: 'explanations' | 'conflicts' }) {
  const query = useQuery({
    queryKey: ['assist', kind, projectId],
    queryFn: () =>
      kind === 'explanations'
        ? assistApi.explanations(projectId)
        : assistApi.conflicts(projectId),
    enabled: Boolean(projectId),
  });

  if (query.isPending) return <LoadingState />;
  if (query.isError) {
    return <ErrorState message={getErrorMessage(query.error)} onRetry={() => void query.refetch()} />;
  }
  const data = query.data;
  const items = (data?.items ?? []).filter(
    (item) => kind === 'explanations' || CONFLICT_RULES.has(item.rule_code),
  );

  const columns: ColumnsType<ExplanationItem> = [
    {
      title: '规则类型',
      dataIndex: 'rule_code',
      width: 140,
      render: (v: string) => <Tag color="geekblue">{RULE_LABEL[v] || v}</Tag>,
    },
    {
      title: '资料',
      dataIndex: 'document_title',
      width: 200,
      render: (v: string | null | undefined, row) => v || row.location_name || '—',
    },
    { title: '解释', dataIndex: 'explanation' },
    { title: '建议动作', dataIndex: 'action', width: 320 },
    {
      title: '依据（basis）',
      dataIndex: 'basis',
      width: 260,
      render: (v: string) => <Text code>{v}</Text>,
    },
  ];

  return (
    <Card
      title={kind === 'explanations' ? '缺项解释' : '冲突检查'}
      extra={
        <Space>
          <RulesBadge />
          <Button size="small" icon={<ReloadOutlined />} onClick={() => void query.refetch()}>
            重新推导
          </Button>
        </Space>
      }
    >
      <Descriptions size="small" column={2} style={{ marginBottom: 12 }}>
        <Descriptions.Item label="检查批次（run）">
          <Text code>{data?.run_id || '—'}</Text>
        </Descriptions.Item>
        <Descriptions.Item label="规则版本">
          <Tag color="purple">completeness v{data?.rule_version || '—'}</Tag>
        </Descriptions.Item>
      </Descriptions>
      {kind === 'conflicts' && (
        <Hint>仅展示「部位不一致」与「必填关联缺失」两类冲突，其余缺项请查看「缺项解释」。</Hint>
      )}
      <div style={{ marginTop: 12 }}>
        {items.length === 0 ? (
          <EmptyState
            description={
              kind === 'explanations'
                ? '当前规则集未发现缺项。注意：这不代表资料已验收合格。'
                : '未发现部位不一致或必填关联缺失。'
            }
          />
        ) : (
          <Table
            rowKey={(row, index) => `${row.rule_code}-${row.document_id || index}`}
            size="small"
            dataSource={items}
            columns={columns}
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
          />
        )}
      </div>
    </Card>
  );
}

const CLAUSE_COLUMNS: ColumnsType<ClauseItem> = [
  { title: '标准编码', dataIndex: 'code', width: 150 },
  { title: '条文号', dataIndex: 'clause_no', width: 110 },
  { title: '标题', dataIndex: 'title', width: 220, render: (v?: string) => v || '—' },
  {
    title: '条文原文',
    dataIndex: 'content',
    render: (v: string) => (
      <Paragraph style={{ marginBottom: 0, whiteSpace: 'pre-wrap' }}>{v}</Paragraph>
    ),
  },
  { title: '出处', dataIndex: 'source_document', width: 220, render: (v?: string) => v || '—' },
  { title: '版本', dataIndex: 'version', width: 90, render: (v?: string) => v || '—' },
  {
    title: '链接',
    dataIndex: 'source_url',
    width: 90,
    render: (v?: string) =>
      v ? (
        <a href={v} target="_blank" rel="noreferrer">
          打开
        </a>
      ) : (
        '—'
      ),
  },
];

function ClauseTab({ projectId }: { projectId: string }) {
  const [code, setCode] = useState('');
  const [clauseNo, setClauseNo] = useState('');
  const [keyword, setKeyword] = useState('');
  const [params, setParams] = useState<ClauseQueryParams | null>(null);

  const query = useQuery({
    queryKey: ['assist-clauses', projectId, params],
    queryFn: () => assistApi.clauses(projectId, params ?? {}),
    enabled: Boolean(projectId) && params !== null,
  });

  const submit = () => {
    const next: ClauseQueryParams = {};
    if (code.trim()) next.code = code.trim();
    if (clauseNo.trim()) next.clause_no = clauseNo.trim();
    if (keyword.trim()) next.q = keyword.trim();
    setParams(next);
  };

  const data = query.data;

  return (
    <Card title="条文查询" extra={<RulesBadge />}>
      <Space wrap>
        <Input
          allowClear
          style={{ width: 220 }}
          placeholder="标准编码，如 GB 50300"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          onPressEnter={submit}
        />
        <Input
          allowClear
          style={{ width: 180 }}
          placeholder="条文号，如 5.0.1"
          value={clauseNo}
          onChange={(e) => setClauseNo(e.target.value)}
          onPressEnter={submit}
        />
        <Input
          allowClear
          style={{ width: 240 }}
          placeholder="关键词"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          onPressEnter={submit}
        />
        <Button type="primary" icon={<SearchOutlined />} onClick={submit}>
          查询
        </Button>
      </Space>

      {data && (
        <Alert
          style={{ marginTop: 16 }}
          type="warning"
          showIcon
          message="免责声明（原文）"
          description={data.disclaimer}
        />
      )}

      <div style={{ marginTop: 16 }}>
        {query.isPending && params !== null && <LoadingState />}
        {query.isError && (
          <ErrorState message={getErrorMessage(query.error)} onRetry={() => void query.refetch()} />
        )}
        {!query.isFetching && !data && <EmptyState description="输入标准编码、条文号或关键词后查询条文原文。" />}
        {data && data.total === 0 && <EmptyState description="未查询到条文；请先导入条文库。" />}
        {data && data.total > 0 && (
          <Table
            rowKey={(row) => `${row.code}-${row.clause_no}`}
            size="small"
            dataSource={data.items}
            columns={CLAUSE_COLUMNS}
            pagination={{ pageSize: 10, hideOnSinglePage: true }}
            scroll={{ x: 1200 }}
          />
        )}
      </div>
    </Card>
  );
}

const BUDGET_COLUMNS: ColumnsType<AssistBudget> = [
  {
    title: '范围',
    dataIndex: 'scope_type',
    width: 170,
    render: (v: string, row) => (
      <Space size={4}>
        <Tag>{SCOPE_LABEL[v] || v}</Tag>
        <Text type="secondary">{row.scope_id || '—'}</Text>
      </Space>
    ),
  },
  { title: '周期', dataIndex: 'period', width: 110 },
  { title: '起始', dataIndex: 'period_start', width: 130 },
  {
    title: '额度',
    dataIndex: 'limit_micros',
    width: 130,
    align: 'right',
    render: (v: number) => formatMicros(v || 0),
  },
  {
    title: '已用',
    dataIndex: 'used_micros',
    width: 130,
    align: 'right',
    render: (v: number) => formatMicros(v || 0),
  },
  {
    title: '预留',
    dataIndex: 'reserved_micros',
    width: 130,
    align: 'right',
    render: (v: number) => formatMicros(v || 0),
  },
  {
    title: '使用率',
    width: 180,
    render: (_: unknown, row) => {
      const rate = row.limit_micros > 0 ? (row.used_micros + row.reserved_micros) / row.limit_micros : 0;
      return <Progress percent={Math.min(100, Math.round(rate * 1000) / 10)} size="small" />;
    },
  },
];

const USAGE_COLUMNS: ColumnsType<AssistUsageItem> = [
  { title: '供应商', dataIndex: 'provider', width: 140, render: (v?: string) => v || '—' },
  { title: '模型', dataIndex: 'model', width: 180, render: (v?: string) => v || '—' },
  { title: '状态', dataIndex: 'status', width: 110 },
  { title: '调用次数', dataIndex: 'calls', width: 100, align: 'right' },
  { title: '输入 Token', dataIndex: 'input_tokens', width: 130, align: 'right' },
  { title: '输出 Token', dataIndex: 'output_tokens', width: 130, align: 'right' },
  {
    title: '费用',
    dataIndex: 'cost_micros',
    width: 140,
    align: 'right',
    render: (v: number) => formatMicros(v || 0),
  },
];

function UsageTab({ projectId }: { projectId: string }) {
  const query = useQuery({
    queryKey: ['assist-usage', projectId],
    queryFn: () => assistApi.usage(projectId),
    enabled: Boolean(projectId),
  });

  if (query.isPending) return <LoadingState />;
  if (query.isError) {
    return <ErrorState message={getErrorMessage(query.error)} onRetry={() => void query.refetch()} />;
  }
  const data = query.data;
  const usage = data.usage;

  return (
    <Space direction="vertical" size={16} style={{ display: 'flex' }}>
      <Card
        title="用量汇总"
        extra={
          <Space>
            <RulesBadge />
            <Button size="small" icon={<ReloadOutlined />} onClick={() => void query.refetch()}>
              刷新
            </Button>
          </Space>
        }
      >
        <Space size={48} wrap>
          <Statistic title="调用次数" value={usage.total_calls} />
          <Statistic title="输入 Token" value={usage.total_input_tokens} />
          <Statistic title="输出 Token" value={usage.total_output_tokens} />
          <Statistic title="费用" value={formatMicros(usage.total_cost_micros)} />
        </Space>
        <div style={{ marginTop: 16 }}>
          {usage.items.length === 0 ? (
            <EmptyState description="暂无调用记录。" />
          ) : (
            <Table
              rowKey={(row) => `${row.provider}-${row.model}-${row.status}`}
              size="small"
              dataSource={usage.items}
              columns={USAGE_COLUMNS}
              pagination={false}
            />
          )}
        </div>
      </Card>

      <Card title="预算列表" extra={<RulesBadge />}>
        {data.budgets.length === 0 ? (
          <EmptyState description="尚未配置预算。" />
        ) : (
          <Table
            rowKey={(row) => `${row.scope_type}-${row.scope_id}-${row.period}-${row.period_start}`}
            size="small"
            dataSource={data.budgets}
            columns={BUDGET_COLUMNS}
            pagination={false}
            scroll={{ x: 1000 }}
          />
        )}
      </Card>
    </Space>
  );
}

export default function AssistPage() {
  const { id: projectId = '' } = useParams();

  return (
    <div>
      <PageHeader
        title="AI 辅助"
        subtitle="基于资料计划、完整性与关联规则的推导结果，以及标准条文原文摘录。本页不调用大模型，所有结论均可按依据复核。"
        extra={<RulesBadge />}
      />
      <ProjectTabs active="assist" />
      <Tabs
        items={[
          { key: 'templates', label: '模板推荐', children: <TemplateTab projectId={projectId} /> },
          {
            key: 'explanations',
            label: '缺项解释',
            children: <ExplanationTab projectId={projectId} kind="explanations" />,
          },
          {
            key: 'conflicts',
            label: '冲突检查',
            children: <ExplanationTab projectId={projectId} kind="conflicts" />,
          },
          { key: 'clauses', label: '条文查询', children: <ClauseTab projectId={projectId} /> },
          { key: 'usage', label: '用量', children: <UsageTab projectId={projectId} /> },
        ]}
      />
    </div>
  );
}
