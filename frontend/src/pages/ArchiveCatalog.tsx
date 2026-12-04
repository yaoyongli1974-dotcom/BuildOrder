import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Checkbox,
  Empty,
  Input,
  Progress,
  Select,
  Space,
  Statistic,
  Table,
  Tag,
  Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ReloadOutlined } from '@ant-design/icons';
import { Link } from 'react-router-dom';
import {
  archiveCatalogApi,
  type ArchiveCatalogItem,
  type CatalogCoverageItem,
  type SaveState,
} from '../api/archiveCatalog';
import { projectsApi } from '../api/projects';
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
  const [projectId, setProjectId] = useState('');
  const [projectLabel, setProjectLabel] = useState('');
  const [projectSearch, setProjectSearch] = useState('');
  const [debouncedProjectSearch, setDebouncedProjectSearch] = useState('');
  const [missingOnly, setMissingOnly] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedProjectSearch(projectSearch.trim()), 300);
    return () => clearTimeout(timer);
  }, [projectSearch]);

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

  const projectsQuery = useQuery({
    queryKey: ['projects', 'archive-catalog-picker', debouncedProjectSearch],
    queryFn: () =>
      projectsApi.list({
        page_size: 100,
        search: debouncedProjectSearch || undefined,
      }),
  });
  const projects = useMemo(() => projectsQuery.data?.items ?? [], [projectsQuery.data]);
  // 远程搜索会刷新候选列表，已选项目可能不在新结果里；补一个占位选项，避免下拉显示裸 id。
  const projectOptions = useMemo(() => {
    const options = projects.map((p) => ({
      value: p.id,
      label: `${p.name}（${p.code}）`,
    }));
    if (projectId && !options.some((opt) => opt.value === projectId)) {
      options.unshift({ value: projectId, label: projectLabel || projectId });
    }
    return options;
  }, [projects, projectId, projectLabel]);

  const coverageQuery = useQuery({
    queryKey: [
      'archive-catalog-coverage',
      projectId,
      selected?.catalog_code,
      selected?.catalog_version,
    ],
    queryFn: () =>
      archiveCatalogApi.coverage(
        projectId,
        selected!.catalog_code,
        selected!.catalog_version,
      ),
    enabled: Boolean(projectId && selected),
  });

  const coverage = coverageQuery.data;
  const coverageItems = useMemo(() => {
    const rows = coverage?.items ?? [];
    return missingOnly ? rows.filter((row) => !row.volume_id) : rows;
  }, [coverage, missingOnly]);

  const coveragePercent = coverage && coverage.total > 0
    ? Math.round((coverage.covered / coverage.total) * 100)
    : 0;

  const archiveLinkFor = (row: CatalogCoverageItem) => {
    const params = new URLSearchParams({
      catalog_item_id: row.catalog_item_id,
      catalog_code: coverage?.catalog_code ?? '',
      catalog_version: coverage?.catalog_version ?? '',
      label: `${row.item_no} · ${row.name}`,
    });
    return `/projects/${projectId}/archive?${params.toString()}`;
  };

  const coverageColumns: ColumnsType<CatalogCoverageItem> = [
    { title: '序号', dataIndex: 'item_no', width: 70, align: 'right' },
    {
      title: '类别',
      dataIndex: 'category_code',
      width: 110,
      render: (code: string) => code || '—',
    },
    { title: '工程资料名称', dataIndex: 'name' },
    {
      title: '状态',
      dataIndex: 'volume_id',
      width: 110,
      render: (volumeId: string | null) =>
        volumeId ? <Tag color="green">已归档</Tag> : <Tag color="red">缺项</Tag>,
    },
    {
      title: '档号',
      dataIndex: 'archive_code',
      width: 130,
      render: (code: string | null) => code || <Text type="secondary">—</Text>,
    },
    {
      title: '操作',
      key: 'action',
      width: 110,
      render: (_, row) =>
        row.volume_id ? (
          <Link to={`/projects/${projectId}/archive?volume_id=${row.volume_id}`}>查看案卷</Link>
        ) : (
          <Link to={archiveLinkFor(row)}>去组卷</Link>
        ),
    },
  ];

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
        description="● 归档保存、○ 过程保存为原表标注；原扫描件中不可辨认的符号标为「待确认」，不臆测。"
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
        title="项目缺项对照"
        extra={
          <Checkbox
            checked={missingOnly}
            onChange={(e) => setMissingOnly(e.target.checked)}
            disabled={!coverage}
          >
            只看缺项
          </Checkbox>
        }
      >
        <Space wrap size="large" align="end" style={{ marginBottom: 16 }}>
          <div>
            <Text type="secondary" style={{ display: 'block', marginBottom: 4 }}>
              选择项目
            </Text>
            <Select
              showSearch
              filterOption={false}
              style={{ minWidth: 320 }}
              value={projectId || undefined}
              placeholder={projectsQuery.isLoading ? '加载中…' : '选择要对照的项目'}
              notFoundContent={projectsQuery.isLoading ? '搜索中…' : '没有匹配的项目'}
              onSearch={setProjectSearch}
              onOpenChange={(open) => {
                if (!open) setProjectSearch('');
              }}
              onChange={(value) => {
                setProjectId(value);
                const hit = projects.find((p) => p.id === value);
                setProjectLabel(hit ? `${hit.name}（${hit.code}）` : '');
              }}
              options={projectOptions}
            />
          </div>
          <Button
            icon={<ReloadOutlined />}
            disabled={!projectId}
            onClick={() => coverageQuery.refetch()}
          >
            刷新对照
          </Button>
          {coverage ? (
            <>
              <Statistic title="应归档" value={coverage.total} />
              <Statistic
                title="已归档"
                value={coverage.covered}
                valueStyle={{ color: '#389e0d' }}
              />
              <Statistic
                title="缺项"
                value={coverage.missing}
                valueStyle={{ color: coverage.missing ? '#cf1322' : undefined }}
              />
              <div style={{ width: 180 }}>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  归档完成度
                </Text>
                <Progress percent={coveragePercent} size="small" />
              </div>
            </>
          ) : null}
        </Space>

        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message="只统计目录中标记为「归档保存（●）」的条目"
          description="标为「过程保存（○）」的条目是否归档由项目自行确定，不计入缺项。同一目录条目进入多个案卷只算覆盖一次。"
        />

        {coverageQuery.isError ? (
          <Alert type="error" showIcon message={getErrorMessage(coverageQuery.error)} />
        ) : null}

        <Table<CatalogCoverageItem>
          rowKey="catalog_item_id"
          size="small"
          loading={coverageQuery.isLoading}
          columns={coverageColumns}
          dataSource={coverageItems}
          pagination={{ pageSize: 20, showSizeChanger: false, hideOnSinglePage: true }}
          scroll={{ x: 760 }}
          onRow={(row) =>
            row.volume_id ? {} : { style: { background: '#fff1f0' } }
          }
          locale={{
            emptyText: (
              <Empty
                description={
                  !projectId
                    ? '先选择项目'
                    : coverage && coverage.total === 0
                      ? '当前目录没有标记为「归档保存」的条目'
                      : missingOnly
                        ? '没有缺项，目录已全部归档'
                        : '暂无数据'
                }
              />
            ),
          }}
        />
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
