import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Button, Card, Col, Progress, Row, Select, Space, Statistic, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ApartmentOutlined, ReloadOutlined } from '@ant-design/icons';
import { Link } from 'react-router-dom';
import { assistApi, type PortfolioProject } from '../api/assist';
import { organizationsApi } from '../api/organizations';
import { getErrorMessage } from '../api/client';
import { EmptyState, ErrorState, LoadingState, PageHeader, StatusTag } from '../components';

const { Text } = Typography;

function formatRate(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

export default function PortfolioPage() {
  const [selectedOrgId, setSelectedOrgId] = useState<string>();
  const orgs = useQuery({ queryKey: ['organizations'], queryFn: () => organizationsApi.list() });
  const orgId = selectedOrgId || orgs.data?.[0]?.id;

  const portfolio = useQuery({
    queryKey: ['organization-portfolio', orgId],
    queryFn: () => assistApi.portfolio(orgId as string),
    enabled: Boolean(orgId),
  });

  const columns: ColumnsType<PortfolioProject> = [
    {
      title: '项目编码',
      dataIndex: 'code',
      width: 150,
      render: (v: string, row) => <Link to={`/projects/${row.project_id}`}>{v || '—'}</Link>,
    },
    { title: '项目名称', dataIndex: 'name' },
    {
      title: '状态',
      dataIndex: 'status',
      width: 110,
      render: (v: string) => <StatusTag status={v} />,
    },
    { title: '计划项', dataIndex: 'total', width: 100, align: 'right' },
    { title: '已完成', dataIndex: 'done', width: 100, align: 'right' },
    {
      title: '完成率',
      dataIndex: 'completion_rate',
      width: 190,
      render: (v: number) => (
        <Space size={8}>
          <Progress percent={Math.round((v || 0) * 1000) / 10} size="small" style={{ width: 100 }} />
          <Text>{formatRate(v || 0)}</Text>
        </Space>
      ),
    },
    {
      title: '逾期',
      dataIndex: 'overdue',
      width: 90,
      align: 'right',
      render: (v: number) => (v > 0 ? <Text type="danger">{v}</Text> : 0),
    },
    {
      title: '操作',
      width: 110,
      render: (_: unknown, row) => (
        <Link to={`/projects/${row.project_id}/ledger`}>查看台账</Link>
      ),
    },
  ];

  const data = portfolio.data;
  const orgOverdue = (data?.projects ?? []).reduce((sum, item) => sum + (item.overdue || 0), 0);

  return (
    <div>
      <PageHeader
        title="多项目视图"
        subtitle="按企业组织汇总各项目的计划项完成情况与逾期数量，数据由规则统计得出，不调用大模型。"
        extra={
          <Space>
            <Tag color="blue">规则推导，非 AI 生成</Tag>
            <Select
              showSearch
              style={{ width: 260 }}
              placeholder="选择企业组织"
              optionFilterProp="label"
              loading={orgs.isLoading}
              value={orgId}
              onChange={setSelectedOrgId}
              options={(orgs.data ?? []).map((org) => ({
                value: org.id,
                label: `${org.name}（${org.code}）`,
              }))}
            />
            <Button
              icon={<ReloadOutlined />}
              disabled={!orgId}
              loading={portfolio.isFetching}
              onClick={() => void portfolio.refetch()}
            >
              刷新
            </Button>
          </Space>
        }
      />

      {orgs.isError && (
        <ErrorState message={getErrorMessage(orgs.error)} onRetry={() => void orgs.refetch()} />
      )}
      {orgs.isSuccess && (orgs.data ?? []).length === 0 && (
        <EmptyState description="暂无可访问的企业组织，请先在「企业组织」中创建或加入。" />
      )}
      {orgId && portfolio.isPending && <LoadingState />}
      {orgId && portfolio.isError && (
        <ErrorState
          message={getErrorMessage(portfolio.error)}
          onRetry={() => void portfolio.refetch()}
        />
      )}

      {data && (
        <>
          <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
            <Col xs={12} lg={6}>
              <Card>
                <Statistic title="项目数" value={data.project_count} prefix={<ApartmentOutlined />} />
              </Card>
            </Col>
            <Col xs={12} lg={6}>
              <Card>
                <Statistic title="计划项" value={data.total_items} />
              </Card>
            </Col>
            <Col xs={12} lg={6}>
              <Card>
                <Statistic title="完成率" value={formatRate(data.completion_rate)} />
              </Card>
            </Col>
            <Col xs={12} lg={6}>
              <Card>
                <Statistic
                  title="逾期"
                  value={orgOverdue}
                  valueStyle={orgOverdue > 0 ? { color: '#cf1322' } : undefined}
                />
              </Card>
            </Col>
          </Row>

          <Card title="项目列表" extra={<Tag color="blue">规则推导，非 AI 生成</Tag>}>
            {data.projects.length === 0 ? (
              <EmptyState description="该组织下暂无已生成资料计划的项目。" />
            ) : (
              <Table
                rowKey="project_id"
                size="small"
                dataSource={data.projects}
                columns={columns}
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
                scroll={{ x: 1000 }}
              />
            )}
          </Card>
        </>
      )}
    </div>
  );
}
