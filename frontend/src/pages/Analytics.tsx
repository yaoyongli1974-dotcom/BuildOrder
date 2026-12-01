import { useQuery } from '@tanstack/react-query';
import { Alert, Card, Col, List, Row, Statistic, Table, Typography } from 'antd';
import { productApi } from '../api/product';
import { PageHeader } from '../components';
import { ErrorState, LoadingState, SectionCard } from '../components/ui';

const { Text } = Typography;

interface Analytics {
  generated_at: string;
  users: { total: number; new_30d: number; active_30d: number };
  projects: { total: number; by_status: Record<string, number> };
  documents: { total: number; by_status: Record<string, number>; new_30d: number };
  exports: { single_total: number; single_30d: number; batch_total: number };
  features: { generation_jobs: number; quality_runs: number; ai_suggestions: number };
  plans: { active_by_plan: Record<string, number>; trials_started: number; trial_conversions: number; conversion_rate: number };
  audit_top_actions_30d: Record<string, number>;
  documents_daily_30d: Array<{ date: string; documents: number }>;
  definitions: Record<string, string>;
}

const STATUS_LABELS: Record<string, string> = {
  active: '进行中', archived: '已归档', draft: '待编制', editing: '编制中', completed: '已完成',
};

export function AnalyticsPage() {
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['analytics'],
    queryFn: () => productApi.analytics(),
  });
  if (isLoading) return <LoadingState />;
  if (isError || !data) return <ErrorState message="运营统计加载失败（仅系统管理员可访问）" onRetry={() => refetch()} />;
  const a = data as unknown as Analytics;
  const dailyMax = Math.max(1, ...a.documents_daily_30d.map((d) => d.documents));

  return (
    <>
      <PageHeader
        title="产品运营统计"
        subtitle={`统计时间 ${new Date(a.generated_at).toLocaleString('zh-CN')} · 全部指标基于数据库实时聚合`}
      />
      <Alert
        type="info" showIcon style={{ marginBottom: 16 }}
        message="统计口径"
        description={
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {Object.entries(a.definitions).map(([k, v]) => <li key={k}><Text strong>{k}</Text>：{v}</li>)}
          </ul>
        }
      />

      <Row gutter={[16, 16]}>
        <Col xs={12} md={6}><Card><Statistic title="用户总数" value={a.users.total} /></Card></Col>
        <Col xs={12} md={6}><Card><Statistic title="30 天新增用户" value={a.users.new_30d} /></Card></Col>
        <Col xs={12} md={6}><Card><Statistic title="30 天活跃用户" value={a.users.active_30d} /></Card></Col>
        <Col xs={12} md={6}><Card><Statistic title="工程总数" value={a.projects.total} /></Card></Col>
        <Col xs={12} md={6}><Card><Statistic title="资料总数" value={a.documents.total} /></Card></Col>
        <Col xs={12} md={6}><Card><Statistic title="30 天新增资料" value={a.documents.new_30d} /></Card></Col>
        <Col xs={12} md={6}><Card><Statistic title="批量导出任务" value={a.exports.batch_total} /></Card></Col>
        <Col xs={12} md={6}><Card><Statistic title="试用转化率" value={a.plans.conversion_rate} suffix="%" /></Card></Col>
      </Row>

      <Row gutter={[16, 16]} style={{ marginTop: 16 }}>
        <Col xs={24} lg={12}>
          <SectionCard title="资料状态分布" bodyStyle={{ padding: 0 }}>
            <Table
              rowKey="status" size="small" pagination={false}
              dataSource={Object.entries(a.documents.by_status).map(([status, count]) => ({ status, count }))}
              columns={[
                { title: '状态', dataIndex: 'status', render: (v: string) => STATUS_LABELS[v] || v },
                { title: '数量', dataIndex: 'count', width: 120 },
              ]}
            />
          </SectionCard>
        </Col>
        <Col xs={24} lg={12}>
          <SectionCard title="套餐分布（生效中）" bodyStyle={{ padding: 0 }}>
            <Table
              rowKey="plan" size="small" pagination={false}
              dataSource={Object.entries(a.plans.active_by_plan).map(([plan, count]) => ({ plan, count }))}
              columns={[
                { title: '套餐', dataIndex: 'plan' },
                { title: '订阅数', dataIndex: 'count', width: 120 },
              ]}
            />
            <div style={{ padding: 12 }}>
              <Text type="secondary">试用开始 {a.plans.trials_started} 次，试用转付费 {a.plans.trial_conversions} 次</Text>
            </div>
          </SectionCard>
        </Col>
        <Col xs={24} lg={12}>
          <SectionCard title="功能使用">
            <Row gutter={16}>
              <Col span={8}><Statistic title="批量生成任务" value={a.features.generation_jobs} /></Col>
              <Col span={8}><Statistic title="质量检查" value={a.features.quality_runs} /></Col>
              <Col span={8}><Statistic title="AI 建议" value={a.features.ai_suggestions} /></Col>
            </Row>
          </SectionCard>
        </Col>
        <Col xs={24} lg={12}>
          <SectionCard title="30 天高频操作">
            <List
              size="small"
              dataSource={Object.entries(a.audit_top_actions_30d)}
              renderItem={([action, count]) => (
                <List.Item><Text>{action}</Text><Text strong>{count}</Text></List.Item>
              )}
            />
          </SectionCard>
        </Col>
      </Row>

      <SectionCard title="近 31 天新增资料" bodyStyle={{ paddingTop: 16 }}>
        <div className="analytics-bars">
          {a.documents_daily_30d.map((d) => (
            <div key={d.date} className="analytics-bar" title={`${d.date}：${d.documents}`}>
              <div style={{ height: `${Math.max(2, (d.documents / dailyMax) * 100)}%` }} />
            </div>
          ))}
        </div>
      </SectionCard>
    </>
  );
}
