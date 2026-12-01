import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Input, Popconfirm, Select, Space, Table, Typography, message } from 'antd';
import { EditOutlined, PlusOutlined, TeamOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { projectsApi, type ProjectQuery } from '../api/projects';
import { getErrorMessage } from '../api/client';
import { useAuthStore } from '../store/auth';
import { ErrorState, PageHeader, StatusTag } from '../components/ui';
import type { Project } from '../types/api';
import { formatDate } from '../utils/format';

const { Text } = Typography;

export function ProjectListPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  const [query, setQuery] = useState<ProjectQuery>({ page: 1, page_size: 20, search: '', status: undefined });

  const { data, isLoading, isError, isFetching, refetch } = useQuery({
    queryKey: ['projects', query],
    queryFn: () => projectsApi.list(query),
  });

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['projects'] });

  const archive = useMutation({
    mutationFn: (p: Project) => projectsApi.archive(p.id),
    onSuccess: (p) => { message.success(`项目「${p.name}」已归档`); invalidate(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const unarchive = useMutation({
    mutationFn: (p: Project) => projectsApi.unarchive(p.id),
    onSuccess: () => { message.success('已解除归档'); invalidate(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (p: Project) => projectsApi.remove(p.id),
    onSuccess: () => { message.success('项目已删除'); invalidate(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  return (
    <>
      <PageHeader
        title="工程项目"
        subtitle="管理所有工程项目的档案、结构、资料目录与成员"
        extra={
          <Button type="primary" icon={<PlusOutlined />} onClick={() => navigate('/projects/new')}>
            新建项目
          </Button>
        }
      />
      <div className="tree-toolbar">
        <Input.Search
          allowClear
          placeholder="搜索项目名称或编号"
          style={{ width: 280 }}
          value={query.search}
          onChange={(e) => setQuery((q) => ({ ...q, search: e.target.value, page: 1 }))}
          onSearch={(value) => setQuery((q) => ({ ...q, search: value, page: 1 }))}
        />
        <Select
          allowClear
          placeholder="状态筛选"
          style={{ width: 150 }}
          value={query.status}
          onChange={(value) => setQuery((q) => ({ ...q, status: value, page: 1 }))}
          options={[
            { value: 'active', label: '进行中' },
            { value: 'archived', label: '已归档' },
          ]}
        />
      </div>
      {isError ? (
        <ErrorState message="项目列表加载失败，请稍后重试" onRetry={() => refetch()} />
      ) : (
        <Table<Project>
          rowKey="id"
          loading={isLoading || isFetching}
          dataSource={data?.items || []}
          pagination={{
            current: query.page,
            pageSize: query.page_size,
            total: data?.total || 0,
            showSizeChanger: true,
            showTotal: (total) => `共 ${total} 个项目`,
            onChange: (page, pageSize) => setQuery((q) => ({ ...q, page, page_size: pageSize })),
          }}
          scroll={{ x: 1080 }}
          columns={[
            {
              title: '项目名称',
              dataIndex: 'name',
              fixed: 'left',
              render: (name: string, record) => (
                <Button type="link" style={{ padding: 0 }} onClick={() => navigate(`/projects/${record.id}`)}>
                  {name}
                </Button>
              ),
            },
            { title: '工程编号', dataIndex: 'code', width: 160 },
            { title: '建设单位', dataIndex: 'build_unit', width: 180, render: (v: string) => v || '—' },
            { title: '状态', dataIndex: 'status', width: 100, render: (v: string) => <StatusTag status={v} /> },
            { title: '项目经理', dataIndex: 'project_manager', width: 120, render: (v: string) => v || '—' },
            {
              title: '更新时间',
              dataIndex: 'updated_at',
              width: 150,
              render: (v: string) => <Text type="secondary">{formatDate(v, true)}</Text>,
            },
            {
              title: '操作',
              key: 'actions',
              fixed: 'right',
              width: 250,
              render: (_, record) => (
                <Space size={4} wrap>
                  <Button type="link" size="small" onClick={() => navigate(`/projects/${record.id}`)}>详情</Button>
                  <Button type="link" size="small" icon={<TeamOutlined />} onClick={() => navigate(`/projects/${record.id}/members`)}>成员</Button>
                  {record.status === 'active' ? (
                    <Popconfirm
                      title="归档项目"
                      description="归档后项目将变为只读，确认继续？"
                      onConfirm={() => archive.mutate(record)}
                    >
                      <Button type="link" size="small">归档</Button>
                    </Popconfirm>
                  ) : (
                    user?.role === 'system_admin' && (
                      <Popconfirm title="解除归档" description="解除后项目恢复可编辑，确认继续？" onConfirm={() => unarchive.mutate(record)}>
                        <Button type="link" size="small">解档</Button>
                      </Popconfirm>
                    )
                  )}
                  <Button type="link" size="small" icon={<EditOutlined />} onClick={() => navigate(`/projects/${record.id}/edit`)}>编辑</Button>
                  <Popconfirm title="删除项目" description="仅当项目下没有资料时可删除，确认继续？" onConfirm={() => remove.mutate(record)}>
                    <Button type="link" size="small" danger>删除</Button>
                  </Popconfirm>
                </Space>
              ),
            },
          ]}
          locale={{ emptyText: data && data.total === 0 ? '暂无项目，点击右上角新建' : '没有匹配的项目' }}
        />
      )}
    </>
  );
}
