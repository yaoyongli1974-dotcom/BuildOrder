import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Button, Card, Col, DatePicker, Form, Input, InputNumber, Modal, Popconfirm, Row, Select,
  Space, Statistic, Switch, Table, Tabs, Tag, Typography, message,
} from 'antd';
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { useParams } from 'react-router-dom';
import dayjs, { type Dayjs } from 'dayjs';
import {
  qualityRecordsApi,
  type AcceptanceConclusion,
  type AcceptanceRecord,
  type AcceptanceType,
  type InspectionBatch,
  type MaterialRecord,
  type RecheckResult,
  type TestRecord,
} from '../api/qualityRecords';
import { documentsApi, structuresApi } from '../api/documents';
import { inspectionLotsApi, type InspectionLotLot } from '../api/inspectionLots';
import { getErrorMessage } from '../api/client';
import { ErrorState, PageHeader, ProjectTabs } from '../components';
import { formatDate, flattenTree, structureOptions } from '../utils/format';

const { Text } = Typography;

const CONCLUSION_META: Record<string, { label: string; color: string }> = {
  pending: { label: '待下结论', color: 'default' },
  pass: { label: '合格', color: 'green' },
  fail: { label: '不合格', color: 'red' },
};

const RECHECK_META: Record<string, { label: string; color: string }> = {
  pending: { label: '待复检', color: 'default' },
  qualified: { label: '合格', color: 'green' },
  unqualified: { label: '不合格', color: 'red' },
};

const TEST_RESULT_META: Record<string, { label: string; color: string }> = {
  pending: { label: '待出结果', color: 'default' },
  qualified: { label: '合格', color: 'green' },
  unqualified: { label: '不合格', color: 'red' },
};

const ACCEPTANCE_TYPE_LABEL: Record<string, string> = {
  self: '自检',
  supervisor: '监理验收',
  client: '建设验收',
  archive: '归档验收',
};

const ACCEPTANCE_CONCLUSION_META: Record<string, { label: string; color: string }> = {
  pass: { label: '合格', color: 'green' },
  fail: { label: '不合格', color: 'red' },
  conditional: { label: '有条件通过', color: 'orange' },
};

const dateValue = (value?: Dayjs | null) => (value ? value.format('YYYY-MM-DD') : null);
const toDayjs = (value?: string | null) => (value ? dayjs(value) : null);

interface TabProps {
  projectId: string;
  nodeOptions: Array<{ value: string; label: string }>;
  nodeName: Record<string, string>;
  documentOptions: Array<{ value: string; label: string }>;
  onChanged: () => void;
}

interface BatchFormValues {
  structure_node_id: string;
  batch_no?: string;
  subitem_code?: string;
  quantity?: number | null;
  unit?: string;
  inspection_date?: Dayjs | null;
  remark?: string;
  source_document_id?: string | null;
  inspection_lot_item_id?: string | null;
}

