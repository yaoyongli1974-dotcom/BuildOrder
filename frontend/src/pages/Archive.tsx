import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Card, Col, Form, Input, Modal, Row, Select, Space, Statistic, Table, Tag, Typography, message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  CloudDownloadOutlined,
  DeleteOutlined,
  EditOutlined,
  LockOutlined,
  PlusOutlined,
  ReloadOutlined,
  SendOutlined,
} from '@ant-design/icons';
import { useParams, useSearchParams } from 'react-router-dom';
import {
  archiveApi, type ArchiveItem, type ArchiveVolume, type VolumeCategory,
} from '../api/archive';
import {
  archiveCatalogApi, type ArchiveCatalogItem, type ArchiveCatalogSummary,
} from '../api/archiveCatalog';
import { documentsApi } from '../api/documents';
import type { DocumentMeta } from '../types/api';
import { ApiException, getErrorMessage } from '../api/client';
import {
  EmptyState, ErrorState, Hint, LoadingState, PageHeader, ProjectTabs, SectionCard,
  confirmAction, confirmDanger,
} from '../components';
import { downloadBlob } from '../utils/format';

const { Text } = Typography;

const VOLUME_STATUS: Record<string, { label: string; color: string }> = {
  draft: { label: '草稿', color: 'default' },
  locked: { label: '已锁定', color: 'blue' },
  handed_over: { label: '已移交', color: 'green' },
};

const VOLUME_CATEGORY: Record<string, string> = {
  construction: '施工资料',
  supervision: '监理资料',
  acceptance: '验收资料',
  completion: '竣工资料',
  other: '其他',
};

const DOCUMENT_STATUS: Record<string, { label: string; color: string }> = {
  approved: { label: '已通过', color: 'green' },
  archived: { label: '已归档', color: 'orange' },
  completed: { label: '已完成', color: 'blue' },
  editing: { label: '编制中', color: 'geekblue' },
  draft: { label: '草稿', color: 'default' },
};

interface VolumeFormValues {
  title: string;
  category?: VolumeCategory;
  volume_no?: string;
  remark?: string;
}

interface AddItemFormValues {
  document_id: string;
  archive_code?: string;
  note?: string;
  catalog_key?: string;
  catalog_item_id?: string;
}

interface EditItemFormValues {
  archive_code?: string;
  note?: string;
}

interface HandoverFormValues {
  handover_to: string;
  handover_at?: string;
  evidence?: string;
}

function errorMessage(error: unknown, overrides: Record<string, string> = {}): string {
  if (error instanceof ApiException && overrides[error.code]) return overrides[error.code];
  if (error instanceof ApiException && error.code === 'VOLUME_HAS_UNAPPROVED') {
    const ids = (error.details as { document_ids?: string[] } | null)?.document_ids ?? [];
    return ids.length ? `卷内还有 ${ids.length} 份资料未通过审核，不能锁定` : error.message;
  }
  return getErrorMessage(error);
}

