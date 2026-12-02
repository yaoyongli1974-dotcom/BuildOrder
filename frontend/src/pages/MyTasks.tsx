import { useQuery } from '@tanstack/react-query';
import { Space, Table, Tag, Typography } from 'antd';
import { Link } from 'react-router-dom';
import { plansApi, type MyTask } from '../api/plans';
import { EmptyState, ErrorState, LoadingState, PageHeader } from '../components';

const { Text } = Typography;

const STATUS: Record<string, { label: string; color: string }> = {
  pending: { label: '待编制', color: 'default' },
  in_progress: { label: '编制中', color: 'blue' },
  submitted: { label: '已提交', color: 'geekblue' },
  approved: { label: '已通过', color: 'green' },
  waived: { label: '已豁免', color: 'orange' },
  not_applicable: { label: '不适用', color: 'default' },
};

export default function MyTasksPage() {
  const tasks = useQuery({ queryKey: ['my-tasks'], queryFn: () => plansApi.myTasks() });

  if (tasks.isLoading) return <LoadingState />;
  if (tasks.isError) return <ErrorState message="我的任务加载失败" onRetry={() => tasks.refetch()} />;

  const rows = tasks.data || [];
  const overdue = rows.filter((r) => r.overdue).length;

  return (
    <>
      <PageHeader
        title="我的任务"
        subtitle={
          overdue
            ? `共 ${rows.length} 项待办，其中 ${overdue} 项已逾期`
            : `共 ${rows.length} 项资料任务`
        }
      />
      {rows.length === 0 ? (
        <EmptyState
          description="暂无分配给你的资料任务；资料计划生成后，由项目负责人把计划项分配到具体人员，任务会出现在这里。"
        />
      ) : (
        <Table<MyTask>
          rowKey="item_id"
          size="middle"
          dataSource={rows}
          pagination={{ pageSize: 20, showSizeChanger: true }}
          rowClassName={(r) => (r.overdue ? 'row-overdue' : '')}
          columns={[
            {
              title: '工程', dataIndex: 'project_name', width: 220,
              render: (v: string, r) => <Link to={`/projects/${r.project_id}/plan`}>{v}</Link>,
            },
            { title: '目录编码', dataIndex: 'category_code', width: 170 },
            { title: '资料名称', dataIndex: 'category_name' },
            { title: '部位', dataIndex: 'location_name', width: 140, render: (v: string) => v || '全项目' },
            { title: '份数', dataIndex: 'required_qty', width: 70 },
            {
              title: '状态', dataIndex: 'status', width: 100,
              render: (v: string) => <Tag color={STATUS[v]?.color}>{STATUS[v]?.label || v}</Tag>,
            },
            {
              title: '截止日期', dataIndex: 'due_date', width: 140,
              render: (v?: string, r?) => (
                <Space size={4}>
                  <Text type={r?.overdue ? 'danger' : undefined}>{v || '—'}</Text>
                  {r?.overdue && <Tag color="red">逾期</Tag>}
                </Space>
              ),
            },
          ]}
        />
      )}
    </>
  );
}
