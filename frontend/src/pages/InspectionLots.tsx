import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Input, Progress, Select, Space, Statistic, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ReloadOutlined } from '@ant-design/icons';
import {
  inspectionLotsApi,
  type InspectionCategory,
  type InspectionLotItem,
} from '../api/inspectionLots';
import { projectsApi } from '../api/projects';
import { qualityRecordsApi, type InspectionLotCoverageItem } from '../api/qualityRecords';
import { PageHeader, SectionCard } from '../components';

const { Text } = Typography;
const PAGE_SIZE = 50;

const CATEGORY_META: Record<InspectionCategory, { color: string }> = {
  主控项目: { color: 'red' },
  一般项目: { color: 'blue' },
  未分类: { color: 'default' },
};

export function InspectionLotsPage() {
  const [standardKey, setStandardKey] = useState('');
  const [lotName, setLotName] = useState('');
  const [category, setCategory] = useState('');
  const [keyword, setKeyword] = useState('');
  const [page, setPage] = useState(0);
  const [projectId, setProjectId] = useState('');

  const standardsQuery = useQuery({
    queryKey: ['inspection-lots', 'standards'],
    queryFn: () => inspectionLotsApi.listStandards(),
  });
  const standards = useMemo(() => standardsQuery.data ?? [], [standardsQuery.data]);

  useEffect(() => {
    if (!standardKey && standards.length > 0) {
      setStandardKey(`${standards[0].standard_code}@@${standards[0].standard_version}`);
    }
  }, [standards, standardKey]);

  const selected = useMemo(
    () => standards.find((s) => `${s.standard_code}@@${s.standard_version}` === standardKey),
    [standards, standardKey],
  );

  const lotsQuery = useQuery({
    queryKey: ['inspection-lots', 'lots', selected?.standard_code, selected?.standard_version],
    queryFn: () =>
      inspectionLotsApi.listLots(selected!.standard_code, selected!.standard_version),
    enabled: Boolean(selected),
  });
  const lots = useMemo(() => lotsQuery.data ?? [], [lotsQuery.data]);

  const projectsQuery = useQuery({
    queryKey: ['inspection-lots', 'projects'],
    queryFn: () => projectsApi.list({ page_size: 100 }),
  });

  const coverageQuery = useQuery({
    queryKey: [
      'inspection-lots', 'coverage', projectId,
      selected?.standard_code, selected?.standard_version,
    ],
    queryFn: () => qualityRecordsApi.batches.coverage(
      projectId, selected!.standard_code, selected!.standard_version,
    ),
    enabled: Boolean(projectId && selected),
  });

  const itemsQuery = useQuery({
    queryKey: [
      'inspection-lots',
      'items',
      selected?.standard_code,
      selected?.standard_version,
      lotName,
      category,
      keyword,
      page,
    ],
    queryFn: () =>
      inspectionLotsApi.listItems({
        standard_code: selected!.standard_code,
        standard_version: selected!.standard_version,
        lot_name: lotName || undefined,
        category: category || undefined,
        q: keyword || undefined,
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
      }),
    enabled: Boolean(selected),
  });

  const rows = itemsQuery.data?.items ?? [];
  const total = itemsQuery.data?.total ?? 0;
  const totalLots = standards.reduce((sum, row) => sum + row.lots, 0);
  const totalRows = standards.reduce((sum, row) => sum + row.total, 0);

  const resetPage = () => setPage(0);

  const coverageColumns: ColumnsType<InspectionLotCoverageItem> = [
    { title: '检验批', dataIndex: 'lot_name', width: 180 },
    { title: '分项工程', dataIndex: 'item_work', width: 160 },
    {
      title: '检查项目数', dataIndex: 'total', width: 110,
      render: (value: number) => `${value} 条`,
    },
    {
      title: '状态', width: 120,
      render: (_: unknown, row) => (row.batch_id
        ? <Tag color="green">已建检验批</Tag>
        : <Tag color="red">缺检验批</Tag>),
    },
    { title: '批次号', dataIndex: 'batch_no', width: 120, render: (v: string | null) => v || '—' },
  ];

  const columns: ColumnsType<InspectionLotItem> = [
    {
      title: '类别',
      dataIndex: 'category',
      width: 96,
      render: (value: InspectionCategory) => (
        <Tag color={CATEGORY_META[value]?.color ?? 'default'}>{value}</Tag>
      ),
    },
    { title: '条款', dataIndex: 'clause_no', width: 90 },
    {
      title: '检查项目',
      dataIndex: 'item_name',
      width: 220,
      render: (value: string, row) => (
        <Space direction="vertical" size={0}>
          <Text strong>{value}</Text>
          {row.sub_item && <Text type="secondary">{row.sub_item}</Text>}
        </Space>
      ),
    },
    {
      title: '质量验收规定',
      dataIndex: 'quality_standard',
      render: (value: string) =>
        value ? <Text style={{ whiteSpace: 'pre-wrap' }}>{value}</Text> : <Text type="secondary">—</Text>,
    },
    {
      title: '允许偏差',
      dataIndex: 'allowed_deviation',
      width: 110,
      render: (value: string) => value || <Text type="secondary">—</Text>,
    },
    {
      title: '检查数量',
      dataIndex: 'inspection_quantity',
      width: 220,
      render: (value: string) => (value ? <Text>{value}</Text> : <Text type="secondary">—</Text>),
    },
    {
      title: '检验方法',
      dataIndex: 'inspection_method',
      width: 200,
      render: (value: string) => (value ? <Text>{value}</Text> : <Text type="secondary">—</Text>),
    },
    { title: '页码', dataIndex: 'source_page', width: 100 },
  ];

  return (
    <div>
      <PageHeader
        title="检验批库"
        subtitle="标准正文的检查项目、检查数量与检验方法；只读参考，不代替现场验收记录"
        extra={
          <Button
            icon={<ReloadOutlined />}
            onClick={() => {
              standardsQuery.refetch();
              lotsQuery.refetch();
              itemsQuery.refetch();
            }}
          >
            刷新
          </Button>
        }
      />

      <SectionCard title="库概况">
        <Space size={48} wrap>
          <Statistic title="已入库标准" value={standards.length} />
          <Statistic title="检验批" value={totalLots} />
          <Statistic title="检查项目" value={totalRows} />
        </Space>
      </SectionCard>

      <SectionCard title="筛选">
        <Space wrap>
          <Select
            style={{ width: 260 }}
            placeholder="选择标准"
            value={standardKey}
            onChange={(value) => {
              setStandardKey(value);
              setLotName('');
              resetPage();
            }}
            options={standards.map((s) => ({
              value: `${s.standard_code}@@${s.standard_version}`,
              label: `${s.standard_code}（${s.standard_version}）`,
            }))}
          />
          <Select
            style={{ width: 220 }}
            allowClear
            placeholder="全部检验批"
            value={lotName || undefined}
            onChange={(value) => {
              setLotName(value ?? '');
              resetPage();
            }}
            options={lots.map((lot) => ({
              value: lot.lot_name,
              label: `${lot.lot_name}（${lot.total}）`,
            }))}
          />
          <Select
            style={{ width: 140 }}
            allowClear
            placeholder="全部类别"
            value={category || undefined}
            onChange={(value) => {
              setCategory(value ?? '');
              resetPage();
            }}
            options={[
              { value: '主控项目', label: '主控项目' },
              { value: '一般项目', label: '一般项目' },
              { value: '未分类', label: '未分类' },
            ]}
          />
          <Input.Search
            style={{ width: 280 }}
            allowClear
            placeholder="搜检查项目 / 条文 / 允许偏差"
            onSearch={(value) => {
              setKeyword(value.trim());
              resetPage();
            }}
          />
        </Space>
      </SectionCard>

      <SectionCard title={selected ? `${selected.standard_code} 检查项目` : '检查项目'}>
        <Table<InspectionLotItem>
          rowKey="id"
          size="small"
          loading={itemsQuery.isLoading}
          columns={columns}
          dataSource={rows}
          scroll={{ x: 1200 }}
          pagination={{
            current: page + 1,
            pageSize: PAGE_SIZE,
            total,
            showSizeChanger: false,
            showTotal: (count) => `共 ${count} 条`,
            onChange: (next) => setPage(next - 1),
          }}
        />
      </SectionCard>

      <SectionCard title="项目检验批对照">
        <Space wrap style={{ marginBottom: 16 }}>
          <Select
            style={{ width: 280 }}
            showSearch
            allowClear
            optionFilterProp="label"
            placeholder="选择要对照的项目"
            value={projectId || undefined}
            onChange={(value) => setProjectId(value || '')}
            options={(projectsQuery.data?.items || []).map((p) => ({
              value: p.id, label: `${p.name}（${p.code}）`,
            }))}
          />
        </Space>
        {projectId && coverageQuery.data ? (
          <>
            <Alert
              type="info"
              showIcon
              style={{ marginBottom: 16 }}
              message="覆盖率按检验批目录统计；同一检验批建多批只算覆盖一次，不按检查项目行数计算。"
            />
            <Space size={48} wrap style={{ marginBottom: 16 }}>
              <Statistic title="应建检验批" value={coverageQuery.data.total} />
              <Statistic title="已建" value={coverageQuery.data.covered} />
              <Statistic title="缺项" value={coverageQuery.data.missing} valueStyle={{ color: '#cf1322' }} />
            </Space>
            <Progress
              percent={coverageQuery.data.total > 0
                ? Math.round(coverageQuery.data.covered / coverageQuery.data.total * 100)
                : 0}
              style={{ maxWidth: 420, marginBottom: 16 }}
            />
            <Table<InspectionLotCoverageItem>
              rowKey="lot_id"
              size="small"
              columns={coverageColumns}
              dataSource={coverageQuery.data.items}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              scroll={{ x: 700 }}
            />
          </>
        ) : (
          <Text type="secondary">选择项目后显示该标准的检验批覆盖情况。</Text>
        )}
      </SectionCard>
    </div>
  );
}