export default function ArchivePage() {
  const { id: projectId = '' } = useParams();
  const qc = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const pendingCatalogId = searchParams.get('catalog_item_id') || '';
  const pendingCatalogCode = searchParams.get('catalog_code') || '';
  const pendingCatalogVersion = searchParams.get('catalog_version') || '';
  const pendingCatalogLabel = searchParams.get('label') || '';
  const [selectedVolumeId, setSelectedVolumeId] = useState<string | undefined>(
    () => searchParams.get('volume_id') || undefined,
  );
  const [selectionInitialized, setSelectionInitialized] = useState(
    () => Boolean(searchParams.get('volume_id')),
  );
  const [volumeModalOpen, setVolumeModalOpen] = useState(false);
  const [editingVolume, setEditingVolume] = useState<ArchiveVolume | null>(null);
  const [addItemOpen, setAddItemOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<ArchiveItem | null>(null);
  const [handoverOpen, setHandoverOpen] = useState(false);
  const [volumeForm] = Form.useForm<VolumeFormValues>();
  const [addItemForm] = Form.useForm<AddItemFormValues>();
  const [editItemForm] = Form.useForm<EditItemFormValues>();
  const [handoverForm] = Form.useForm<HandoverFormValues>();
  const catalogKeyValue = Form.useWatch('catalog_key', addItemForm);

  const volumesQuery = useQuery({
    queryKey: ['archive-volumes', projectId],
    queryFn: () => archiveApi.list(projectId),
    enabled: Boolean(projectId),
  });
  const summaryQuery = useQuery({
    queryKey: ['archive-summary', projectId],
    queryFn: () => archiveApi.summary(projectId),
    enabled: Boolean(projectId),
  });
  const detailQuery = useQuery({
    queryKey: ['archive-volume', projectId, selectedVolumeId],
    queryFn: () => archiveApi.get(projectId, selectedVolumeId!),
    enabled: Boolean(projectId && selectedVolumeId),
  });
  const archivableQuery = useQuery({
    queryKey: ['archivable-documents', projectId],
    queryFn: async () => {
      const [approved, archived] = await Promise.all([
        documentsApi.list(projectId, { status: 'approved', page: 1, page_size: 200 }),
        documentsApi.list(projectId, { status: 'archived', page: 1, page_size: 200 }),
      ]);
      const merged = new Map<string, DocumentMeta>();
      [...approved.items, ...archived.items].forEach((doc) => merged.set(doc.id, doc));
      return Array.from(merged.values());
    },
    enabled: Boolean(projectId) && addItemOpen,
  });
  const catalogsQuery = useQuery({
    queryKey: ['archive-catalog'],
    queryFn: () => archiveCatalogApi.listCatalogs(),
    enabled: addItemOpen,
  });
  const catalogItemsQuery = useQuery({
    queryKey: ['archive-catalog-items-link', catalogKeyValue],
    queryFn: () => {
      const [code, version] = (catalogKeyValue || '').split('@@');
      return archiveCatalogApi.listItems({
        catalog_code: code,
        catalog_version: version,
        limit: 500,
      });
    },
    enabled: addItemOpen && Boolean(catalogKeyValue),
  });
  const catalogs: ArchiveCatalogSummary[] = catalogsQuery.data ?? [];
  const catalogItems: ArchiveCatalogItem[] = catalogItemsQuery.data ?? [];

  const volumes = useMemo(() => volumesQuery.data ?? [], [volumesQuery.data]);
  const selectedVolume = detailQuery.data?.volume
    ?? volumes.find((volume) => volume.id === selectedVolumeId);
  const items = useMemo(() => detailQuery.data?.items ?? [], [detailQuery.data?.items]);
  const readOnly = Boolean(selectedVolume && selectedVolume.status !== 'draft');
  const handedOver = selectedVolume?.status === 'handed_over';
  const locked = selectedVolume?.status === 'locked';
  const archivedDocumentIds = useMemo(
    () => new Set(items.map((item) => item.document_id)),
    [items],
  );
  const availableDocuments = useMemo(
    () => (archivableQuery.data ?? []).filter((doc) => !archivedDocumentIds.has(doc.id)),
    [archivableQuery.data, archivedDocumentIds],
  );
  const summary = summaryQuery.data ?? {
    volumes: volumes.length,
    items: volumes.reduce((total, volume) => total + volume.item_count, 0),
    by_status: {},
  };

  useEffect(() => {
    if (!selectionInitialized) {
      if (volumes.length > 0) {
        setSelectedVolumeId(volumes[0].id);
        setSelectionInitialized(true);
      }
      return;
    }
    if (volumes.length === 0 && selectedVolumeId) setSelectedVolumeId(undefined);
  }, [selectedVolumeId, selectionInitialized, volumes]);

  const refresh = (volumeId?: string) => {
    void qc.invalidateQueries({ queryKey: ['archive-volumes', projectId] });
    void qc.invalidateQueries({ queryKey: ['archive-summary', projectId] });
    if (volumeId) {
      void qc.invalidateQueries({ queryKey: ['archive-volume', projectId, volumeId] });
    }
  };

  const openCreateVolume = () => {
    setEditingVolume(null);
    volumeForm.resetFields();
    volumeForm.setFieldsValue({ category: 'construction' });
    setVolumeModalOpen(true);
  };

  const openEditVolume = (volume: ArchiveVolume) => {
    setEditingVolume(volume);
    volumeForm.setFieldsValue({
      title: volume.title,
      category: volume.category as VolumeCategory,
      remark: volume.remark,
    });
    setVolumeModalOpen(true);
  };

  const saveVolume = useMutation({
    mutationFn: (values: VolumeFormValues) => {
      if (editingVolume) {
        return archiveApi.update(projectId, editingVolume.id, {
          title: values.title,
          category: values.category,
          remark: values.remark,
        });
      }
      return archiveApi.create(projectId, {
        volume_no: values.volume_no?.trim() || undefined,
        title: values.title,
        category: values.category || 'construction',
        remark: values.remark,
      });
    },
    onSuccess: (volume) => {
      message.success(editingVolume ? '案卷已更新' : '案卷已创建');
      setVolumeModalOpen(false);
      setEditingVolume(null);
      volumeForm.resetFields();
      setSelectedVolumeId(volume.id);
      refresh(volume.id);
    },
    onError: (error) => message.error(errorMessage(error)),
  });

  const deleteVolume = useMutation({
    mutationFn: (volume: ArchiveVolume) => archiveApi.remove(projectId, volume.id),
    onSuccess: (_, volume) => {
      message.success('案卷已删除');
      if (selectedVolumeId === volume.id) {
        const remaining = volumes.filter((item) => item.id !== volume.id);
        setSelectedVolumeId(remaining[0]?.id);
      }
      refresh();
    },
    onError: (error) => message.error(errorMessage(error)),
  });

  const lockVolume = useMutation({
    mutationFn: (volume: ArchiveVolume) => archiveApi.lock(projectId, volume.id),
    onSuccess: (volume) => {
      message.success('案卷已锁定');
      refresh(volume.id);
    },
    onError: (error) => message.error(errorMessage(error, {
      EMPTY_VOLUME: '空卷不能锁定，请先添加资料',
    })),
  });

  const addItem = useMutation({
    mutationFn: (values: AddItemFormValues) => archiveApi.addItem(projectId, selectedVolumeId!, {
      document_id: values.document_id,
      archive_code: values.archive_code?.trim() || undefined,
      note: values.note,
      ...(values.catalog_item_id ? { catalog_item_id: values.catalog_item_id } : {}),
    }),
    onSuccess: () => {
      message.success(pendingCatalogId ? '资料已加入案卷并挂接目录条目' : '资料已加入案卷');
      setAddItemOpen(false);
      addItemForm.resetFields();
      if (pendingCatalogId) setSearchParams({}, { replace: true });
      if (selectedVolumeId) refresh(selectedVolumeId);
    },
    onError: (error) => message.error(errorMessage(error, {
      ARCHIVE_CODE_EXISTS: '档号已被使用，请更换档号',
      DOCUMENT_NOT_APPROVED_FOR_ARCHIVE: '资料需先通过审核才能组卷',
    })),
  });

  const updateItem = useMutation({
    mutationFn: (values: EditItemFormValues) => archiveApi.updateItem(projectId, editingItem!.id, {
      archive_code: values.archive_code?.trim() ?? '',
      note: values.note,
    }),
    onSuccess: () => {
      message.success('卷内条目已更新');
      setEditingItem(null);
      editItemForm.resetFields();
      if (selectedVolumeId) refresh(selectedVolumeId);
    },
    onError: (error) => message.error(errorMessage(error, {
      ARCHIVE_CODE_EXISTS: '档号已被使用，请更换档号',
    })),
  });

  const deleteItem = useMutation({
    mutationFn: (item: ArchiveItem) => archiveApi.removeItem(projectId, item.id),
    onSuccess: () => {
      message.success('已移出案卷');
      if (selectedVolumeId) refresh(selectedVolumeId);
    },
    onError: (error) => message.error(errorMessage(error)),
  });

  const reorderItems = useMutation({
    mutationFn: (itemIds: string[]) => archiveApi.reorder(projectId, selectedVolumeId!, itemIds),
    onSuccess: () => {
      message.success('卷内顺序已更新');
      if (selectedVolumeId) refresh(selectedVolumeId);
    },
    onError: (error) => message.error(errorMessage(error)),
  });

  const handover = useMutation({
    mutationFn: (values: HandoverFormValues) => archiveApi.handover(projectId, selectedVolumeId!, {
      handover_to: values.handover_to,
      handover_at: values.handover_at?.trim() || undefined,
      handover_evidence: values.evidence?.trim() ? { note: values.evidence.trim() } : {},
    }),
    onSuccess: (volume) => {
      message.success('移交完成，案卷已只读');
      setHandoverOpen(false);
      handoverForm.resetFields();
      refresh(volume.id);
    },
    onError: (error) => message.error(errorMessage(error, {
      VOLUME_NOT_LOCKED: '只有已锁定的案卷可以移交',
    })),
  });

  const exportVolume = useMutation({
    mutationFn: (volume: ArchiveVolume) => archiveApi.downloadExport(projectId, volume.id),
    onSuccess: ({ blob, fileName }) => {
      downloadBlob(blob, fileName);
      message.success('交付包已导出');
    },
    onError: (error) => message.error(errorMessage(error)),
  });

  const handleDeleteVolume = async (volume: ArchiveVolume) => {
    const confirmed = await confirmDanger(
      '删除案卷',
      `确定删除「${volume.volume_no} · ${volume.title}」吗？卷内条目将一并删除。`,
    );
    if (confirmed) deleteVolume.mutate(volume);
  };

  const handleLock = async (volume: ArchiveVolume) => {
    const confirmed = await confirmAction(
      '锁定案卷',
      '锁定后卷内资料不可增删改，只能移交或导出。确定继续吗？',
      '锁定',
    );
    if (confirmed) lockVolume.mutate(volume);
  };

  const handleDeleteItem = async (item: ArchiveItem) => {
    const confirmed = await confirmDanger('移出卷内资料', `确定把「${item.title_snapshot}」移出案卷吗？`);
    if (confirmed) deleteItem.mutate(item);
  };

  const handleMove = (index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= items.length || reorderItems.isPending) return;
    const next = [...items];
    [next[index], next[target]] = [next[target], next[index]];
    reorderItems.mutate(next.map((item) => item.id));
  };

  const openEditItem = (item: ArchiveItem) => {
    setEditingItem(item);
    editItemForm.setFieldsValue({
      archive_code: item.archive_code,
      note: item.note,
    });
  };

  const volumeColumns: ColumnsType<ArchiveVolume> = [
    { title: '档号', dataIndex: 'volume_no', width: 100 },
    { title: '题名', dataIndex: 'title', ellipsis: true },
    {
      title: '状态',
      dataIndex: 'status',
      width: 90,
      render: (value: string) => (
        <Tag color={VOLUME_STATUS[value]?.color}>{VOLUME_STATUS[value]?.label || value}</Tag>
      ),
    },
    { title: '件数', dataIndex: 'item_count', width: 60, align: 'center' },
    {
      title: '操作',
      key: 'actions',
      width: 230,
      render: (_, volume) => (
        <Space size={0} wrap onClick={(event) => event.stopPropagation()}>
          <Button
            size="small"
            type="link"
            icon={<EditOutlined />}
            disabled={volume.status !== 'draft'}
            onClick={() => openEditVolume(volume)}
          >
            编辑
          </Button>
          {volume.status === 'draft' && (
            <Button
              size="small"
              type="link"
              danger
              icon={<DeleteOutlined />}
              onClick={() => void handleDeleteVolume(volume)}
            >
              删除
            </Button>
          )}
          {volume.status === 'draft' && (
            <Button
              size="small"
              type="link"
              icon={<LockOutlined />}
              loading={lockVolume.isPending}
              onClick={() => void handleLock(volume)}
            >
              锁定
            </Button>
          )}
          {volume.status === 'locked' && (
            <Button
              size="small"
              type="link"
              icon={<SendOutlined />}
              onClick={() => {
                setSelectedVolumeId(volume.id);
                handoverForm.resetFields();
                setHandoverOpen(true);
              }}
            >
              移交
            </Button>
          )}
          <Button
            size="small"
            type="link"
            icon={<CloudDownloadOutlined />}
            disabled={volume.item_count === 0}
            loading={exportVolume.isPending}
            onClick={() => exportVolume.mutate(volume)}
          >
            导出
          </Button>
        </Space>
      ),
    },
  ];

  const itemColumns: ColumnsType<ArchiveItem> = [
    { title: '序号', dataIndex: 'order_no', width: 64, align: 'center' },
    { title: '档号', dataIndex: 'archive_code', width: 130, render: (value: string) => value || '—' },
    { title: '资料名称', dataIndex: 'title_snapshot', ellipsis: true },
    {
      title: '版本',
      dataIndex: 'version_snapshot',
      width: 80,
      render: (value: number) => `V${value}`,
    },
    {
      title: '资料状态',
      dataIndex: 'document_status',
      width: 100,
      render: (value: string) => (
        <Tag color={DOCUMENT_STATUS[value]?.color}>{DOCUMENT_STATUS[value]?.label || value || '—'}</Tag>
      ),
    },
    {
      title: '目录',
      dataIndex: 'catalog_item_id',
      width: 90,
      render: (value?: string | null) => (
        value ? <Tag color="green">已挂接</Tag> : <Text type="secondary">—</Text>
      ),
    },
    { title: '备注', dataIndex: 'note', width: 160, render: (value: string) => value || '—' },
    ...(readOnly ? [] : [{
      title: '操作',
      key: 'item-actions',
      width: 210,
      render: (_: unknown, item: ArchiveItem, index: number) => (
        <Space size={0} wrap>
          <Button
            size="small"
            type="text"
            icon={<ArrowUpOutlined />}
            aria-label="上移"
            disabled={index === 0 || reorderItems.isPending}
            onClick={() => handleMove(index, -1)}
          />
          <Button
            size="small"
            type="text"
            icon={<ArrowDownOutlined />}
            aria-label="下移"
            disabled={index === items.length - 1 || reorderItems.isPending}
            onClick={() => handleMove(index, 1)}
          />
          <Button size="small" type="link" onClick={() => openEditItem(item)}>编辑</Button>
          <Button size="small" type="link" danger onClick={() => void handleDeleteItem(item)}>删除</Button>
        </Space>
      ),
    }]),
  ];

  const clearPendingCatalog = () => setSearchParams({}, { replace: true });

  const openAddItem = (withCatalog = false) => {
    addItemForm.resetFields();
    if (withCatalog && pendingCatalogId) {
      addItemForm.setFieldsValue({
        catalog_key: pendingCatalogCode
          ? `${pendingCatalogCode}@@${pendingCatalogVersion}`
          : undefined,
        catalog_item_id: pendingCatalogId,
      });
    }
    setAddItemOpen(true);
  };

  if (volumesQuery.isLoading) return <LoadingState />;
  if (volumesQuery.isError) {
    return <ErrorState message="案卷列表加载失败" onRetry={() => volumesQuery.refetch()} />;
  }

  const detailExtra = selectedVolume && (
    <Space>
      {selectedVolume.status === 'draft' && (
        <Button
          type="primary"
          size="small"
          icon={<PlusOutlined />}
          onClick={() => {
            openAddItem();
          }}
        >
          添加资料
        </Button>
      )}
      {locked && (
        <Button
          size="small"
          icon={<SendOutlined />}
          onClick={() => {
            handoverForm.resetFields();
            setHandoverOpen(true);
          }}
        >
          移交
        </Button>
      )}
      <Button
        size="small"
        icon={<CloudDownloadOutlined />}
        disabled={items.length === 0}
        loading={exportVolume.isPending}
        onClick={() => exportVolume.mutate(selectedVolume)}
      >
        导出
      </Button>
    </Space>
  );

  return (
    <>
      <PageHeader
        title="组卷归档"
        subtitle="按案卷组织已通过审核的资料；草稿可编辑，锁定后只能移交或导出，移交后整卷只读。"
        extra={(
          <Space>
            <Button icon={<ReloadOutlined />} onClick={() => { volumesQuery.refetch(); summaryQuery.refetch(); }}>
              刷新
            </Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreateVolume}>新建案卷</Button>
          </Space>
        )}
      />
      <ProjectTabs active="archive" />

      {pendingCatalogId && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message={`来自缺项对照：${pendingCatalogLabel || '所选目录条目'}`}
          description="选择一个草稿案卷后添加资料，该资料会挂接到这个目录条目；缺项统计随之更新。"
          action={(
            <Space>
              <Button
                type="primary"
                size="small"
                onClick={() => {
                  if (!selectedVolume) {
                    if (volumes.length === 0) openCreateVolume();
                    else message.info('请先在左侧选择一个草稿案卷');
                    return;
                  }
                  if (readOnly) {
                    message.info('该案卷已锁定，请选择或新建草稿案卷');
                    return;
                  }
                  openAddItem(true);
                }}
              >
                添加资料
              </Button>
              <Button size="small" onClick={clearPendingCatalog}>忽略</Button>
            </Space>
          )}
        />
      )}

      {handedOver && (
        <Alert
          type="success"
          showIcon
          style={{ marginBottom: 12 }}
          message="已移交，只读"
          description={`接收单位：${selectedVolume?.handover_to || '—'} · 移交时间：${selectedVolume?.handover_at || '—'}。本卷及卷内资料不可再修改。`}
        />
      )}

      <Row gutter={12} style={{ marginBottom: 12 }}>
        <Col span={8}><Card size="small"><Statistic title="案卷总数" value={summary.volumes} /></Card></Col>
        <Col span={8}><Card size="small"><Statistic title="卷内资料" value={summary.items} /></Card></Col>
        <Col span={8}>
          <Card size="small">
            <Statistic title="已移交" value={summary.by_status?.handed_over || 0} />
          </Card>
        </Col>
      </Row>

      <Row gutter={12}>
        <Col xs={24} xl={10}>
          <SectionCard title={`案卷列表（${volumes.length}）`}>
            {volumes.length === 0 ? (
              <EmptyState
                description="还没有案卷。新建案卷后，才能把已通过审核的资料加入卷内。"
                extra={<Button type="primary" onClick={openCreateVolume}>新建案卷</Button>}
              />
            ) : (
              <Table<ArchiveVolume>
                rowKey="id"
                size="small"
                dataSource={volumes}
                pagination={false}
                columns={volumeColumns}
                onRow={(volume) => ({
                  onClick: () => setSelectedVolumeId(volume.id),
                  style: { cursor: 'pointer' },
                })}
                rowClassName={(volume) => (volume.id === selectedVolumeId ? 'ant-table-row-selected' : '')}
              />
            )}
          </SectionCard>
        </Col>
        <Col xs={24} xl={14}>
          <SectionCard
            title={selectedVolume
              ? `${selectedVolume.volume_no} · ${selectedVolume.title}`
              : '卷内目录'}
            extra={detailExtra || undefined}
          >
            {!selectedVolume ? (
              <EmptyState description="请从左侧选择一个案卷，查看卷内目录。" />
            ) : detailQuery.isLoading ? (
              <LoadingState />
            ) : detailQuery.isError ? (
              <ErrorState message="案卷详情加载失败" onRetry={() => detailQuery.refetch()} />
            ) : (
              <>
                {locked && !handedOver && (
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 12 }}
                    message="案卷已锁定"
                    description="锁定后卷内资料不可增删改，只能移交或导出。"
                  />
                )}
                <Space wrap style={{ marginBottom: 8 }}>
                  <Tag color={VOLUME_STATUS[selectedVolume.status]?.color}>
                    {VOLUME_STATUS[selectedVolume.status]?.label || selectedVolume.status}
                  </Tag>
                  <Text type="secondary">
                    类别：{VOLUME_CATEGORY[selectedVolume.category] || selectedVolume.category}
                  </Text>
                  <Text type="secondary">件数：{items.length}</Text>
                  {selectedVolume.remark && <Text type="secondary">备注：{selectedVolume.remark}</Text>}
                </Space>
                {selectedVolume.status === 'draft' && (
                  <Hint>锁定条件：卷内至少一份资料，且全部资料已通过审核。档号在同一项目内唯一。</Hint>
                )}
                <Table<ArchiveItem>
                  style={{ marginTop: 8 }}
                  rowKey="id"
                  size="small"
                  dataSource={items}
                  pagination={false}
                  columns={itemColumns}
                  locale={{
                    emptyText: (
                      <EmptyState
                        description={selectedVolume.status === 'draft'
                          ? '卷内还没有资料。添加资料时只列出已通过审核或已归档的资料。'
                          : '卷内还没有资料。'}
                      />
                    ),
                  }}
                />
              </>
            )}
          </SectionCard>
        </Col>
      </Row>

      <Modal
        title={editingVolume ? '编辑案卷' : '新建案卷'}
        open={volumeModalOpen}
        onCancel={() => { setVolumeModalOpen(false); setEditingVolume(null); volumeForm.resetFields(); }}
        onOk={() => volumeForm.submit()}
        confirmLoading={saveVolume.isPending}
        destroyOnClose
      >
        <Form form={volumeForm} layout="vertical" onFinish={(values) => saveVolume.mutate(values)}>
          <Form.Item name="title" label="题名" rules={[{ required: true, message: '请填写案卷题名' }]}>
            <Input maxLength={255} placeholder="例如：主体结构施工资料" />
          </Form.Item>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="category" label="类别" style={{ flex: 1 }}>
              <Select
                options={Object.entries(VOLUME_CATEGORY).map(([value, label]) => ({ value, label }))}
              />
            </Form.Item>
            {!editingVolume && (
              <Form.Item
                name="volume_no"
                label="档号（可选）"
                style={{ flex: 1 }}
                tooltip="留空自动生成 VOL-001；档号在项目内唯一"
              >
                <Input maxLength={64} placeholder="留空自动生成" />
              </Form.Item>
            )}
          </Space>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={3} maxLength={2000} showCount placeholder="案卷说明（可选）" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="添加卷内资料"
        open={addItemOpen}
        onCancel={() => { setAddItemOpen(false); addItemForm.resetFields(); }}
        onOk={() => addItemForm.submit()}
        confirmLoading={addItem.isPending}
        destroyOnClose
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message="只有已通过审核或已归档的资料可以组卷"
          description="选择资料时仅列出 approved / archived 状态；未通过审核的资料后端会拒绝。"
        />
        <Form form={addItemForm} layout="vertical" onFinish={(values) => addItem.mutate(values)}>
          <Form.Item name="document_id" label="资料" rules={[{ required: true, message: '请选择资料' }]}>
            <Select
              showSearch
              optionFilterProp="label"
              loading={archivableQuery.isLoading}
              placeholder="搜索并选择已通过审核的资料"
              options={availableDocuments.map((doc) => ({
                value: doc.id,
                label: `${doc.title}${doc.code ? ` · ${doc.code}` : ''}`,
              }))}
              notFoundContent={archivableQuery.isLoading ? '加载中…' : '资料需先通过审核才能组卷'}
            />
          </Form.Item>
          <Form.Item
            name="archive_code"
            label="档号（可选）"
            tooltip="档号在同一项目内唯一；留空表示暂不编制档号"
          >
            <Input maxLength={64} placeholder="例如：JZ-001" />
          </Form.Item>
          <Form.Item
            name="catalog_key"
            label="归档目录（可选）"
            tooltip="挂接后，归档目录缺项对照会把这份资料算作已归档"
          >
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              loading={catalogsQuery.isLoading}
              placeholder="不挂接归档目录"
              onChange={() => addItemForm.setFieldValue('catalog_item_id', undefined)}
              options={catalogs.map((catalog) => ({
                value: `${catalog.catalog_code}@@${catalog.catalog_version}`,
                label: `${catalog.catalog_code}（${catalog.catalog_version}）· ${catalog.total} 条`,
              }))}
            />
          </Form.Item>
          <Form.Item name="catalog_item_id" label="目录条目（可选）">
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              disabled={!catalogKeyValue}
              loading={catalogItemsQuery.isLoading}
              placeholder={catalogKeyValue ? '搜索并选择目录条目' : '请先选择归档目录'}
              notFoundContent={catalogItemsQuery.isLoading ? '加载中…' : '该目录没有条目'}
              options={catalogItems.map((item) => ({
                value: item.id,
                label: `${item.item_no} · ${item.name}`,
              }))}
            />
          </Form.Item>
          <Form.Item name="note" label="备注">
            <Input.TextArea rows={2} maxLength={500} showCount placeholder="卷内备注（可选）" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="编辑卷内条目"
        open={Boolean(editingItem)}
        onCancel={() => { setEditingItem(null); editItemForm.resetFields(); }}
        onOk={() => editItemForm.submit()}
        confirmLoading={updateItem.isPending}
        destroyOnClose
      >
        <Text type="secondary">{editingItem?.title_snapshot}</Text>
        <Form form={editItemForm} layout="vertical" style={{ marginTop: 12 }} onFinish={(values) => updateItem.mutate(values)}>
          <Form.Item name="archive_code" label="档号">
            <Input maxLength={64} placeholder="档号在同一项目内唯一" />
          </Form.Item>
          <Form.Item name="note" label="备注">
            <Input.TextArea rows={3} maxLength={500} showCount />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="移交案卷"
        open={handoverOpen}
        onCancel={() => { setHandoverOpen(false); handoverForm.resetFields(); }}
        onOk={() => handoverForm.submit()}
        confirmLoading={handover.isPending}
        destroyOnClose
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="移交后案卷及卷内资料全部只读"
          description="请确认接收单位与移交凭据；移交操作不可在界面撤销。"
        />
        <Form form={handoverForm} layout="vertical" onFinish={(values) => handover.mutate(values)}>
          <Form.Item
            name="handover_to"
            label="接收单位"
            rules={[{ required: true, message: '请填写接收单位' }]}
          >
            <Input maxLength={255} placeholder="例如：城建档案馆 / 建设单位" />
          </Form.Item>
          <Form.Item name="handover_at" label="移交时间（可选）">
            <Input maxLength={32} placeholder="YYYY-MM-DD HH:mm:ss，留空使用当前时间" />
          </Form.Item>
          <Form.Item name="evidence" label="移交说明 / 凭据（可选）">
            <Input.TextArea rows={3} maxLength={500} showCount placeholder="例如：移交清单编号、签收人" />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
