import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Button, Drawer, Form, Input, InputNumber, Modal, Popconfirm, Select, Space, Switch,
  Table, Tabs, Tag, Typography, message,
} from 'antd';
import { PlusOutlined, PlayCircleOutlined, CheckCircleOutlined, ApartmentOutlined } from '@ant-design/icons';
import { useParams } from 'react-router-dom';
import { processesApi, type ProcessInput, type ProcessRecord, type ProcessRule } from '../api/processes';
import { structuresApi } from '../api/documents';
import { getErrorMessage } from '../api/client';
import { ErrorState, LoadingState, PageHeader, ProjectTabs } from '../components';
import { flattenTree, structureOptions } from '../utils/format';

const { Text } = Typography;

const STATUS_META: Record<string, { label: string; color: string }> = {
  pending: { label: '未开始', color: 'default' },
  in_progress: { label: '进行中', color: 'blue' },
  completed: { label: '已完成', color: 'green' },
  paused: { label: '暂停', color: 'orange' },
  cancelled: { label: '已取消', color: 'red' },
};

const TRIGGERS = [
  { value: 'on_start', label: '工序开始时' },
  { value: 'on_finish', label: '工序完成时' },
  { value: 'on_inspection', label: '验收节点' },
  { value: 'manual', label: '手工触发' },
];

const DEPENDENCY_TYPES = [
  { value: 'finish_to_start', label: '完成后开始（F-S）' },
  { value: 'start_to_start', label: '同步开始（S-S）' },
  { value: 'finish_to_finish', label: '同步完成（F-F）' },
];

async function forceConfirm(action: 'start' | 'complete', run: (reason: string) => Promise<unknown>) {
  let reason = '';
  await new Promise<void>((resolve, reject) => {
    Modal.confirm({
      title: action === 'start' ? '强行开始工序？' : '强行完成工序？',
      content: (
        <div>
          <Text type="secondary">当前操作会绕过状态或前置工序校验，请填写原因（将写入审计日志）。</Text>
          <Input.TextArea rows={3} style={{ marginTop: 8 }} onChange={(e) => { reason = e.target.value; }} />
        </div>
      ),
      okText: '确认',
      cancelText: '取消',
      onOk: () => (reason.trim() ? run(reason.trim()).then(() => resolve()).catch(reject) : Promise.reject(new Error('请填写原因'))),
      onCancel: () => reject(new Error('cancelled')),
    });
  }).catch(() => undefined);
}

