import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Descriptions, Popconfirm, Table, Tag, Typography, message } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import { Link, useParams } from 'react-router-dom';
import { documentsApi } from '../api/documents';
import { getErrorMessage } from '../api/client';
import { ErrorState, LoadingState, PageHeader, StatusTag } from '../components';
import { formatDate } from '../utils/format';
import type { DocumentVersion } from '../types/api';

const { Text } = Typography;

export function VersionHistoryPage() {
  const { id = '' } = useParams();
  const queryClient = useQueryClient();
  const [activeVersion, setActiveVersion] = useState<DocumentVersion | null>(null);
  const { data: detail } = useQuery({
    queryKey: ['document', id],
    queryFn: () => documentsApi.get(id),
  });
  const { data: versions, isLoading, isError, refetch } = useQuery({
    queryKey: ['document-versions', id],
    queryFn: () => documentsApi.versions(id),
  });

  const restore = useMutation({
    mutationFn: (versionId: string) => documentsApi.restore(id, versionId),
    onSuccess: (doc) => {
      message.success(`已恢复至 V${doc.version}，当前资料版本为 V${doc.version}`);
      queryClient.invalidateQueries({ queryKey: ['document-versions', id] });
      queryClient.invalidateQueries({ queryKey: ['document', id] });
      refetch();
      setActiveVersion(null);
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  if (isLoading) return <LoadingState />;
  if (isError) return <ErrorState message="版本列表加载失败" onRetry={() => refetch()} />;

  return (
    <>
      <PageHeader
        title="版本历史"
        subtitle={detail ? `${detail.document.title} · 当前版本 V${detail.document.version} · 每次保存均生成不可变版本` : '查看与恢复资料版本'}
        backTo={`/documents/${id}/edit`}
        extra={
          <Button icon={<ReloadOutlined />} onClick={() => refetch()}>刷新</Button>
        }
      />
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="恢复历史版本会创建新版本，不会删除现有记录"
        description="请先查看版本数据摘要，确认后再执行恢复。"
      />
      <Table<DocumentVersion>
        rowKey="id"
        dataSource={versions || []}
        pagination={false}
        scroll={{ x: 900 }}
        onRow={(record) => ({ onClick: () => setActiveVersion(record) })}
        columns={[
          { title: '版本', dataIndex: 'version', width: 90, render: (v: number) => <Tag color="blue">V{v}</Tag> },
          { title: '保存原因', dataIndex: 'reason', render: (v: string) => v || '—' },
          { title: '变更说明', dataIndex: 'change_summary', render: (v: string) => v || '—' },
          { title: '操作人', dataIndex: 'created_by', width: 160, render: (v: string) => <Text style={{ fontSize: 12 }}>{v}</Text> },
          { title: '保存时间', dataIndex: 'created_at', width: 160, render: (v: string) => formatDate(v, true) },
          {
            title: '操作',
            key: 'actions',
            width: 180,
            render: (_, record) => (
              <Popconfirm
                title="恢复此版本"
                description={`确认将资料恢复至 V${record.version}？将生成新版本。`}
                onConfirm={(e) => { e?.stopPropagation(); restore.mutate(record.id); }}
              >
                <Button size="small" type="link" onClick={(e) => e.stopPropagation()}>恢复</Button>
              </Popconfirm>
            ),
          },
        ]}
        locale={{ emptyText: '暂无历史版本' }}
      />

      {activeVersion && (
        <div style={{ marginTop: 16, background: '#fff', padding: 20, borderRadius: 10, border: '1px solid var(--border)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <div>
              <Text strong>版本 V{activeVersion.version} 数据快照</Text>
              <StatusTag status={detail?.document.status} />
            </div>
            <Button onClick={() => setActiveVersion(null)}>收起</Button>
          </div>
          <Descriptions bordered column={{ xs: 1, md: 2 }} size="small">
            <Descriptions.Item label="保存原因">{activeVersion.reason || '—'}</Descriptions.Item>
            <Descriptions.Item label="变更说明">{activeVersion.change_summary || '—'}</Descriptions.Item>
            <Descriptions.Item label="模板版本 ID" span={2}>{activeVersion.template_version_id}</Descriptions.Item>
          </Descriptions>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 16, marginTop: 16 }}>
            <div>
              <Text strong>字段数据</Text>
              <pre style={{ maxHeight: 320, overflow: 'auto', background: '#f5f7f9', padding: 12, fontSize: 12 }}>
                {JSON.stringify(activeVersion.data, null, 2)}
              </pre>
            </div>
            <div>
              <Text strong>单元格数据</Text>
              <pre style={{ maxHeight: 320, overflow: 'auto', background: '#f5f7f9', padding: 12, fontSize: 12 }}>
                {JSON.stringify(activeVersion.cells, null, 2)}
              </pre>
            </div>
          </div>
          <Link to={`/documents/${id}/preview`}>前往预览当前资料</Link>
        </div>
      )}
    </>
  );
}
