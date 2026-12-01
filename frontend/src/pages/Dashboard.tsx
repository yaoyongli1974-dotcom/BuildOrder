import { useQuery } from '@tanstack/react-query';
import { Button, Card, Col, List, Row, Statistic, Tag, Typography } from 'antd';
import {
  ArrowRightOutlined,
  BookOutlined,
  CheckCircleOutlined,
  DatabaseOutlined,
  FileTextOutlined,
  PlusOutlined,
} from '@ant-design/icons';
import { Link, useNavigate } from 'react-router-dom';
import { projectsApi } from '../api/projects';
import { useAuthStore } from '../store/auth';
import { EmptyState, ErrorState, LoadingState, PageHeader, StatusTag } from '../components/ui';
import { formatDate } from '../utils/format';
import { OnboardingCard } from '../components/OnboardingCard';

const { Text, Title } = Typography;

export function DashboardPage() {
  const navigate = useNavigate();
  const user = useAuthStore((s) => s.user);
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['projects', 'dashboard'],
    queryFn: () => projectsApi.list({ page: 1, page_size: 100 }),
  });

  const projects = data?.items || [];
  const activeCount = projects.filter((p) => p.status === 'active').length;
  const archivedCount = projects.filter((p) => p.status === 'archived').length;

  return (
    <>
      <PageHeader
        title={`您好，${user?.full_name || user?.username || '用户'}`}
        subtitle="欢迎使用筑序建筑资料云，在这里统一管理工程项目与资料"
        extra={
          <Button type="primary" icon={<PlusOutlined />} onClick={() => navigate('/projects/new')}>
            新建项目
          </Button>
        }
      />

      <OnboardingCard />

      <Row gutter={[16, 16]}>
        <Col xs={24} sm={12} lg={6}>
          <Card className="stat-card">
            <Statistic title="我的项目" value={data?.total ?? 0} prefix={<DatabaseOutlined className="stat-icon" />} />
          </Card>
        </Col>
        <Col xs={24} sm={12} lg={6}>
          <Card className="stat-card">
            <Statistic title="进行中" value={activeCount} valueStyle={{ color: '#389e0d' }} prefix={<CheckCircleOutlined className="stat-icon" />} />
          </Card>
        </Col>
        <Col xs={24} sm={12} lg={6}>
          <Card className="stat-card">
            <Statistic title="已归档" value={archivedCount} valueStyle={{ color: '#d48806' }} prefix={<FileTextOutlined className="stat-icon" />} />
          </Card>
        </Col>
        <Col xs={24} sm={12} lg={6}>
          <Card className="stat-card">
            <Statistic title="身份角色" value={user?.role === 'system_admin' ? '系统管理员' : '项目成员'} valueStyle={{ fontSize: 22 }} prefix={<BookOutlined className="stat-icon" />} />
          </Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]} style={{ marginTop: 16 }}>
        <Col xs={24} lg={16}>
          <Card
            title={<Title level={5} style={{ margin: 0 }}>最近项目</Title>}
            extra={<Link to="/projects">查看全部 <ArrowRightOutlined /></Link>}
          >
            {isLoading ? (
              <LoadingState />
            ) : isError ? (
              <ErrorState message="项目列表加载失败" onRetry={() => refetch()} />
            ) : projects.length === 0 ? (
              <EmptyState
                description="还没有项目，创建第一个工程项目开始管理工作"
                extra={<Button type="primary" onClick={() => navigate('/projects/new')}>新建项目</Button>}
              />
            ) : (
              <List
                dataSource={projects.slice(0, 8)}
                renderItem={(project) => (
                  <List.Item
                    actions={[<Button type="link" key="go" onClick={() => navigate(`/projects/${project.id}`)}>进入</Button>]}
                  >
                    <List.Item.Meta
                      title={
                        <span>
                          {project.name} <StatusTag status={project.status} />
                        </span>
                      }
                      description={
                        <Text type="secondary">
                          编号 {project.code} · 更新于 {formatDate(project.updated_at, true)} · {project.build_unit || '未填写建设单位'}
                        </Text>
                      }
                    />
                  </List.Item>
                )}
              />
            )}
          </Card>
        </Col>
        <Col xs={24} lg={8}>
          <Card title={<Title level={5} style={{ margin: 0 }}>快捷入口</Title>}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <Button block onClick={() => navigate('/projects')}>项目列表与资料目录</Button>
              <Button block onClick={() => navigate('/templates')}>浏览资料模板</Button>
              <Button block onClick={() => navigate('/settings')}>个人设置与偏好</Button>
              <div style={{ marginTop: 6 }}>
                <Tag color="blue">提示</Tag>
                <Text type="secondary"> 在资料编辑器中，修改内容会在停顿后自动保存，也可随时手动保存。</Text>
              </div>
            </div>
          </Card>
        </Col>
      </Row>
    </>
  );
}
