import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Input, Space, Table, Tag, Typography } from 'antd';
import { useParams } from 'react-router-dom';
import { auditApi } from '../api/misc';
import { ErrorState, PageHeader, ProjectTabs } from '../components';
import { formatDate } from '../utils/format';
import type { AuditLog as AuditLogType } from '../types/api';

const { Text } = Typography;

export function AuditPage() {
  const { id = '' } = useParams();
  const [action, setAction] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['audit', id, action, page, pageSize],
    queryFn: () => auditApi.list(id, { action: action || undefined, page, page_size: pageSize }),
  });

  return (
    <>
      <PageHeader title="操作审计" subtitle="查看项目内所有关键操作记录，支持按操作类型筛选" backTo={`/projects/${id}`} />
      <ProjectTabs active="audit" />
      <Space style={{ marginBottom: 12 }}>
        <Input.Search
          allowClear
          placeholder="筛选操作，例如 document.save / project.update"
          style={{ width: 360 }}
          value={action}
          onChange={(e) => { setAction(e.target.value); setPage(1); }}
          onSearch={(v) => { setAction(v); setPage(1); }}
        />
      </Space>
      {isError ? (
        <ErrorState message="审计日志加载失败" onRetry={() => refetch()} />
      ) : (
        <Table<AuditLogType>
          rowKey="id"
          loading={isLoading}
          dataSource={data?.items || []}
          scroll={{ x: 1000 }}
          pagination={{
            current: page,
            pageSize,
            total: data?.total || 0,
            showSizeChanger: true,
            showTotal: (total) => `共 ${total} 条记录`,
            onChange: (p, ps) => { setPage(p); setPageSize(ps); },
          }}
          columns={[
            { title: '时间', dataIndex: 'created_at', width: 160, render: (v: string) => formatDate(v, true) },
            { title: '操作人', dataIndex: 'actor_name', width: 130 },
            {
              title: '操作类型',
              dataIndex: 'action',
              width: 180,
              render: (v: string) => <Tag color="blue">{v}</Tag>,
            },
            { title: '对象', dataIndex: 'target_type', width: 130 },
            { title: '结果', dataIndex: 'result', width: 90, render: (v: string) => <Tag color={v === 'success' ? 'green' : 'red'}>{v}</Tag> },
            {
              title: '摘要',
              dataIndex: 'summary',
              render: (v: Record<string, unknown>) => (
                <Text style={{ fontSize: 12 }}>{Object.keys(v || {}).length ? JSON.stringify(v) : '—'}</Text>
              ),
            },
            {
              title: '请求 ID',
              dataIndex: 'request_id',
              width: 180,
              render: (v: string) => <Text type="secondary" style={{ fontSize: 11 }} copyable>{v}</Text>,
            },
          ]}
          locale={{ emptyText: '暂无审计记录' }}
        />
      )}
    </>
  );
}
