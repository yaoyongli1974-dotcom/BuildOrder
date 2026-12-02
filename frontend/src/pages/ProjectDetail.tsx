import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Button, Card, Input, Popconfirm, Select, Space, Table, Tag, Typography, message,
} from 'antd';
import {
  CopyOutlined,
  DeleteOutlined,
  EditOutlined,
  EyeOutlined,
  FileAddOutlined,
  HistoryOutlined,
  ImportOutlined,
  PaperClipOutlined,
} from '@ant-design/icons';
import { useNavigate, useParams } from 'react-router-dom';
import { projectsApi } from '../api/projects';
import { categoriesApi, documentsApi, type DocumentQuery } from '../api/documents';
import { getErrorMessage } from '../api/client';
import { PageHeader, ProjectTabs } from '../components';
import ProjectStandardCard from '../components/ProjectStandardCard';
import { ErrorState, LoadingState, StatusTag } from '../components/ui';
import {
  CopyDocumentModal,
  CreateDocumentModal,
  ImportDocumentModal,
  MoveDocumentModal,
} from '../components/DocumentDialogs';
import { categoryOptions, formatDate } from '../utils/format';
import type { DocumentMeta } from '../types/api';

const { Text, Title, Paragraph } = Typography;

export function ProjectDetailPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [query, setQuery] = useState<DocumentQuery>({ page: 1, page_size: 20, search: '', status: undefined, category_id: undefined });
  const [selectedKeys, setSelectedKeys] = useState<React.Key[]>([]);
  const [createOpen, setCreateOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [copyId, setCopyId] = useState<string>();
  const [moveId, setMoveId] = useState<string>();

  const { data: project, isLoading, isError, refetch } = useQuery({
    queryKey: ['project', id],
    queryFn: () => projectsApi.get(id),
  });
  const { data: categories } = useQuery({
    queryKey: ['categories', id],
    queryFn: () => categoriesApi.list(id),
  });
  const { data: documents, isLoading: docsLoading, refetch: refetchDocs } = useQuery({
    queryKey: ['documents', id, query],
    queryFn: () => documentsApi.list(id, query),
  });

  const deleteDoc = useMutation({
    mutationFn: (doc: DocumentMeta) => documentsApi.remove(doc.id),
    onSuccess: () => { message.success('资料已删除'); queryClient.invalidateQueries({ queryKey: ['documents'] }); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const batchMutate = useMutation({
    mutationFn: (payload: { target_category_id?: string; status?: string }) =>
      documentsApi.batch({ document_ids: selectedKeys.map(String), ...payload }),
    onSuccess: (result) => {
      message.success(result.message);
      setSelectedKeys([]);
      queryClient.invalidateQueries({ queryKey: ['documents'] });
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  if (isLoading) return <LoadingState />;
  if (isError || !project) return <ErrorState message="项目详情加载失败" onRetry={() => refetch()} />;

  const brief = [
    ['工程编号', project.code],
    ['建设单位', project.build_unit],
    ['施工单位', project.construction_unit],
    ['监理单位', project.supervision_unit],
    ['设计单位', project.design_unit || '—'],
    ['项目经理', project.project_manager || '—'],
    ['建筑面积', project.building_area ? `${project.building_area} ㎡` : '—'],
    ['层数', project.floors ? `${project.floors} 层` : '—'],
    ['开工日期', formatDate(project.start_date)],
    ['计划竣工', formatDate(project.planned_end_date)],
    ['项目地址', project.address || '—'],
  ];

  return (
    <>
      <PageHeader
        title={project.name}
        subtitle={
          <Space size={8} wrap>
            <StatusTag status={project.status} />
            <Text type="secondary">编号 {project.code} · 最近更新 {formatDate(project.updated_at, true)}</Text>
          </Space>
        }
        extra={
          <Space wrap>
            <Button onClick={() => navigate(`/projects/${project.id}/edit`)} icon={<EditOutlined />}>编辑信息</Button>
            <Button type="primary" icon={<FileAddOutlined />} onClick={() => setCreateOpen(true)} disabled={project.status === 'archived'}>
              新建资料
            </Button>
          </Space>
        }
      />
      <ProjectTabs active="detail" />

      <ProjectStandardCard projectId={project.id} readOnly={project.status === 'archived'} />

      <Card title={<Title level={5} style={{ margin: 0 }}>项目概况</Title>} style={{ marginBottom: 16 }}>
        <div className="project-brief">
          {brief.map(([label, value]) => (
            <div className="project-brief-item" key={label}>
              <span className="project-brief-label">{label}</span>
              <span className="project-brief-value">{value || '—'}</span>
            </div>
          ))}
        </div>
        {project.basic_info && Object.keys(project.basic_info).length > 0 && (
          <Paragraph style={{ marginTop: 16 }} type="secondary">
            扩展信息：{Object.entries(project.basic_info).map(([k, v]) => `${k}=${String(v)}`).join('，')}
          </Paragraph>
        )}
      </Card>

      <Card
        title={<Title level={5} style={{ margin: 0 }}>项目资料</Title>}
        extra={
          <Space wrap>
            <Button icon={<ImportOutlined />} onClick={() => setImportOpen(true)} disabled={project.status === 'archived'}>导入 Excel</Button>
          </Space>
        }
      >
        <div className="tree-toolbar">
          <Input.Search
            allowClear
            placeholder="搜索资料标题或编号"
            style={{ width: 240 }}
            value={query.search}
            onChange={(e) => setQuery((q) => ({ ...q, search: e.target.value, page: 1 }))}
            onSearch={(value) => setQuery((q) => ({ ...q, search: value, page: 1 }))}
          />
          <Select
            allowClear
            placeholder="全部目录"
            style={{ width: 200 }}
            value={query.category_id}
            onChange={(value) => setQuery((q) => ({ ...q, category_id: value, page: 1 }))}
            options={categoryOptions(categories || [])}
          />
          <Select
            allowClear
            placeholder="全部状态"
            style={{ width: 140 }}
            value={query.status}
            onChange={(value) => setQuery((q) => ({ ...q, status: value, page: 1 }))}
            options={[
              { value: 'draft', label: '草稿' },
              { value: 'editing', label: '编制中' },
              { value: 'completed', label: '已完成' },
              { value: 'archived', label: '已归档' },
            ]}
          />
          {selectedKeys.length > 0 && (
            <Space wrap>
              <Tag color="blue">已选 {selectedKeys.length} 项</Tag>
              <Select
                placeholder="批量设置状态"
                style={{ width: 140 }}
                onChange={(value: string) => batchMutate.mutate({ status: value })}
                options={[
                  { value: 'editing', label: '编制中' },
                  { value: 'completed', label: '已完成' },
                  { value: 'archived', label: '已归档' },
                ]}
              />
              <Select
                placeholder="批量移动目录"
                style={{ width: 180 }}
                onChange={(value: string) => batchMutate.mutate({ target_category_id: value })}
                options={categoryOptions(categories || [])}
              />
            </Space>
          )}
        </div>
        <Table<DocumentMeta>
          rowKey="id"
          loading={docsLoading}
          dataSource={documents?.items || []}
          rowSelection={{ selectedRowKeys: selectedKeys, onChange: setSelectedKeys }}
          scroll={{ x: 980 }}
          pagination={{
            current: query.page,
            pageSize: query.page_size,
            total: documents?.total || 0,
            showSizeChanger: true,
            showTotal: (total) => `共 ${total} 份资料`,
            onChange: (page, pageSize) => setQuery((q) => ({ ...q, page, page_size: pageSize })),
          }}
          columns={[
            {
              title: '资料标题',
              dataIndex: 'title',
              render: (title: string, record) => (
                <Button type="link" style={{ padding: 0 }} onClick={() => navigate(`/documents/${record.id}/edit`)}>{title}</Button>
              ),
            },
            { title: '编号', dataIndex: 'code', width: 140, render: (v: string) => v || '—' },
            { title: '状态', dataIndex: 'status', width: 100, render: (v: string) => <StatusTag status={v} /> },
            { title: '版本', dataIndex: 'version', width: 80, render: (v: number) => `V${v}` },
            {
              title: '更新时间',
              dataIndex: 'updated_at',
              width: 150,
              render: (v: string) => <Text type="secondary">{formatDate(v, true)}</Text>,
            },
            {
              title: '操作',
              key: 'actions',
              width: 260,
              fixed: 'right',
              render: (_, record) => (
                <Space size={2} wrap>
                  <Button size="small" type="link" icon={<EditOutlined />} onClick={() => navigate(`/documents/${record.id}/edit`)}>编辑</Button>
                  <Button size="small" type="link" icon={<EyeOutlined />} onClick={() => navigate(`/documents/${record.id}/preview`)}>预览</Button>
                  <Button size="small" type="link" icon={<HistoryOutlined />} onClick={() => navigate(`/documents/${record.id}/versions`)}>版本</Button>
                  <Button size="small" type="link" icon={<PaperClipOutlined />} onClick={() => navigate(`/documents/${record.id}/attachments`)}>附件</Button>
                  <Button size="small" type="link" icon={<CopyOutlined />} onClick={() => setCopyId(record.id)}>复制</Button>
                  <Button size="small" type="link" icon={<EditOutlined />} onClick={() => setMoveId(record.id)}>移动</Button>
                  <Popconfirm title="删除资料" description="删除后不可恢复，确认继续？" onConfirm={() => deleteDoc.mutate(record)}>
                    <Button size="small" type="link" danger icon={<DeleteOutlined />} />
                  </Popconfirm>
                </Space>
              ),
            },
          ]}
          locale={{ emptyText: '暂无匹配资料' }}
        />
      </Card>

      <CreateDocumentModal
        projectId={id}
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={(doc) => navigate(`/documents/${doc.id}/edit`)}
      />
      <ImportDocumentModal
        projectId={id}
        open={importOpen}
        onClose={() => setImportOpen(false)}
        onImported={(doc) => navigate(`/documents/${doc.id}/edit`)}
      />
      {copyId && (
        <CopyDocumentModal
          documentId={copyId}
          open
          onClose={() => setCopyId(undefined)}
          onDone={() => refetchDocs()}
        />
      )}
      {moveId && (
        <MoveDocumentModal
          documentId={moveId}
          open
          onClose={() => setMoveId(undefined)}
          onDone={() => refetchDocs()}
        />
      )}
    </>
  );
}