function InspectionBatchTab({ projectId, nodeOptions, nodeName, documentOptions, onChanged }: TabProps) {
  const [keyword, setKeyword] = useState('');
  const [conclusion, setConclusion] = useState<string | undefined>();
  const [editing, setEditing] = useState<InspectionBatch | 'new' | null>(null);
  const [concluding, setConcluding] = useState<InspectionBatch | null>(null);
  const [lotStandard, setLotStandard] = useState('');
  const [form] = Form.useForm<BatchFormValues>();
  const [concludeForm] = Form.useForm<{ conclusion: 'pass' | 'fail'; remark?: string }>();

  const batches = useQuery({
    queryKey: ['quality-batches', projectId, keyword, conclusion],
    queryFn: () => qualityRecordsApi.batches.list(projectId, {
      keyword: keyword || undefined,
      conclusion: conclusion || undefined,
    }),
    enabled: !!projectId,
  });

  const lotStandards = useQuery({
    queryKey: ['inspection-lot-standards'],
    queryFn: () => inspectionLotsApi.listStandards(),
  });
  const standardKey = (s: { standard_code: string; standard_version: string }) =>
    `${s.standard_code}@@${s.standard_version}`;
  const selectedLotStandard = useMemo(
    () => (lotStandards.data || []).find((s) => standardKey(s) === lotStandard),
    [lotStandards.data, lotStandard],
  );
  const lotOptions = useQuery({
    queryKey: ['inspection-lot-lots', lotStandard],
    queryFn: () => inspectionLotsApi.listLots(
      selectedLotStandard?.standard_code || '',
      selectedLotStandard?.standard_version || '',
    ),
    enabled: Boolean(selectedLotStandard),
  });
  const lotLabel = (lot: InspectionLotLot) =>
    `${lot.lot_name} · ${lot.division}/${lot.subdivision}/${lot.item_work}`;

  const save = useMutation({
    mutationFn: (values: BatchFormValues) => {
      const payload = {
        structure_node_id: values.structure_node_id,
        batch_no: values.batch_no ?? '',
        subitem_code: values.subitem_code ?? '',
        quantity: values.quantity ?? null,
        unit: values.unit ?? '',
        inspection_date: dateValue(values.inspection_date),
        remark: values.remark ?? '',
        source_document_id: values.source_document_id || null,
        inspection_lot_item_id: values.inspection_lot_item_id || null,
      };
      return editing && editing !== 'new'
        ? qualityRecordsApi.batches.update(projectId, editing.id, payload)
        : qualityRecordsApi.batches.create(projectId, payload);
    },
    onSuccess: () => {
      message.success('检验批已保存');
      setEditing(null);
      form.resetFields();
      onChanged();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const remove = useMutation({
    mutationFn: (batchId: string) => qualityRecordsApi.batches.remove(projectId, batchId),
    onSuccess: () => { message.success('检验批已删除'); onChanged(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const conclude = useMutation({
    mutationFn: (values: { conclusion: 'pass' | 'fail'; remark?: string }) =>
      qualityRecordsApi.batches.conclude(projectId, concluding!.id, values),
    onSuccess: () => {
      message.success('检验批结论已录入');
      setConcluding(null);
      concludeForm.resetFields();
      onChanged();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const openCreate = () => {
    setEditing('new');
    form.setFieldsValue({ unit: '批' });
  };

  const openEdit = (record: InspectionBatch) => {
    setEditing(record);
    form.setFieldsValue({
      structure_node_id: record.structure_node_id,
      batch_no: record.batch_no,
      subitem_code: record.subitem_code,
      quantity: record.quantity,
      unit: record.unit,
      inspection_date: toDayjs(record.inspection_date),
      remark: record.remark,
      source_document_id: record.source_document_id,
      inspection_lot_item_id: record.inspection_lot_item_id,
    });
  };

  const rows = batches.data || [];

  return (
    <>
      <Space style={{ marginBottom: 12 }} wrap>
        <Input.Search
          allowClear
          placeholder="搜索批次号"
          style={{ width: 220 }}
          onSearch={(value) => setKeyword(value.trim())}
        />
        <Select
          allowClear
          placeholder="结论"
          style={{ width: 140 }}
          value={conclusion}
          onChange={setConclusion}
          options={Object.entries(CONCLUSION_META).map(([value, meta]) => ({ value, label: meta.label }))}
        />
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>新建检验批</Button>
        <Text type="secondary">检验批是质量验收台账的最小单元，可关联来源资料。</Text>
      </Space>
      <Table<InspectionBatch>
        rowKey="id"
        size="small"
        loading={batches.isLoading}
        dataSource={rows}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        columns={[
          { title: '批次号', dataIndex: 'batch_no', width: 120 },
          { title: '子项编码', dataIndex: 'subitem_code', width: 140, render: (v: string) => v || '—' },
          {
            title: '检验批库', dataIndex: 'inspection_lot_item_id', width: 110,
            render: (v: string | null) => (v ? <Tag color="blue">已挂接</Tag> : '—'),
          },
          { title: '施工部位', dataIndex: 'structure_node_id', width: 140, render: (v: string) => nodeName[v] || v || '—' },
          {
            title: '数量', dataIndex: 'quantity', width: 100,
            render: (v: number | null, record) => (v === null || v === undefined ? '—' : `${v}${record.unit ? ` ${record.unit}` : ''}`),
          },
          { title: '检验日期', dataIndex: 'inspection_date', width: 110, render: (v: string | null) => formatDate(v) },
          {
            title: '结论', dataIndex: 'conclusion', width: 100,
            render: (v: string) => (
              <Tag color={CONCLUSION_META[v]?.color}>{CONCLUSION_META[v]?.label || v}</Tag>
            ),
          },
          {
            title: '操作', width: 190,
            render: (_, record) => (
              <Space size={4}>
                <Button size="small" type="link" onClick={() => {
                  setConcluding(record);
                  concludeForm.setFieldsValue({
                    conclusion: record.conclusion === 'fail' ? 'fail' : 'pass',
                    remark: record.remark,
                  });
                }}>下结论</Button>
                <Button size="small" type="link" onClick={() => openEdit(record)}>编辑</Button>
                <Popconfirm title="删除该检验批？" onConfirm={() => remove.mutate(record.id)}>
                  <Button size="small" type="link" danger>删除</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      <Modal
        title={editing && editing !== 'new' ? `编辑检验批 ${editing.batch_no}` : '新建检验批'}
        open={!!editing}
        onCancel={() => { setEditing(null); form.resetFields(); }}
        onOk={() => form.submit()}
        confirmLoading={save.isPending}
        forceRender
      >
        <Form form={form} layout="vertical" onFinish={(values) => save.mutate(values)}>
          <Form.Item name="structure_node_id" label="施工部位" rules={[{ required: true, message: '请选择施工部位' }]}>
            <Select showSearch optionFilterProp="label" options={nodeOptions} placeholder="选择结构节点" />
          </Form.Item>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="batch_no" label="批次号（留空自动生成）" style={{ flex: 1 }}>
              <Input placeholder="例如 IB-001" />
            </Form.Item>
            <Form.Item name="subitem_code" label="子项编码" style={{ flex: 1 }}>
              <Input placeholder="例如 01-02" />
            </Form.Item>
          </Space>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="quantity" label="数量" style={{ flex: 1 }}>
              <InputNumber min={0} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="unit" label="单位" style={{ flex: 1 }}>
              <Input placeholder="例如 m³、批" />
            </Form.Item>
            <Form.Item name="inspection_date" label="检验日期" style={{ flex: 1 }}>
              <DatePicker style={{ width: '100%' }} />
            </Form.Item>
          </Space>
          <Form.Item name="source_document_id" label="来源资料（可选）">
            <Select allowClear showSearch optionFilterProp="label" options={documentOptions} placeholder="关联本项目资料" />
          </Form.Item>
          <Form.Item label="检验批库条目（可选）">
            <Select
              allowClear showSearch optionFilterProp="label"
              value={lotStandard || undefined}
              onChange={(value) => setLotStandard(value || '')}
              options={(lotStandards.data || []).map((item) => ({
                value: standardKey(item),
                label: `${item.standard_code} ${item.standard_version} · ${item.lots} 个检验批`,
              }))}
              placeholder="先选标准"
              style={{ marginBottom: 8 }}
            />
            <Form.Item name="inspection_lot_item_id" noStyle>
              <Select
                allowClear showSearch optionFilterProp="label"
                options={(lotOptions.data || []).map((lot) => ({
                  value: lot.lot_id, label: lotLabel(lot),
                }))}
                placeholder="选择检验批库中的检验批"
                disabled={!selectedLotStandard}
              />
            </Form.Item>
          </Form.Item>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={2} maxLength={1000} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="检验批结论"
        open={!!concluding}
        onCancel={() => { setConcluding(null); concludeForm.resetFields(); }}
        onOk={() => concludeForm.submit()}
        confirmLoading={conclude.isPending}
        forceRender
      >
        <Text type="secondary">
          {concluding?.batch_no}
          {concluding?.subitem_code ? ` · ${concluding.subitem_code}` : ''}
        </Text>
        <Form form={concludeForm} layout="vertical" style={{ marginTop: 12 }} onFinish={(values) => conclude.mutate(values)}>
          <Form.Item name="conclusion" label="结论" rules={[{ required: true, message: '请选择结论' }]}>
            <Select options={[
              { value: 'pass', label: '合格' },
              { value: 'fail', label: '不合格' },
            ]} />
          </Form.Item>
          <Form.Item name="remark" label="结论说明">
            <Input.TextArea rows={2} maxLength={1000} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

interface MaterialFormValues {
  material_name: string;
  material_code?: string;
  batch_no?: string;
  supplier?: string;
  certificate_no?: string;
  arrival_date?: Dayjs | null;
  recheck_required?: boolean;
  recheck_result?: RecheckResult;
  structure_node_id?: string | null;
  source_document_id?: string | null;
  remark?: string;
}

function MaterialTab({ projectId, nodeOptions, nodeName, documentOptions, onChanged }: TabProps) {
  const [keyword, setKeyword] = useState('');
  const [recheck, setRecheck] = useState<string | undefined>();
  const [editing, setEditing] = useState<MaterialRecord | 'new' | null>(null);
  const [form] = Form.useForm<MaterialFormValues>();

  const materials = useQuery({
    queryKey: ['quality-materials', projectId, keyword, recheck],
    queryFn: () => qualityRecordsApi.materials.list(projectId, {
      keyword: keyword || undefined,
      recheck: recheck === undefined ? undefined : recheck === 'true',
    }),
    enabled: !!projectId,
  });

  const save = useMutation({
    mutationFn: (values: MaterialFormValues) => {
      const payload = {
        material_name: values.material_name,
        material_code: values.material_code ?? '',
        batch_no: values.batch_no ?? '',
        supplier: values.supplier ?? '',
        certificate_no: values.certificate_no ?? '',
        arrival_date: dateValue(values.arrival_date),
        recheck_required: Boolean(values.recheck_required),
        recheck_result: values.recheck_result ?? 'pending',
        structure_node_id: values.structure_node_id || null,
        source_document_id: values.source_document_id || null,
        remark: values.remark ?? '',
      };
      return editing && editing !== 'new'
        ? qualityRecordsApi.materials.update(projectId, editing.id, payload)
        : qualityRecordsApi.materials.create(projectId, payload);
    },
    onSuccess: () => {
      message.success('材料记录已保存');
      setEditing(null);
      form.resetFields();
      onChanged();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const remove = useMutation({
    mutationFn: (materialId: string) => qualityRecordsApi.materials.remove(projectId, materialId),
    onSuccess: () => { message.success('材料记录已删除'); onChanged(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const openEdit = (record: MaterialRecord) => {
    setEditing(record);
    form.setFieldsValue({
      material_name: record.material_name,
      material_code: record.material_code,
      batch_no: record.batch_no,
      supplier: record.supplier,
      certificate_no: record.certificate_no,
      arrival_date: toDayjs(record.arrival_date),
      recheck_required: record.recheck_required,
      recheck_result: record.recheck_result as RecheckResult,
      structure_node_id: record.structure_node_id,
      source_document_id: record.source_document_id,
      remark: record.remark,
    });
  };

  return (
    <>
      <Space style={{ marginBottom: 12 }} wrap>
        <Input.Search
          allowClear
          placeholder="搜索材料名称/编码/供应商"
          style={{ width: 260 }}
          onSearch={(value) => setKeyword(value.trim())}
        />
        <Select
          allowClear
          placeholder="是否需复检"
          style={{ width: 150 }}
          value={recheck}
          onChange={setRecheck}
          options={[
            { value: 'true', label: '需复检' },
            { value: 'false', label: '不需复检' },
          ]}
        />
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing('new')}>新建材料记录</Button>
      </Space>
      <Table<MaterialRecord>
        rowKey="id"
        size="small"
        loading={materials.isLoading}
        dataSource={materials.data || []}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        columns={[
          { title: '材料名称', dataIndex: 'material_name' },
          { title: '材料编码', dataIndex: 'material_code', width: 130, render: (v: string) => v || '—' },
          { title: '批次号', dataIndex: 'batch_no', width: 120, render: (v: string) => v || '—' },
          { title: '供应商', dataIndex: 'supplier', width: 150, render: (v: string) => v || '—' },
          { title: '合格证编号', dataIndex: 'certificate_no', width: 140, render: (v: string) => v || '—' },
          { title: '进场日期', dataIndex: 'arrival_date', width: 110, render: (v: string | null) => formatDate(v) },
          { title: '施工部位', dataIndex: 'structure_node_id', width: 130, render: (v: string | null) => (v ? nodeName[v] || v : '—') },
          {
            title: '需复检', dataIndex: 'recheck_required', width: 90,
            render: (v: boolean) => (v ? <Tag color="gold">是</Tag> : <Tag>否</Tag>),
          },
          {
            title: '复检结果', dataIndex: 'recheck_result', width: 100,
            render: (v: string) => <Tag color={RECHECK_META[v]?.color}>{RECHECK_META[v]?.label || v}</Tag>,
          },
          {
            title: '操作', width: 130,
            render: (_, record) => (
              <Space size={4}>
                <Button size="small" type="link" onClick={() => openEdit(record)}>编辑</Button>
                <Popconfirm title="删除该材料记录？" onConfirm={() => remove.mutate(record.id)}>
                  <Button size="small" type="link" danger>删除</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      <Modal
        title={editing && editing !== 'new' ? `编辑材料 ${editing.material_name}` : '新建材料记录'}
        open={!!editing}
        onCancel={() => { setEditing(null); form.resetFields(); }}
        onOk={() => form.submit()}
        confirmLoading={save.isPending}
        forceRender
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{ recheck_required: false, recheck_result: 'pending' }}
          onFinish={(values) => save.mutate(values)}
        >
          <Form.Item name="material_name" label="材料名称" rules={[{ required: true, message: '请输入材料名称' }]}>
            <Input placeholder="例如：HRB400E 钢筋" />
          </Form.Item>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="material_code" label="材料编码" style={{ flex: 1 }}>
              <Input />
            </Form.Item>
            <Form.Item name="batch_no" label="批次号" style={{ flex: 1 }}>
              <Input />
            </Form.Item>
          </Space>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="supplier" label="供应商" style={{ flex: 1 }}>
              <Input />
            </Form.Item>
            <Form.Item name="certificate_no" label="合格证编号" style={{ flex: 1 }}>
              <Input />
            </Form.Item>
          </Space>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="arrival_date" label="进场日期" style={{ flex: 1 }}>
              <DatePicker style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="structure_node_id" label="施工部位" style={{ flex: 1 }}>
              <Select allowClear showSearch optionFilterProp="label" options={nodeOptions} />
            </Form.Item>
          </Space>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="recheck_required" label="需复检" valuePropName="checked" style={{ flex: 1 }}>
              <Switch />
            </Form.Item>
            <Form.Item name="recheck_result" label="复检结果" style={{ flex: 1 }}>
              <Select options={Object.entries(RECHECK_META).map(([value, meta]) => ({ value, label: meta.label }))} />
            </Form.Item>
          </Space>
          <Form.Item name="source_document_id" label="来源资料（可选）">
            <Select allowClear showSearch optionFilterProp="label" options={documentOptions} />
          </Form.Item>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={2} maxLength={1000} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

interface TestFormValues {
  test_type: string;
  specimen_no?: string;
  commissioned_at?: Dayjs | null;
  reported_at?: Dayjs | null;
  result?: RecheckResult;
  lab_name?: string;
  structure_node_id?: string | null;
  material_record_id?: string | null;
  source_document_id?: string | null;
  remark?: string;
}

function TestTab({ projectId, nodeOptions, nodeName, documentOptions, onChanged }: TabProps) {
  const [testType, setTestType] = useState('');
  const [result, setResult] = useState<string | undefined>();
  const [editing, setEditing] = useState<TestRecord | 'new' | null>(null);
  const [form] = Form.useForm<TestFormValues>();

  const tests = useQuery({
    queryKey: ['quality-tests', projectId, testType, result],
    queryFn: () => qualityRecordsApi.tests.list(projectId, {
      test_type: testType || undefined,
      result: result || undefined,
    }),
    enabled: !!projectId,
  });
  const materials = useQuery({
    queryKey: ['quality-materials', projectId],
    queryFn: () => qualityRecordsApi.materials.list(projectId),
    enabled: !!projectId,
  });

  const materialOptions = useMemo(
    () => (materials.data || []).map((m) => ({
      value: m.id,
      label: `${m.material_name}${m.batch_no ? ` · ${m.batch_no}` : ''}`,
    })),
    [materials.data],
  );

  const save = useMutation({
    mutationFn: (values: TestFormValues) => {
      const payload = {
        test_type: values.test_type,
        specimen_no: values.specimen_no ?? '',
        commissioned_at: dateValue(values.commissioned_at),
        reported_at: dateValue(values.reported_at),
        result: values.result ?? 'pending',
        lab_name: values.lab_name ?? '',
        structure_node_id: values.structure_node_id || null,
        material_record_id: values.material_record_id || null,
        source_document_id: values.source_document_id || null,
        remark: values.remark ?? '',
      };
      return editing && editing !== 'new'
        ? qualityRecordsApi.tests.update(projectId, editing.id, payload)
        : qualityRecordsApi.tests.create(projectId, payload);
    },
    onSuccess: () => {
      message.success('试验记录已保存');
      setEditing(null);
      form.resetFields();
      onChanged();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const remove = useMutation({
    mutationFn: (testId: string) => qualityRecordsApi.tests.remove(projectId, testId),
    onSuccess: () => { message.success('试验记录已删除'); onChanged(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const openEdit = (record: TestRecord) => {
    setEditing(record);
    form.setFieldsValue({
      test_type: record.test_type,
      specimen_no: record.specimen_no,
      commissioned_at: toDayjs(record.commissioned_at),
      reported_at: toDayjs(record.reported_at),
      result: record.result as RecheckResult,
      lab_name: record.lab_name,
      structure_node_id: record.structure_node_id,
      material_record_id: record.material_record_id,
      source_document_id: record.source_document_id,
      remark: record.remark,
    });
  };

  return (
    <>
      <Space style={{ marginBottom: 12 }} wrap>
        <Input.Search
          allowClear
          placeholder="按试验类型筛选"
          style={{ width: 220 }}
          onSearch={(value) => setTestType(value.trim())}
        />
        <Select
          allowClear
          placeholder="试验结果"
          style={{ width: 140 }}
          value={result}
          onChange={setResult}
          options={Object.entries(TEST_RESULT_META).map(([value, meta]) => ({ value, label: meta.label }))}
        />
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing('new')}>新建试验记录</Button>
      </Space>
      <Table<TestRecord>
        rowKey="id"
        size="small"
        loading={tests.isLoading}
        dataSource={tests.data || []}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        columns={[
          { title: '试验类型', dataIndex: 'test_type', width: 140 },
          { title: '试件编号', dataIndex: 'specimen_no', width: 130, render: (v: string) => v || '—' },
          { title: '委托日期', dataIndex: 'commissioned_at', width: 110, render: (v: string | null) => formatDate(v) },
          { title: '报告日期', dataIndex: 'reported_at', width: 110, render: (v: string | null) => formatDate(v) },
          {
            title: '结果', dataIndex: 'result', width: 100,
            render: (v: string) => <Tag color={TEST_RESULT_META[v]?.color}>{TEST_RESULT_META[v]?.label || v}</Tag>,
          },
          { title: '检测机构', dataIndex: 'lab_name', width: 160, render: (v: string) => v || '—' },
          { title: '施工部位', dataIndex: 'structure_node_id', width: 130, render: (v: string | null) => (v ? nodeName[v] || v : '—') },
          {
            title: '关联材料', dataIndex: 'material_record_id', width: 160,
            render: (v: string | null) => materialOptions.find((m) => m.value === v)?.label || (v ? '材料已删除' : '—'),
          },
          {
            title: '操作', width: 130,
            render: (_, record) => (
              <Space size={4}>
                <Button size="small" type="link" onClick={() => openEdit(record)}>编辑</Button>
                <Popconfirm title="删除该试验记录？" onConfirm={() => remove.mutate(record.id)}>
                  <Button size="small" type="link" danger>删除</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      <Modal
        title={editing && editing !== 'new' ? `编辑试验 ${editing.test_type}` : '新建试验记录'}
        open={!!editing}
        onCancel={() => { setEditing(null); form.resetFields(); }}
        onOk={() => form.submit()}
        confirmLoading={save.isPending}
        forceRender
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{ result: 'pending' }}
          onFinish={(values) => save.mutate(values)}
        >
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="test_type" label="试验类型" rules={[{ required: true, message: '请输入试验类型' }]} style={{ flex: 1 }}>
              <Input placeholder="例如：钢筋力学性能" />
            </Form.Item>
            <Form.Item name="specimen_no" label="试件编号" style={{ flex: 1 }}>
              <Input />
            </Form.Item>
          </Space>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="commissioned_at" label="委托日期" style={{ flex: 1 }}>
              <DatePicker style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="reported_at" label="报告日期" style={{ flex: 1 }}>
              <DatePicker style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="result" label="试验结果" style={{ flex: 1 }}>
              <Select options={Object.entries(TEST_RESULT_META).map(([value, meta]) => ({ value, label: meta.label }))} />
            </Form.Item>
          </Space>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="lab_name" label="检测机构" style={{ flex: 1 }}>
              <Input />
            </Form.Item>
            <Form.Item name="structure_node_id" label="施工部位" style={{ flex: 1 }}>
              <Select allowClear showSearch optionFilterProp="label" options={nodeOptions} />
            </Form.Item>
          </Space>
          <Form.Item name="material_record_id" label="关联材料记录（可选）">
            <Select allowClear showSearch optionFilterProp="label" options={materialOptions} />
          </Form.Item>
          <Form.Item name="source_document_id" label="来源资料（可选）">
            <Select allowClear showSearch optionFilterProp="label" options={documentOptions} />
          </Form.Item>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={2} maxLength={1000} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

interface AcceptanceFormValues {
  inspection_batch_id: string;
  acceptance_type: AcceptanceType;
  conclusion: AcceptanceConclusion;
  source_document_id?: string | null;
  remark?: string;
}

function AcceptanceTab({ projectId, documentOptions, onChanged }: { projectId: string; documentOptions: Array<{ value: string; label: string }>; onChanged: () => void }) {
  const [batchFilter, setBatchFilter] = useState<string | undefined>();
  const [creating, setCreating] = useState(false);
  const [form] = Form.useForm<AcceptanceFormValues>();

  const acceptances = useQuery({
    queryKey: ['quality-acceptances', projectId, batchFilter],
    queryFn: () => qualityRecordsApi.acceptances.list(projectId, {
      batch_id: batchFilter || undefined,
    }),
    enabled: !!projectId,
  });
  const batches = useQuery({
    queryKey: ['quality-batches', projectId],
    queryFn: () => qualityRecordsApi.batches.list(projectId),
    enabled: !!projectId,
  });

  const batchOptions = useMemo(
    () => (batches.data || []).map((b) => ({
      value: b.id,
      label: `${b.batch_no}${b.subitem_code ? ` · ${b.subitem_code}` : ''}`,
    })),
    [batches.data],
  );

  const save = useMutation({
    mutationFn: (values: AcceptanceFormValues) =>
      qualityRecordsApi.acceptances.create(projectId, {
        inspection_batch_id: values.inspection_batch_id,
        acceptance_type: values.acceptance_type,
        conclusion: values.conclusion,
        source_document_id: values.source_document_id || null,
        remark: values.remark ?? '',
      }),
    onSuccess: () => {
      message.success('验收记录已创建');
      setCreating(false);
      form.resetFields();
      onChanged();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const remove = useMutation({
    mutationFn: (acceptanceId: string) => qualityRecordsApi.acceptances.remove(projectId, acceptanceId),
    onSuccess: () => { message.success('验收记录已删除'); onChanged(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  return (
    <>
      <Space style={{ marginBottom: 12 }} wrap>
        <Select
          allowClear
          showSearch
          optionFilterProp="label"
          placeholder="按检验批筛选"
          style={{ width: 260 }}
          value={batchFilter}
          onChange={setBatchFilter}
          options={batchOptions}
        />
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)}>新建验收记录</Button>
        <Text type="secondary">验收记录需关联检验批；后端暂不支持修改，创建后如需调整请删除重建。</Text>
      </Space>
      <Table<AcceptanceRecord>
        rowKey="id"
        size="small"
        loading={acceptances.isLoading}
        dataSource={acceptances.data || []}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        columns={[
          {
            title: '检验批', dataIndex: 'inspection_batch_id', width: 220,
            render: (v: string) => batchOptions.find((b) => b.value === v)?.label || '检验批已删除',
          },
          {
            title: '验收类型', dataIndex: 'acceptance_type', width: 120,
            render: (v: string) => <Tag>{ACCEPTANCE_TYPE_LABEL[v] || v}</Tag>,
          },
          {
            title: '验收结论', dataIndex: 'conclusion', width: 120,
            render: (v: string) => (
              <Tag color={ACCEPTANCE_CONCLUSION_META[v]?.color}>{ACCEPTANCE_CONCLUSION_META[v]?.label || v}</Tag>
            ),
          },
          { title: '验收时间', dataIndex: 'accepted_at', width: 160, render: (v: string | null) => formatDate(v, true) },
          { title: '备注', dataIndex: 'remark', render: (v: string) => v || '—' },
          {
            title: '操作', width: 90,
            render: (_, record) => (
              <Popconfirm title="删除该验收记录？" onConfirm={() => remove.mutate(record.id)}>
                <Button size="small" type="link" danger>删除</Button>
              </Popconfirm>
            ),
          },
        ]}
      />

      <Modal
        title="新建验收记录"
        open={creating}
        onCancel={() => { setCreating(false); form.resetFields(); }}
        onOk={() => form.submit()}
        confirmLoading={save.isPending}
        forceRender
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{ acceptance_type: 'self', conclusion: 'pass' }}
          onFinish={(values) => save.mutate(values)}
        >
          <Form.Item name="inspection_batch_id" label="检验批" rules={[{ required: true, message: '请选择检验批' }]}>
            <Select showSearch optionFilterProp="label" options={batchOptions} placeholder="选择检验批" />
          </Form.Item>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="acceptance_type" label="验收类型" rules={[{ required: true }]} style={{ flex: 1 }}>
              <Select options={Object.entries(ACCEPTANCE_TYPE_LABEL).map(([value, label]) => ({ value, label }))} />
            </Form.Item>
            <Form.Item name="conclusion" label="验收结论" rules={[{ required: true }]} style={{ flex: 1 }}>
              <Select options={Object.entries(ACCEPTANCE_CONCLUSION_META).map(([value, meta]) => ({ value, label: meta.label }))} />
            </Form.Item>
          </Space>
          <Form.Item name="source_document_id" label="来源资料（可选）">
            <Select allowClear showSearch optionFilterProp="label" options={documentOptions} />
          </Form.Item>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={2} maxLength={1000} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

export default function QualityRecordsPage() {
  const { id: projectId = '' } = useParams();
  const qc = useQueryClient();

  const structures = useQuery({
    queryKey: ['structure', projectId],
    queryFn: () => structuresApi.list(projectId),
    enabled: !!projectId,
  });
  const documents = useQuery({
    queryKey: ['documents-for-quality', projectId],
    queryFn: () => documentsApi.list(projectId, { page_size: 200 }),
    enabled: !!projectId,
  });
  const summary = useQuery({
    queryKey: ['quality-summary', projectId],
    queryFn: () => qualityRecordsApi.summary(projectId),
    enabled: !!projectId,
  });

  const nodeOptions = useMemo(() => structureOptions(structures.data || []), [structures.data]);
  const nodeName = useMemo(() => {
    const map: Record<string, string> = {};
    flattenTree(structures.data || []).forEach((node) => { map[node.id] = node.name; });
    return map;
  }, [structures.data]);
  const documentOptions = useMemo(
    () => (documents.data?.items || []).map((doc) => ({
      value: doc.id,
      label: `${doc.code ? `${doc.code} · ` : ''}${doc.title}`,
    })),
    [documents.data],
  );

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['quality-summary', projectId] });
    qc.invalidateQueries({ queryKey: ['quality-batches', projectId] });
    qc.invalidateQueries({ queryKey: ['quality-materials', projectId] });
    qc.invalidateQueries({ queryKey: ['quality-tests', projectId] });
    qc.invalidateQueries({ queryKey: ['quality-acceptances', projectId] });
  };

  if (summary.isError) {
    return <ErrorState message="质量台账加载失败" onRetry={() => summary.refetch()} />;
  }

  const s = summary.data;
  const pendingBatches = s?.inspection_batches.by_conclusion.pending || 0;
  const unqualifiedMaterials = s?.materials.by_recheck_result.unqualified || 0;
  const unqualifiedTests = s?.tests.by_result.unqualified || 0;

  return (
    <>
      <PageHeader
        title="质量验收"
        subtitle="检验批、材料进场、试验与验收台账；业务结论仅作记录，不替代资料审核。"
        extra={<Button icon={<ReloadOutlined />} onClick={invalidate}>刷新</Button>}
      />
      <ProjectTabs active="quality-records" />

      <Row gutter={12} style={{ marginBottom: 12 }}>
        <Col span={6}>
          <Card size="small">
            <Statistic title="检验批" value={s?.inspection_batches.total ?? 0} suffix={`待结论 ${pendingBatches}`} />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic
              title="材料进场"
              value={s?.materials.total ?? 0}
              suffix={`需复检 ${s?.materials.recheck_required ?? 0}`}
              valueStyle={unqualifiedMaterials ? { color: '#cf1322' } : undefined}
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic
              title="试验记录"
              value={s?.tests.total ?? 0}
              suffix={`不合格 ${unqualifiedTests}`}
              valueStyle={unqualifiedTests ? { color: '#cf1322' } : undefined}
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title="验收记录" value={s?.acceptances.total ?? 0} />
          </Card>
        </Col>
      </Row>

      <Tabs
        items={[
          {
            key: 'batches',
            label: '检验批',
            children: (
              <InspectionBatchTab
                projectId={projectId}
                nodeOptions={nodeOptions}
                nodeName={nodeName}
                documentOptions={documentOptions}
                onChanged={invalidate}
              />
            ),
          },
          {
            key: 'materials',
            label: '材料',
            children: (
              <MaterialTab
                projectId={projectId}
                nodeOptions={nodeOptions}
                nodeName={nodeName}
                documentOptions={documentOptions}
                onChanged={invalidate}
              />
            ),
          },
          {
            key: 'tests',
            label: '试验',
            children: (
              <TestTab
                projectId={projectId}
                nodeOptions={nodeOptions}
                nodeName={nodeName}
                documentOptions={documentOptions}
                onChanged={invalidate}
              />
            ),
          },
          {
            key: 'acceptances',
            label: '验收',
            children: (
              <AcceptanceTab
                projectId={projectId}
                documentOptions={documentOptions}
                onChanged={invalidate}
              />
            ),
          },
        ]}
      />
    </>
  );
}
