import { useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import {
  Button, Card, Col, Input, Row, Select, Space, Statistic, Table, Tabs, Tag, Tooltip, Typography, message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { CloudDownloadOutlined, ReloadOutlined } from '@ant-design/icons';
import { useNavigate, useParams } from 'react-router-dom';
import { ledgerApi, type LedgerMatrixCategory, type LedgerMatrixLocation, type LedgerRow, type LedgerSummary } from '../api/ledger';
import { plansApi } from '../api/plans';
import { getErrorMessage } from '../api/client';
import {
  EmptyState, ErrorState, Hint, LoadingState, PageHeader, ProjectTabs, SectionCard,
} from '../components';
import { downloadBlob } from '../utils/format';

const { Text } = Typography;

const ITEM_STATUS: Record<string, { label: string; color: string }> = {
  pending: { label: '待编制', color: 'default' },
  in_progress: { label: '编制中', color: 'blue' },
  submitted: { label: '待审核', color: 'geekblue' },
  approved: { label: '已通过', color: 'green' },
  waived: { label: '已豁免', color: 'orange' },
  not_applicable: { label: '不适用', color: 'default' },
};

const SOURCE_LABEL: Record<string, string> = {
  catalog: '目录',
  process: '工序',
  manual: '手工',
};

function normalizeLocations(locations: Array<string | LedgerMatrixLocation> | undefined): LedgerMatrixLocation[] {
  return (locations || []).map((location) =>
    typeof location === 'string' ? { key: location, name: location } : location,
  );
}

function statusDistribution(cell: { statuses?: string[] | Record<string, number> } | undefined): string {
  if (!cell?.statuses) return '暂无状态数据';
  const counts: Record<string, number> = Array.isArray(cell.statuses)
    ? cell.statuses.reduce<Record<string, number>>((acc, status) => {
      acc[status] = (acc[status] || 0) + 1;
      return acc;
    }, {})
    : cell.statuses;
  const entries = Object.entries(counts);
  if (entries.length === 0) return '暂无状态数据';
  return entries
    .map(([status, count]) => `${ITEM_STATUS[status]?.label || status}: ${count}`)
    .join('，');
}

function summaryFrom(rows: LedgerRow[]): LedgerSummary {
  const done = rows.filter((row) => ['approved', 'waived', 'not_applicable'].includes(row.status)).length;
  return {
    total: rows.length,
    done,
    completion_rate: rows.length ? done / rows.length : 0,
    overdue: rows.filter((row) => row.overdue).length,
    by_status: {},
    by_source: {},
    by_owner: {},
    plan_code: '',
    plan_version: null,
  };
}

export default function LedgerPage() {
  const { id: projectId = '' } = useParams();
  const navigate = useNavigate();
  const [planId, setPlanId] = useState<string>();
  const [status, setStatus] = useState<string>();
  const [categoryCode, setCategoryCode] = useState('');
  const [keyword, setKeyword] = useState('');

  const plans = useQuery({
    queryKey: ['plans', projectId],
    queryFn: () => plansApi.list(projectId),
    enabled: Boolean(projectId),
  });

  const ledger = useQuery({
    queryKey: ['ledger', projectId, planId, status, categoryCode, keyword],
    queryFn: () => ledgerApi.get(projectId, {
      plan_id: planId,
      status: status || undefined,
      category_code: categoryCode || undefined,
      keyword: keyword || undefined,
    }),
    enabled: Boolean(projectId),
  });

  const exportMissing = useMutation({
    mutationFn: () => ledgerApi.missingCsv(projectId, planId),
    onSuccess: ({ blob, fileName }) => {
      downloadBlob(blob, fileName);
      message.success('缺项清单已导出');
    },
    onError: (error) => message.error(getErrorMessage(error)),
  });

  const rows = ledger.data?.rows || [];
  const summary = ledger.data?.summary || summaryFrom(rows);
  const locations = useMemo(
    () => normalizeLocations(ledger.data?.matrix.locations),
    [ledger.data?.matrix.locations],
  );
  const categories = ledger.data?.matrix.categories || [];

  const matrixColumns: ColumnsType<LedgerMatrixCategory> = [
    {
      title: '目录类别',
      dataIndex: 'name',
      fixed: 'left',
      width: 240,
      render: (value: string, record) => (
        <Space size={4}>
          <Tag>{record.code}</Tag>
          <span>{value}</span>
        </Space>
      ),
    },
    ...locations.map((location) => ({
      title: location.name || '（未指定部位）',
      key: location.key,
      align: 'center' as const,
      width: 120,
      render: (_: unknown, record: LedgerMatrixCategory) => {
        const cell = record.cells?.[location.key] ?? record.cells?.[location.name];
        if (!cell) return <Text type="secondary">—</Text>;
        const complete = cell.total > 0 && cell.done >= cell.total;
        return (
          <Tooltip title={statusDistribution(cell)}>
            <Text strong={complete} style={{ color: complete ? '#389e0d' : undefined }}>
              {cell.done}/{cell.total}
            </Text>
          </Tooltip>
        );
      },
    })),
    {
      title: '合计',
      key: 'total',
      align: 'center',
      width: 100,
      render: (_: unknown, record: LedgerMatrixCategory) => (
        <Text strong={record.done >= record.total && record.total > 0}>
          {record.done}/{record.total}
        </Text>
      ),
    },
  ];

  if (plans.isLoading || ledger.isLoading) return <LoadingState />;
  if (plans.isError) {
    return <ErrorState message="资料计划加载失败" onRetry={() => plans.refetch()} />;
  }
  if (ledger.isError) {
    return <ErrorState message="资料台账加载失败" onRetry={() => ledger.refetch()} />;
  }

  return (
    <>
      <PageHeader
        title="资料台账"
        subtitle="按计划项汇总编制与审核结果，缺项可导出 CSV；完成口径为已通过、已豁免或不适用。"
        extra={
          <Space>
            <Button icon={<ReloadOutlined />} onClick={() => ledger.refetch()}>刷新</Button>
            <Button
              icon={<CloudDownloadOutlined />}
              loading={exportMissing.isPending}
              onClick={() => exportMissing.mutate()}
            >
              导出缺项清单
            </Button>
          </Space>
        }
      />
      <ProjectTabs active="ledger" />

      <Row gutter={12} style={{ marginBottom: 12 }}>
        <Col span={6}><Card size="small"><Statistic title="计划项" value={summary.total} /></Card></Col>
        <Col span={6}><Card size="small"><Statistic title="已完成" value={summary.done} /></Card></Col>
        <Col span={6}>
          <Card size="small">
            <Statistic
              title="完成率"
              value={summary.completion_rate * 100}
              precision={1}
              suffix="%"
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic
              title="逾期"
              value={summary.overdue}
              valueStyle={{ color: summary.overdue ? '#cf1322' : undefined }}
            />
          </Card>
        </Col>
      </Row>

      <SectionCard
        title="筛选"
        extra={(
          <Hint>
            当前口径：{summary.plan_code ? `${summary.plan_code} v${summary.plan_version ?? '-'}` : '未关联计划'}
          </Hint>
        )}
      >
        <Space wrap>
          <Select
            allowClear
            placeholder="全部计划"
            style={{ width: 240 }}
            value={planId}
            onChange={setPlanId}
            options={(plans.data || []).map((plan) => ({
              value: plan.id,
              label: `${plan.code} v${plan.version}`,
            }))}
          />
          <Select
            allowClear
            placeholder="全部状态"
            style={{ width: 150 }}
            value={status}
            onChange={setStatus}
            options={Object.entries(ITEM_STATUS).map(([value, meta]) => ({ value, label: meta.label }))}
          />
          <Input.Search
            allowClear
            placeholder="目录编码"
            style={{ width: 180 }}
            onSearch={(value) => setCategoryCode(value.trim())}
          />
          <Input.Search
            allowClear
            placeholder="资料名称 / 部位 / 编码"
            style={{ width: 260 }}
            onSearch={(value) => setKeyword(value.trim())}
          />
        </Space>
      </SectionCard>

      <Tabs
        style={{ marginTop: 12 }}
        items={[
          {
            key: 'list',
            label: `列表视图（${rows.length}）`,
            children: rows.length === 0 ? (
              <EmptyState description="当前筛选条件下没有台账记录。" />
            ) : (
              <Table<LedgerRow>
                rowKey="item_id"
                size="small"
                dataSource={rows}
                pagination={{ pageSize: 20, showSizeChanger: true }}
                scroll={{ x: 1100 }}
                columns={[
                  { title: '目录编码', dataIndex: 'category_code', width: 160 },
                  { title: '资料名称', dataIndex: 'category_name', ellipsis: true },
                  { title: '部位', dataIndex: 'location_name', width: 150, render: (v?: string) => v || '—' },
                  {
                    title: '状态',
                    dataIndex: 'status',
                    width: 100,
                    render: (value: string, record) => (
                      <Tag color={ITEM_STATUS[value]?.color}>
                        {record.status_label || ITEM_STATUS[value]?.label || value}
                      </Tag>
                    ),
                  },
                  {
                    title: '来源',
                    dataIndex: 'source',
                    width: 80,
                    render: (value: string, record) => (
                      <Tag>{record.source_label || SOURCE_LABEL[value] || value}</Tag>
                    ),
                  },
                  { title: '份数', dataIndex: 'required_qty', width: 70 },
                  {
                    title: '资料',
                    dataIndex: 'document_title',
                    width: 220,
                    ellipsis: true,
                    render: (value: string, record) => (
                      value ? (
                        <Button
                          type="link"
                          size="small"
                          style={{ padding: 0 }}
                          onClick={() => navigate(`/documents/${record.document_id}/edit`)}
                        >
                          {value}
                        </Button>
                      ) : <Text type="secondary">未编制</Text>
                    ),
                  },
                  {
                    title: '截止 / 逾期',
                    dataIndex: 'due_date',
                    width: 150,
                    render: (value: string, record) => (
                      <Space size={4}>
                        <span>{value || '—'}</span>
                        {record.overdue && <Tag color="red">逾期</Tag>}
                      </Space>
                    ),
                  },
                  { title: '负责人', dataIndex: 'owner_id', width: 120, render: (v?: string) => v || '—' },
                ]}
              />
            ),
          },
          {
            key: 'matrix',
            label: '矩阵视图',
            children: categories.length === 0 ? (
              <EmptyState description="当前筛选条件下没有矩阵数据。" />
            ) : (
              <>
                <Hint>行 = 目录类别，列 = 施工部位；单元格为「已完成 / 应做」，悬停可查看状态分布。</Hint>
                <Table<LedgerMatrixCategory>
                  style={{ marginTop: 8 }}
                  rowKey="code"
                  size="small"
                  dataSource={categories}
                  pagination={false}
                  scroll={{ x: Math.max(520, 240 + locations.length * 120 + 100) }}
                  columns={matrixColumns}
                />
              </>
            ),
          },
        ]}
      />
    </>
  );
}
