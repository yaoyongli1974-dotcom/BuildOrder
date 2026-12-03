import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Empty, Input, Select, Space, Statistic, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ReloadOutlined } from '@ant-design/icons';
import {
  archiveCatalogApi,
  type ArchiveCatalogItem,
  type SaveState,
} from '../api/archiveCatalog';
import { getErrorMessage } from '../api/client';
import { PageHeader, SectionCard } from '../components';

const { Text } = Typography;

const PAGE_SIZE = 50;

const STATE_META: Record<SaveState, { symbol: string; label: string; color: string }> = {
  archive: { symbol: '●', label: '归档保存', color: 'green' },
  process: { symbol: '○', label: '过程保存', color: 'blue' },
  none: { symbol: '—', label: '无标记', color: 'default' },
  unknown: { symbol: '?', label: '待确认', color: 'orange' },
};

function StateCell({ state }: { state: SaveState }) {
  const meta = STATE_META[state] ?? STATE_META.none;
  return (
    <Tag color={meta.color} title={meta.label}>
      {meta.symbol} {meta.label}
    </Tag>
  );
}

export function ArchiveCatalogPage() {
  const [catalogKey, setCatalogKey] = useState('');
  const [categoryCode, setCategoryCode] = useState('');
  const [keyword, setKeyword] = useState('');
  const [page, setPage] = useState(0);

  const catalogsQuery = useQuery({
    queryKey: ['archive-catalog'],
    queryFn: () => archiveCatalogApi.listCatalogs(),
  });
  const catalogs = useMemo(() => catalogsQuery.data ?? [], [catalogsQuery.data]);

  useEffect(() => {
    if (!catalogKey && catalogs.length > 0) {
      setCatalogKey(`${catalogs[0].catalog_code}@@${catalogs[0].catalog_version}`);
    }
  }, [catalogs, catalogKey]);

  const selected = useMemo(
    () => catalogs.find((c) => `${c.catalog_code}@@${c.catalog_version}` === catalogKey),
    [catalogs, catalogKey],
  );

  const itemsQuery = useQuery({
    queryKey: ['archive-catalog-items', catalogKey, categoryCode, keyword, page],
    queryFn: () =>
      archiveCatalogApi.listItems({
        catalog_code: selected?.catalog_code,
        catalog_version: selected?.catalog_version,
        category_code: categoryCode || undefined,
        q: keyword || undefined,
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
      }),
    enabled: Boolean(selected),
  });

  const items = itemsQuery.data ?? [];
  const filtered = Boolean(categoryCode || keyword);
  const hasNext = items.length === PAGE_SIZE;

  const columns: ColumnsType<ArchiveCatalogItem> = [
    { title: '序号', dataIndex: 'item_no', width: 70, align: 'right' },
    {
      title: '类别',
      dataIndex: 'category_code',
      width: 150,
      render: (code: string, row) => (
        <Space direction="vertical" size={0}>
          <Text strong>{code || '—'}</Text>
          {row.category_name ? <Text type="secondary" style={{ fontSize: 12 }}>{row.category_name}</Text> : null}
        </Space>
      ),
    },
    {
      title: '工程资料名称',
      dataIndex: 'name',
      render: (name: string, row) => (
        <Space direction="vertical" size={0}>
          <Text>{name}</Text>
          {row.group_title ? (
            <Text type="secondary" style={{ fontSize: 12 }}>
              分组：{row.group_title}
            </Text>
          ) : null}
          {row.note ? (
            <Text type="warning" style={{ fontSize: 12 }}>
              {row.note}
            </Text>
          ) : null}
        </Space>
      ),
    },
    { title: '资料来源', dataIndex: 'source', width: 130, render: (v: string) => v || '—' },
    {
      title: '施工单位',
      dataIndex: 'construction_state',
      width: 130,
      render: (v: SaveState) => <StateCell state={v} />,
    },
    {
      title: '监理单位',
      dataIndex: 'supervision_state',
      width: 130,
      render: (v: SaveState) => <StateCell state={v} />,
    },
    {
      title: '建设单位',
      dataIndex: 'owner_state',
      width: 130,
      render: (v: SaveState) => <StateCell state={v} />,
    },
    {
      title: '城建档案馆',
      dataIndex: 'archive_state',
      width: 130,
      render: (v: SaveState) => <StateCell state={v} />,
    },
    { title: '页码', dataIndex: 'page_no', width: 70, align: 'right', render: (v: number | null) => v ?? '—' },
  ];

  return (
    <div>
      <PageHeader
        title="归档目录参考"
        subtitle="JGJ/T 185-2009 附录 A 表 A.2.1 的结构化结果。这是参考数据，不属于任何项目。"
      />

      <Alert
        type="warning"
        showIcon
        style={{ marginBottom: 16 }}
        message="未与官方原文核对，不得作为合规依据"
        description="● 归档保存、○ 过程保存为原表标注；标为「待确认」的 3 处符号压在跨页缝上，尚未核定。"
      />

      <SectionCard title="目录清单">
        <Space wrap size="large" align="end">
          <div>
            <Text type="secondary" style={{ display: 'block', marginBottom: 4 }}>
              选择目录
            </Text>
            <Select
              style={{ minWidth: 320 }}
              value={catalogKey || undefined}
              placeholder={catalogsQuery.isLoading ? '加载中…' : '暂无已导入的归档目录'}
              onChange={(value) => {
                setCatalogKey(value);
                setPage(0);
              }}
              options={catalogs.map((c) => ({
                value: `${c.catalog_code}@@${c.catalog_version}`,
                label: `${c.catalog_code}（${c.catalog_version}）· ${c.total} 条`,
              }))}
            />
          </div>
          {selected ? (
            <>
              <Statistic title="条目总数" value={selected.total} />
              <Statistic title="归档保存（施工）" value={selected.archived} />
              <Statistic title="待确认" value={selected.unknown} valueStyle={{ color: selected.unknown ? '#d46b08' : undefined }} />
            </>
          ) : null}
          <Button
            icon={<ReloadOutlined />}
            onClick={() => {
              catalogsQuery.refetch();
              itemsQuery.refetch();
            }}
          >
            刷新
          </Button>
        </Space>
      </SectionCard>

      <SectionCard
        title="目录条目"
        extra={
          <Space wrap>
            <Input
              allowClear
              style={{ width: 140 }}
              placeholder="类别，如 C4"
              value={categoryCode}
              onChange={(e) => {
                setCategoryCode(e.target.value.trim().toUpperCase());
                setPage(0);
              }}
            />
            <Input.Search
              allowClear
              style={{ width: 260 }}
              placeholder="按资料名称搜索"
              onSearch={(value) => {
                setKeyword(value.trim());
                setPage(0);
              }}
            />
          </Space>
        }
      >
        {catalogsQuery.isError ? (
          <Alert type="error" showIcon message={getErrorMessage(catalogsQuery.error)} />
        ) : null}

        <Table<ArchiveCatalogItem>
          rowKey="id"
          size="small"
          loading={itemsQuery.isLoading}
          columns={columns}
          dataSource={items}
          pagination={false}
          scroll={{ x: 1180 }}
          locale={{
            emptyText: (
              <Empty
                description={
                  selected ? '当前筛选没有条目' : '尚未导入归档目录，请先用脚本导入 CSV'
                }
              />
            ),
          }}
        />

        <Space style={{ marginTop: 16 }}>
          <Button disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
            上一页
          </Button>
          <Text type="secondary">
            第 {page + 1} 页 · 本页 {items.length} 条
            {!filtered && selected ? ` · 共 ${selected.total} 条` : ''}
          </Text>
          <Button disabled={!hasNext} onClick={() => setPage((p) => p + 1)}>
            下一页
          </Button>
        </Space>
      </SectionCard>
    </div>
  );
}