export default function ProcessListPage() {
  const { id: projectId = '' } = useParams();
  const qc = useQueryClient();
  const [editing, setEditing] = useState<ProcessRecord | 'new' | null>(null);
  const [depTarget, setDepTarget] = useState<ProcessRecord | null>(null);
  const [ruleOpen, setRuleOpen] = useState(false);
  const [form] = Form.useForm();

  const structures = useQuery({
    queryKey: ['structure', projectId],
    queryFn: () => structuresApi.list(projectId),
    enabled: !!projectId,
  });
  const processes = useQuery({
    queryKey: ['processes', projectId],
    queryFn: () => processesApi.list(projectId),
    enabled: !!projectId,
  });
  const rules = useQuery({
    queryKey: ['process-rules', projectId],
    queryFn: () => processesApi.rules(projectId),
    enabled: !!projectId,
  });

  const nodeOptions = useMemo(
    () => structureOptions(structures.data || []),
    [structures.data],
  );
  const nodeName = useMemo(() => {
    const map: Record<string, string> = {};
    flattenTree(structures.data || []).forEach((n) => { map[n.id] = n.name; });
    return map;
  }, [structures.data]);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['processes', projectId] });
    qc.invalidateQueries({ queryKey: ['process-rules', projectId] });
  };

  const save = useMutation({
    mutationFn: (values: ProcessInput) =>
      editing && editing !== 'new'
        ? processesApi.update(editing.id, values)
        : processesApi.create(projectId, values),
    onSuccess: () => {
      message.success('工序已保存');
      setEditing(null);
      form.resetFields();
      invalidate();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const transition = useMutation({
    mutationFn: async ({ record, action }: { record: ProcessRecord; action: 'start' | 'complete' }) => {
      try {
        return action === 'start'
          ? await processesApi.start(record.id)
          : await processesApi.complete(record.id);
      } catch (e) {
        const status = (e as { status?: number }).status;
        if (status === 409) {
          await forceConfirm(action, (reason) =>
            action === 'start'
              ? processesApi.start(record.id, { force: true, reason })
              : processesApi.complete(record.id, { force: true, reason }),
          );
          return null;
        }
        throw e;
      }
    },
    onSuccess: (r) => {
      if (r) message.success('状态已更新');
      invalidate();
    },
    onError: (e) => {
      if ((e as Error).message !== 'cancelled') message.error(getErrorMessage(e));
    },
  });

  const remove = useMutation({
    mutationFn: (processId: string) => processesApi.remove(processId),
    onSuccess: () => { message.success('工序已删除'); invalidate(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const saveRule = useMutation({
    mutationFn: (values: Omit<ProcessRule, 'id' | 'project_id' | 'condition' | 'standard_clause_refs'>) =>
      processesApi.createRule(projectId, values),
    onSuccess: () => { message.success('规则已创建'); setRuleOpen(false); invalidate(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const toggleRule = useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) =>
      processesApi.updateRule(id, { active }),
    onSuccess: () => invalidate(),
    onError: (e) => message.error(getErrorMessage(e)),
  });

  if (processes.isLoading) return <LoadingState />;
  if (processes.isError) return <ErrorState message="工序列表加载失败" onRetry={() => processes.refetch()} />;

  const list = processes.data || [];
  const ruleList = rules.data || [];

  return (
    <>
      <PageHeader title="施工工序" subtitle="工序是资料产生的驱动源：工序开始或完成时自动生成资料任务" />
      <ProjectTabs active="processes" />
      <Tabs
        items={[
          {
            key: 'processes',
            label: `工序（${list.length}）`,
            children: (
              <>
                <Space style={{ marginBottom: 12 }}>
                  <Button type="primary" icon={<PlusOutlined />} onClick={() => {
                    setEditing('new');
                    form.setFieldsValue({ process_type: '结构', status: 'pending', progress: 0 });
                  }}>新建工序</Button>
                  <Text type="secondary">共 {list.length} 道工序；前置未完成的工序不能直接开始。</Text>
                </Space>
                <Table<ProcessRecord>
                  rowKey="id"
                  size="small"
                  dataSource={list}
                  pagination={{ pageSize: 20, hideOnSinglePage: true }}
                  columns={[
                    { title: '编码', dataIndex: 'code', width: 110 },
                    { title: '工序名称', dataIndex: 'name' },
                    { title: '阶段', dataIndex: 'stage', width: 120 },
                    { title: '类型', dataIndex: 'process_type', width: 90 },
                    {
                      title: '部位', dataIndex: 'structure_node_id', width: 160,
                      render: (v?: string) => (v ? nodeName[v] || v : '—'),
                    },
                    {
                      title: '状态', dataIndex: 'status', width: 100,
                      render: (v: string) => <Tag color={STATUS_META[v]?.color}>{STATUS_META[v]?.label || v}</Tag>,
                    },
                    {
                      title: '进度', dataIndex: 'progress', width: 90,
                      render: (v: number) => `${v}%`,
                    },
                    {
                      title: '操作', width: 240,
                      render: (_, record) => (
                        <Space size={4}>
                          {record.status !== 'completed' && record.status !== 'cancelled' && (
                            <Button size="small" type="link" icon={<PlayCircleOutlined />}
                              loading={transition.isPending}
                              onClick={() => transition.mutate({ record, action: 'start' })}>开始</Button>
                          )}
                          {record.status !== 'completed' && (
                            <Button size="small" type="link" icon={<CheckCircleOutlined />}
                              onClick={() => transition.mutate({ record, action: 'complete' })}>完成</Button>
                          )}
                          <Button size="small" type="link" icon={<ApartmentOutlined />}
                            onClick={() => setDepTarget(record)}>依赖</Button>
                          <Button size="small" type="link" onClick={() => {
                            setEditing(record);
                            form.setFieldsValue({ ...record });
                          }}>编辑</Button>
                          <Popconfirm title="删除该工序？" onConfirm={() => remove.mutate(record.id)}>
                            <Button size="small" type="link" danger>删除</Button>
                          </Popconfirm>
                        </Space>
                      ),
                    },
                  ]}
                />
              </>
            ),
          },
          {
            key: 'rules',
            label: `工序资料规则（${ruleList.length}）`,
            children: (
              <>
                <Space style={{ marginBottom: 12 }}>
                  <Button type="primary" icon={<PlusOutlined />} onClick={() => setRuleOpen(true)}>新建规则</Button>
                  <Text type="secondary">规则参与资料计划生成；同一「目录 + 部位」上规则优先于目录默认数量。</Text>
                </Space>
                <Table<ProcessRule>
                  rowKey="id"
                  size="small"
                  dataSource={ruleList}
                  pagination={{ pageSize: 20, hideOnSinglePage: true }}
                  columns={[
                    { title: '触发', dataIndex: 'trigger', width: 110,
                      render: (v: string) => TRIGGERS.find((t) => t.value === v)?.label || v },
                    { title: '目录编码', dataIndex: 'category_code', width: 140 },
                    { title: '模板编码', dataIndex: 'template_code', width: 140,
                      render: (v: string) => v || '—' },
                    { title: '应做份数', dataIndex: 'required_qty', width: 100 },
                    { title: '提前/延后天数', dataIndex: 'offset_days', width: 120 },
                    { title: '优先级', dataIndex: 'priority', width: 90 },
                    { title: '说明', dataIndex: 'description' },
                    { title: '启用', dataIndex: 'active', width: 80,
                      render: (v: boolean, r) => (
                        <Switch size="small" checked={v}
                          onChange={(active) => toggleRule.mutate({ id: r.id, active })} />
                      ) },
                  ]}
                />
              </>
            ),
          },
        ]}
      />

      <Modal
        title={editing && editing !== 'new' ? `编辑工序 ${editing.code}` : '新建工序'}
        open={!!editing}
        onCancel={() => { setEditing(null); form.resetFields(); }}
        onOk={() => form.submit()}
        confirmLoading={save.isPending}
        destroyOnClose
      >
        <Form form={form} layout="vertical" onFinish={(v) => save.mutate(v as ProcessInput)}>
          <Form.Item name="name" label="工序名称" rules={[{ required: true, message: '请输入工序名称' }]}>
            <Input placeholder="例如：钢筋绑扎" />
          </Form.Item>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="code" label="编码（留空自动生成）" style={{ flex: 1 }}>
              <Input placeholder="PRC-001" />
            </Form.Item>
            <Form.Item name="stage" label="施工阶段" style={{ flex: 1 }}>
              <Input placeholder="主体结构" />
            </Form.Item>
          </Space>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="process_type" label="工序类型" style={{ flex: 1 }}>
              <Select options={[
                { value: '结构', label: '结构' }, { value: '砌体', label: '砌体' },
                { value: '装饰', label: '装饰' }, { value: '安装', label: '安装' },
                { value: '基础', label: '基础' }, { value: '其他', label: '其他' },
              ]} />
            </Form.Item>
            <Form.Item name="structure_node_id" label="施工部位" style={{ flex: 1 }}>
              <Select allowClear showSearch optionFilterProp="label" options={nodeOptions} placeholder="选择结构节点" />
            </Form.Item>
          </Space>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="planned_start_date" label="计划开始" style={{ flex: 1 }}>
              <Input placeholder="YYYY-MM-DD" />
            </Form.Item>
            <Form.Item name="planned_end_date" label="计划完成" style={{ flex: 1 }}>
              <Input placeholder="YYYY-MM-DD" />
            </Form.Item>
          </Space>
          <Form.Item name="description" label="说明">
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="新建工序资料规则"
        open={ruleOpen}
        onCancel={() => setRuleOpen(false)}
        onOk={() => {
          const el = document.getElementById('rule-form') as HTMLFormElement | null;
          el?.requestSubmit();
        }}
        destroyOnClose
      >
        <Form
          id="rule-form"
          layout="vertical"
          initialValues={{ trigger: 'on_finish', required_qty: 1, offset_days: 0, priority: 0, active: true }}
          onFinish={(v) => saveRule.mutate(v)}
        >
          <Form.Item name="process_id" label="关联工序（可留空，表示项目级规则）">
            <Select allowClear showSearch optionFilterProp="label"
              options={list.map((p) => ({ value: p.id, label: `${p.code} ${p.name}` }))} />
          </Form.Item>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="trigger" label="触发时机" rules={[{ required: true }]} style={{ flex: 1 }}>
              <Select options={TRIGGERS} />
            </Form.Item>
            <Form.Item name="category_code" label="目录编码" rules={[{ required: true, message: '必填' }]} style={{ flex: 1 }}>
              <Input placeholder="例如 SN-FJ-02-01-01" />
            </Form.Item>
          </Space>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="template_code" label="模板编码" style={{ flex: 1 }}>
              <Input placeholder="可留空" />
            </Form.Item>
            <Form.Item name="required_qty" label="应做份数" style={{ flex: 1 }}>
              <InputNumber min={0} max={99} style={{ width: '100%' }} />
            </Form.Item>
          </Space>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="offset_days" label="相对天数" style={{ flex: 1 }}>
              <InputNumber min={-365} max={365} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="priority" label="优先级" style={{ flex: 1 }}>
              <InputNumber min={0} max={100} style={{ width: '100%' }} />
            </Form.Item>
          </Space>
          <Form.Item name="description" label="说明">
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
      </Modal>

      <Drawer
        title={depTarget ? `工序依赖 · ${depTarget.name}` : '工序依赖'}
        open={!!depTarget}
        onClose={() => setDepTarget(null)}
        width={480}
        destroyOnClose
        extra={depTarget && <DependencyEditor process={depTarget} options={list} onChange={invalidate} />}
      >
        {depTarget && <DependencyList process={depTarget} nameOf={(pid) => list.find((p) => p.id === pid)?.name || pid} />}
      </Drawer>
    </>
  );
}

function DependencyEditor({ process, options, onChange }: {
  process: ProcessRecord;
  options: ProcessRecord[];
  onChange: () => void;
}) {
  const [depId, setDepId] = useState<string>();
  const [type, setType] = useState('finish_to_start');
  const add = useMutation({
    mutationFn: () => processesApi.addDependency(process.id!, {
      depends_on_process_id: depId!, dependency_type: type,
    }),
    onSuccess: () => { message.success('依赖已添加'); setDepId(undefined); onChange(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  return (
    <Space.Compact style={{ width: 320 }}>
      <Select
        style={{ width: 150 }}
        placeholder="前置工序"
        value={depId}
        onChange={setDepId}
        showSearch
        optionFilterProp="label"
        options={options.filter((p) => p.id !== process.id)
          .map((p) => ({ value: p.id, label: `${p.code} ${p.name}` }))}
      />
      <Select style={{ width: 110 }} value={type} onChange={setType} options={DEPENDENCY_TYPES} />
      <Button type="primary" disabled={!depId} loading={add.isPending} onClick={() => add.mutate()}>添加</Button>
    </Space.Compact>
  );
}

function DependencyList({ process, nameOf }: { process: ProcessRecord; nameOf: (id: string) => string }) {
  const qc = useQueryClient();
  const deps = useQuery({
    queryKey: ['process-deps', process.id],
    queryFn: () => processesApi.dependencies(process.id),
  });
  const remove = useMutation({
    mutationFn: (depId: string) => processesApi.removeDependency(process.id, depId),
    onSuccess: () => {
      message.success('依赖已删除');
      qc.invalidateQueries({ queryKey: ['process-deps', process.id] });
      qc.invalidateQueries({ queryKey: ['processes'] });
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  if (deps.isLoading) return <LoadingState />;
  const rows = deps.data || [];
  return (
    <Table
      rowKey="id"
      size="small"
      dataSource={rows}
      pagination={false}
      locale={{ emptyText: '暂无前置依赖' }}
      columns={[
        { title: '前置工序', dataIndex: 'depends_on_process_id', render: (v: string) => nameOf(v) },
        { title: '类型', dataIndex: 'dependency_type', width: 130,
          render: (v: string) => DEPENDENCY_TYPES.find((t) => t.value === v)?.label || v },
        { title: '间隔天', dataIndex: 'lag_days', width: 80 },
        { title: '', width: 60, render: (_, r) => (
          <Popconfirm title="删除该依赖？" onConfirm={() => remove.mutate(r.id)}>
            <Button size="small" type="link" danger>删除</Button>
          </Popconfirm>
        ) },
      ]}
    />
  );
}
