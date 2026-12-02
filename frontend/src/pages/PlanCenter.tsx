import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Card, Col, DatePicker, Form, Input, InputNumber, Modal, Row, Select,
  Space, Statistic, Table, Tabs, Tag, Typography, message,
} from 'antd';
import { PlusOutlined, ReloadOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { useNavigate, useParams } from 'react-router-dom';
import type { Dayjs } from 'dayjs';
import {
  plansApi, type PlanGenerateResult, type PlanItem, type PlanRecord,
} from '../api/plans';
import { structuresApi } from '../api/documents';
import { projectsApi } from '../api/projects';
import { getErrorMessage } from '../api/client';
import {
  EmptyState, ErrorState, Hint, LoadingState, PageHeader, ProjectTabs,
} from '../components';
import { categoryOptions, flattenTree, structureOptions } from '../utils/format';
import { categoriesApi } from '../api/documents';

const { Text } = Typography;

const ITEM_STATUS: Record<string, { label: string; color: string }> = {
  pending: { label: '待编制', color: 'default' },
  in_progress: { label: '编制中', color: 'blue' },
  submitted: { label: '已提交', color: 'geekblue' },
  approved: { label: '已通过', color: 'green' },
  waived: { label: '已豁免', color: 'orange' },
  not_applicable: { label: '不适用', color: 'default' },
};

const SOURCE_LABEL: Record<string, string> = {
  catalog: '目录', process: '工序', manual: '手工',
};

const ACTIONS: Record<string, string> = {
  create: '生成', update: '调整', waive: '豁免', reopen: '重开', regenerate: '重建', delete: '删除',
};

export default function PlanCenterPage() {
  const { id: projectId = '' } = useParams();
  const qc = useQueryClient();
  const [genOpen, setGenOpen] = useState(false);
  const [preview, setPreview] = useState<PlanGenerateResult | null>(null);
  const [activePlanId, setActivePlanId] = useState<string>();
  const [editingItem, setEditingItem] = useState<PlanItem | null>(null);
  const [creatingItem, setCreatingItem] = useState<string | null>(null);
  const [waiveItem, setWaiveItem] = useState<PlanItem | null>(null);
  const [genForm] = Form.useForm();
  const [itemForm] = Form.useForm();
  const [keyword, setKeyword] = useState('');
  const [statusFilter, setStatusFilter] = useState<string | undefined>();

  const plans = useQuery({
    queryKey: ['plans', projectId],
    queryFn: () => plansApi.list(projectId),
    enabled: !!projectId,
  });
  const structures = useQuery({
    queryKey: ['structure', projectId],
    queryFn: () => structuresApi.list(projectId),
    enabled: !!projectId,
  });
  const categories = useQuery({
    queryKey: ['categories', projectId],
    queryFn: () => categoriesApi.list(projectId),
    enabled: !!projectId,
  });
  const members = useQuery({
    queryKey: ['members', projectId],
    queryFn: () => projectsApi.listMembers(projectId),
    enabled: !!projectId,
  });

  const planList = plans.data || [];
  const planId = activePlanId || planList[0]?.id;
  const plan: PlanRecord | undefined = planList.find((p) => p.id === planId);

  const items = useQuery({
    queryKey: ['plan-items', planId, keyword, statusFilter],
    queryFn: () => plansApi.items(planId!, {
      keyword: keyword || undefined, status: statusFilter || undefined,
    }),
    enabled: !!planId,
  });
  const summary = useQuery({
    queryKey: ['plan-summary', planId],
    queryFn: () => plansApi.summary(planId!),
    enabled: !!planId,
  });
  const logs = useQuery({
    queryKey: ['plan-logs', planId],
    queryFn: () => plansApi.changeLogs(planId!),
    enabled: !!planId,
  });

  const nodeName = useMemo(() => {
    const map: Record<string, string> = {};
    flattenTree(structures.data || []).forEach((n) => { map[n.id] = n.name; });
    return map;
  }, [structures.data]);
  const memberName = useMemo(() => {
    const map: Record<string, string> = {};
    (members.data || []).forEach((m) => { map[m.user_id] = m.full_name || m.username; });
    return map;
  }, [members.data]);

  const refreshAll = () => {
    qc.invalidateQueries({ queryKey: ['plans', projectId] });
    qc.invalidateQueries({ queryKey: ['plan-items', planId] });
    qc.invalidateQueries({ queryKey: ['plan-summary', planId] });
    qc.invalidateQueries({ queryKey: ['plan-logs', planId] });
  };

  const navigate = useNavigate();

  const createDoc = useMutation({
    mutationFn: (itemId: string) => plansApi.createDocument(planId!, itemId),
    onMutate: (itemId) => setCreatingItem(itemId),
    onSuccess: (doc) => {
      message.success('资料已生成');
      refreshAll();
      navigate(`/documents/${doc.document_id}/edit`);
    },
    onError: (e) => message.error(getErrorMessage(e)),
    onSettled: () => setCreatingItem(null),
  });

  const handleCreateDocument = (item: PlanItem) => {
    if (!planId) return;
    createDoc.mutate(item.id);
  };

  const generate = useMutation({
    mutationFn: (values: {
      mode: 'preview' | 'commit'; code?: string; node_ids?: string[];
      category_codes?: string[]; include_process_rules?: boolean; due_date?: Dayjs;
    }) => plansApi.generate(projectId, {
      mode: values.mode,
      code: values.code || 'PLAN',
      scope: {
        node_ids: values.node_ids || [],
        category_codes: values.category_codes || [],
        include_process_rules: values.include_process_rules !== false,
      },
      due_date: values.due_date ? values.due_date.format('YYYY-MM-DD') : undefined,
    }),
    onSuccess: (result) => {
      if (result.mode === 'preview') {
        setPreview(result);
        message.success(`预览完成：共 ${result.total} 项`);
      } else {
        setGenOpen(false);
        setPreview(null);
        message.success(`已生成 ${result.created} 项，跳过 ${result.skipped} 项`);
        if (result.plan_id) setActivePlanId(result.plan_id);
        refreshAll();
      }
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const updateItem = useMutation({
    mutationFn: (values: {
      status?: string; required_qty?: number; due_date?: Dayjs; owner_id?: string; reason: string;
    }) => plansApi.updateItem(editingItem!.id, {
      status: values.status,
      required_qty: values.required_qty,
      owner_id: values.owner_id,
      due_date: values.due_date ? values.due_date.format('YYYY-MM-DD') : undefined,
      reason: values.reason,
    }),
    onSuccess: () => { message.success('计划项已更新'); setEditingItem(null); itemForm.resetFields(); refreshAll(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const waive = useMutation({
    mutationFn: (reason: string) => plansApi.waive(waiveItem!.id, reason),
    onSuccess: () => { message.success('已豁免'); setWaiveItem(null); refreshAll(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  if (plans.isLoading) return <LoadingState />;
  if (plans.isError) return <ErrorState message="资料计划加载失败" onRetry={() => plans.refetch()} />;

  const s = summary.data;
  const itemRows = items.data || [];

  return (
    <>
      <PageHeader
        title="资料计划"
        subtitle="由目录必做项 × 施工部位生成，工序规则可覆盖；变更需填写原因并留痕"
        extra={
          <Space>
            <Button icon={<ReloadOutlined />} onClick={() => refreshAll()}>刷新</Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setGenOpen(true)}>
              生成资料计划
            </Button>
          </Space>
        }
      />
      <ProjectTabs active="plan" />

      {planList.length === 0 ? (
        <EmptyState
          description="还没有资料计划：先确认目录中已设置「应做份数」，并建立单位工程/楼栋/楼层等部位，然后生成计划。"
          extra={<Button type="primary" onClick={() => setGenOpen(true)}>生成资料计划</Button>}
        />
      ) : (
        <>
          <Space style={{ marginBottom: 12 }}>
            <Text strong>当前计划</Text>
            <Select
              style={{ minWidth: 320 }}
              value={planId}
              onChange={setActivePlanId}
              options={planList.map((p) => ({
                value: p.id,
                label: `${p.code} v${p.version} · ${p.status === 'active' ? '执行中' : p.status} · ${p.id.slice(0, 6)}`,
              }))}
            />
            {plan && <Tag color={plan.status === 'active' ? 'green' : 'default'}>{plan.status}</Tag>}
          </Space>

          {s && (
            <Row gutter={12} style={{ marginBottom: 12 }}>
              <Col span={4}><Card size="small"><Statistic title="计划项" value={s.total} /></Card></Col>
              <Col span={5}><Card size="small"><Statistic title="完成率" value={s.completion_rate} suffix="%" /></Card></Col>
              <Col span={5}><Card size="small"><Statistic title="逾期" value={s.overdue} valueStyle={{ color: s.overdue ? '#cf1322' : undefined }} /></Card></Col>
              <Col span={5}><Card size="small"><Statistic title="待编制" value={s.by_status.pending || 0} /></Card></Col>
              <Col span={5}><Card size="small"><Statistic title="已通过" value={s.by_status.approved || 0} /></Card></Col>
            </Row>
          )}

          <Tabs
            items={[
              {
                key: 'items',
                label: `计划项（${itemRows.length}）`,
                children: (
                  <>
                    <Space style={{ marginBottom: 12 }} wrap>
                      <Input.Search
                        allowClear placeholder="搜索目录/部位编码或名称" style={{ width: 280 }}
                        onSearch={(v) => setKeyword(v.trim())}
                      />
                      <Select
                        allowClear placeholder="状态" style={{ width: 150 }}
                        value={statusFilter}
                        onChange={setStatusFilter}
                        options={Object.entries(ITEM_STATUS).map(([value, m]) => ({ value, label: m.label }))}
                      />
                      <Hint>调整数量、负责人、截止日期或状态都必须填写原因。</Hint>
                    </Space>
                    <Table<PlanItem>
                      rowKey="id"
                      size="small"
                      loading={items.isLoading}
                      dataSource={itemRows}
                      pagination={{ pageSize: 20, showSizeChanger: true }}
                      columns={[
                        { title: '目录编码', dataIndex: 'category_code', width: 170 },
                        { title: '资料名称', dataIndex: 'category_name' },
                        {
                          title: '部位', dataIndex: 'location_name', width: 140,
                          render: (v: string, r) => v || nodeName[r.structure_node_id || ''] || '—',
                        },
                        { title: '模板', dataIndex: 'template_code', width: 120, render: (v: string) => v || '—' },
                        { title: '份数', dataIndex: 'required_qty', width: 70 },
                        {
                          title: '来源', dataIndex: 'source', width: 80,
                          render: (v: string) => <Tag>{SOURCE_LABEL[v] || v}</Tag>,
                        },
                        {
                          title: '状态', dataIndex: 'status', width: 100,
                          render: (v: string) => <Tag color={ITEM_STATUS[v]?.color}>{ITEM_STATUS[v]?.label || v}</Tag>,
                        },
                        { title: '负责人', dataIndex: 'owner_id', width: 100,
                          render: (v?: string) => (v ? memberName[v] || '成员' : '—') },
                        { title: '截止', dataIndex: 'due_date', width: 110, render: (v?: string) => v || '—' },
                        {
                          title: '操作', width: 150,
                          render: (_, record) => (
                            <Space size={4}>
                              <Button size="small" type="link" onClick={() => {
                                setEditingItem(record);
                                itemForm.setFieldsValue({
                                  status: record.status,
                                  required_qty: record.required_qty,
                                  owner_id: record.owner_id || undefined,
                                });
                              }}>调整</Button>
                              {record.status !== 'waived' && (
                                <Button size="small" type="link" onClick={() => setWaiveItem(record)}>豁免</Button>
                              )}
                              {!record.document_id && record.status !== 'waived' && record.status !== 'not_applicable' && (
                                <Button size="small" type="link" loading={creatingItem === record.id}
                                  onClick={() => handleCreateDocument(record)}>编制</Button>
                              )}
                            </Space>
                          ),
                        },
                      ]}
                    />
                  </>
                ),
              },
              {
                key: 'logs',
                label: `变更记录（${(logs.data || []).length}）`,
                children: (
                  <Table
                    rowKey="id"
                    size="small"
                    loading={logs.isLoading}
                    dataSource={logs.data || []}
                    pagination={{ pageSize: 20, hideOnSinglePage: true }}
                    columns={[
                      { title: '时间', dataIndex: 'created_at', width: 170,
                        render: (v: string) => (v ? v.replace('T', ' ').slice(0, 19) : '—') },
                      { title: '动作', dataIndex: 'action', width: 90,
                        render: (v: string) => <Tag>{ACTIONS[v] || v}</Tag> },
                      { title: '原因', dataIndex: 'reason', render: (v: string) => v || '—' },
                      { title: '变更前', dataIndex: 'before', width: 220,
                        render: (v: Record<string, unknown>) => <Text code>{JSON.stringify(v || {})}</Text> },
                      { title: '变更后', dataIndex: 'after', width: 220,
                        render: (v: Record<string, unknown>) => <Text code>{JSON.stringify(v || {})}</Text> },
                    ]}
                  />
                ),
              },
            ]}
          />
        </>
      )}

      <Modal
        title="生成资料计划"
        open={genOpen}
        onCancel={() => { setGenOpen(false); setPreview(null); }}
        footer={null}
        width={760}
        destroyOnClose
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message="生成依据"
          description="目录中「应做份数」非空的节点 × 选中的施工部位；启用中的工序资料规则会覆盖同一「目录 + 部位」项。预览不会写入数据库。"
        />
        <Form
          form={genForm}
          layout="vertical"
          initialValues={{ mode: 'preview', code: 'PLAN', include_process_rules: true }}
          onFinish={(values) => generate.mutate(values)}
        >
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="code" label="计划编码" style={{ flex: 1 }} rules={[{ required: true }]}>
              <Input placeholder="PLAN" />
            </Form.Item>
            <Form.Item name="due_date" label="统一截止日期" style={{ flex: 1 }}>
              <DatePicker style={{ width: '100%' }} />
            </Form.Item>
          </Space>
          <Form.Item name="node_ids" label="施工部位（留空=全部单位工程/楼栋/楼层/区域/部位）">
            <Select mode="multiple" allowClear showSearch optionFilterProp="label"
              options={structureOptions(structures.data || [])} placeholder="选择部位" />
          </Form.Item>
          <Form.Item name="category_codes" label="限定目录（留空=全部必做目录）">
            <Select mode="multiple" allowClear showSearch optionFilterProp="label"
              options={categoryOptions(categories.data || [])} placeholder="选择目录" />
          </Form.Item>
          <Form.Item name="include_process_rules" label="应用工序资料规则" valuePropName="checked">
            <Select options={[{ value: true, label: '是' }, { value: false, label: '否' }]} />
          </Form.Item>
          <Space>
            <Button icon={<ThunderboltOutlined />} loading={generate.isPending}
              onClick={() => { genForm.setFieldValue('mode', 'preview'); genForm.submit(); }}>
              预览
            </Button>
            <Button type="primary" loading={generate.isPending}
              onClick={() => { genForm.setFieldValue('mode', 'commit'); genForm.submit(); }}>
              生成并写入
            </Button>
          </Space>
        </Form>

        {preview && (
          <div style={{ marginTop: 16 }}>
            <Space style={{ marginBottom: 8 }}>
              <Tag color="blue">预览</Tag>
              <Text>共 {preview.total} 项</Text>
              {Object.entries(preview.by_source).map(([k, v]) => (
                <Tag key={k}>{SOURCE_LABEL[k] || k} {v}</Tag>
              ))}
            </Space>
            <Table
              rowKey={(r) => `${r.category_code}-${r.structure_node_id || ''}`}
              size="small"
              dataSource={preview.items}
              pagination={{ pageSize: 10, hideOnSinglePage: true }}
              columns={[
                { title: '目录编码', dataIndex: 'category_code', width: 160 },
                { title: '资料名称', dataIndex: 'category_name' },
                { title: '部位', dataIndex: 'location_name', width: 120, render: (v: string) => v || '—' },
                { title: '份数', dataIndex: 'required_qty', width: 70 },
                { title: '来源', dataIndex: 'source', width: 80,
                  render: (v: string) => SOURCE_LABEL[v] || v },
              ]}
            />
          </div>
        )}
      </Modal>

      <Modal
        title="调整计划项"
        open={!!editingItem}
        onCancel={() => { setEditingItem(null); itemForm.resetFields(); }}
        onOk={() => itemForm.submit()}
        confirmLoading={updateItem.isPending}
        destroyOnClose
      >
        <Form form={itemForm} layout="vertical" onFinish={(v) => updateItem.mutate(v)}>
          <Form.Item label="资料">
            <Text>{editingItem?.category_code} · {editingItem?.category_name}</Text>
          </Form.Item>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="status" label="状态" style={{ flex: 1 }}>
              <Select options={Object.entries(ITEM_STATUS).map(([value, m]) => ({ value, label: m.label }))} />
            </Form.Item>
            <Form.Item name="required_qty" label="应做份数" style={{ flex: 1 }}>
              <InputNumber min={0} max={99} style={{ width: '100%' }} />
            </Form.Item>
          </Space>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="owner_id" label="负责人" style={{ flex: 1 }}>
              <Select allowClear showSearch optionFilterProp="label"
                options={(members.data || []).map((m) => ({
                  value: m.user_id, label: m.full_name || m.username,
                }))} />
            </Form.Item>
            <Form.Item name="due_date" label="截止日期" style={{ flex: 1 }}>
              <DatePicker style={{ width: '100%' }} />
            </Form.Item>
          </Space>
          <Form.Item name="reason" label="变更原因（必填）"
            rules={[{ required: true, min: 2, message: '请说明调整原因，将写入变更记录' }]}>
            <Input.TextArea rows={2} placeholder="例如：监理要求增加一份，或该部位取消" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="豁免计划项"
        open={!!waiveItem}
        onCancel={() => setWaiveItem(null)}
        onOk={() => {
          const el = document.getElementById('waive-reason') as HTMLInputElement | null;
          if (!el?.value.trim()) { message.error('请填写豁免原因'); return; }
          waive.mutate(el.value.trim());
        }}
        confirmLoading={waive.isPending}
        destroyOnClose
      >
        <Text type="secondary">
          {waiveItem?.category_code} · {waiveItem?.category_name}（{waiveItem?.location_name || '全项目'}）
        </Text>
        <Input.TextArea id="waive-reason" rows={3} style={{ marginTop: 8 }} placeholder="豁免原因（必填）" />
      </Modal>
    </>
  );
}
