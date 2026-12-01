import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Card, Col, Empty, List, Progress, Row, Space, Statistic, Table, Tag, Typography } from 'antd';
import {
  AuditOutlined, FileDoneOutlined, FileTextOutlined, PlusOutlined, RiseOutlined,
} from '@ant-design/icons';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { productApi, type WorkbenchCategory } from '../api/product';
import { PageHeader, ProjectTabs } from '../components';
import { ErrorState, LoadingState, SectionCard, StatusTag } from '../components/ui';
import { formatDate } from '../utils/format';

const { Text } = Typography;

const STATUS_META: Array<{ key: string; label: string; color: string }> = [
  { key: 'draft', label: '待编制', color: 'default' },
  { key: 'editing', label: '编制中', color: 'blue' },
  { key: 'completed', label: '已完成', color: 'green' },
  { key: 'archived', label: '已归档', color: 'orange' },
];

export function ProjectWorkbenchPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['workbench', id],
    queryFn: () => productApi.workbench(id),
    refetchInterval: 60_000,
  });

  if (isLoading) return <LoadingState />;
  if (isError || !data) return <ErrorState message="工程工作台加载失败" onRetry={() => refetch()} />;

  const total = data.totals.documents ?? 0;
  const openIssues = Object.values(data.quality?.open_issues || {}).reduce((a, b) => a + b, 0);
  const completed = data.status_counts.completed ?? 0;
  const categoryColumns = [
    { title: '资料分类', dataIndex: 'name', render: (name: string, row: WorkbenchCategory) => (
      <Space>
        <Text>{name}</Text>
        <Text type="secondary" className="mono-xs">{row.code}</Text>
      </Space>
    ) },
    { title: '资料数', dataIndex: 'total', width: 100 },
    { title: '已完成', dataIndex: 'completed', width: 100 },
    { title: '待处理', dataIndex: 'pending', width: 100 },
    {
      title: '完成率', dataIndex: 'completion_rate', width: 220,
      render: (v: number) => <Progress percent={Math.round(v)} size="small" />,
    },
  ];

  return (
    <>
      <PageHeader
        title={data.name}
        subtitle={<Space wrap><StatusTag status={data.status} /> 编号 {data.code} · {data.project_type || '未设置工程类型'} · {data.stage || '未设置阶段'}</Space>}
        extra={
          <Space wrap>
            <Button icon={<PlusOutlined />} onClick={() => navigate(`/projects/${id}/generation`)}>批量编制</Button>
            <Button type="primary" icon={<AuditOutlined />} onClick={() => navigate(`/projects/${id}/quality`)}>质量检查</Button>
          </Space>
        }
      />
      <ProjectTabs active="workbench" />

      {total === 0 && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message="这个工程还没有资料"
          description="先选择资料目录并批量创建资料，或从模板中心创建第一份资料。"
          action={<Button size="small" type="primary" onClick={() => navigate(`/projects/${id}/generation`)}>开始创建</Button>}
        />
      )}

      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        <Col xs={12} md={6}><Card><Statistic title="资料总数" value={total} prefix={<FileTextOutlined />} /></Card></Col>
        <Col xs={12} md={6}><Card><Statistic title="已完成" value={completed} valueStyle={{ color: '#1f7a3d' }} prefix={<FileDoneOutlined />} /></Card></Col>
        <Col xs={12} md={6}><Card><Statistic title="完成率" value={Math.round(data.completion_rate || 0)} suffix="%" prefix={<RiseOutlined />} /></Card></Col>
        <Col xs={12} md={6}>
          <Card><Statistic title="待处理问题" value={openIssues} valueStyle={{ color: openIssues > 0 ? '#cf1322' : undefined }} prefix={<AuditOutlined />} /></Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={16}>
          <SectionCard title="资料状态">
            <Row gutter={[12, 12]}>
              {STATUS_META.map((s) => (
                <Col xs={12} md={6} key={s.key}>
                  <div className="workbench-status">
                    <Tag color={s.color}>{s.label}</Tag>
                    <div className="workbench-status-value">{data.status_counts[s.key] ?? 0}</div>
                  </div>
                </Col>
              ))}
            </Row>
            <Progress
              style={{ marginTop: 20 }}
              percent={Math.round((data.completion_rate || 0) * 100)}
              status="active"
              strokeColor="#145a8a"
            />
          </SectionCard>

          <SectionCard title="分类完成情况" bodyStyle={{ padding: 0 }}>
            <Table<WorkbenchCategory>
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={data.categories}
              columns={categoryColumns}
              locale={{ emptyText: <Empty description="尚未配置资料目录" /> }}
            />
          </SectionCard>
        </Col>

        <Col xs={24} lg={8}>
          <SectionCard title="待办事项">
            <List
              size="small"
              dataSource={data.todos}
              locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无待办" /> }}
              renderItem={(item) => (
                <List.Item
                  actions={[<Link key="open" to={`/documents/${item.document_id}/edit`}>处理</Link>]}
                >
                  <List.Item.Meta
                    title={<Text ellipsis>{item.title}</Text>}
                    description={<Space size={4} wrap><StatusTag status={item.status} /><Text type="secondary">{item.reason}</Text></Space>}
                  />
                </List.Item>
              )}
            />
          </SectionCard>

          <SectionCard title="最近操作">
            <List
              size="small"
              dataSource={data.recent_activity}
              locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无操作记录" /> }}
              renderItem={(a) => (
                <List.Item>
                  <List.Item.Meta
                    title={<Text>{a.actor_name || '系统'} · {a.action}</Text>}
                    description={<Text type="secondary">{formatDate(a.created_at, true)}</Text>}
                  />
                </List.Item>
              )}
            />
          </SectionCard>

          <SectionCard title="项目成员">
            <Space wrap>
              {data.members.map((m) => (
                <Tag key={m.id}>{m.full_name || m.username} · {m.role}</Tag>
              ))}
              {data.members.length === 0 && <Text type="secondary">暂无成员</Text>}
            </Space>
          </SectionCard>
        </Col>
      </Row>

      <SectionCard title="工程信息" bodyStyle={{ paddingTop: 8 }}>
        <Row gutter={[16, 8]}>
          {Object.entries({ ...data.units, ...data.basic_info }).slice(0, 16).map(([k, v]) => (
            <Col xs={12} md={8} key={k}>
              <Text type="secondary">{k}：</Text><Text>{String(v ?? '—')}</Text>
            </Col>
          ))}
        </Row>
        {data.catalog && (
          <Text type="secondary" style={{ display: 'block', marginTop: 12 }}>
            资料目录：{data.catalog.code} V{data.catalog.version}，应用时间 {formatDate(data.catalog.applied_at, true)}
          </Text>
        )}
      </SectionCard>
    </>
  );
}
