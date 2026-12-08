import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Card, Drawer, Empty, Form, Input, Select, Space, Table, Tag, Typography,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { PrinterOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { projectsApi } from '../api/projects';
import { getErrorMessage } from '../api/client';
import { formWorkbenchApi, type WorkbenchForm } from '../api/formWorkbench';
import { PageHeader, SectionCard } from '../components';

const { Text, Paragraph } = Typography;

const PRINT_STYLE = `
  body { font-family: "SimSun", serif; color: #000; margin: 16mm; }
  h1 { font-size: 18px; text-align: center; margin: 0 0 6px; }
  h2 { font-size: 12px; text-align: center; font-weight: normal; margin: 0 0 14px; }
  table { width: 100%; border-collapse: collapse; font-size: 11px; }
  th, td { border: 1px solid #000; padding: 5px 6px; vertical-align: top; }
  th { width: 28%; background: #f2f2f2; text-align: left; font-weight: normal; }
  .note { margin-top: 10px; font-size: 9px; color: #555; }
  @page { size: A4 portrait; margin: 12mm; }
`;

function esc(value: string) {
  return value
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function printForm(form: WorkbenchForm, values: Record<string, string>, projectName: string) {
  const rows = form.fields.map((f) => (
    `<tr><th>${esc(f.label)}</th><td>${esc(values[f.key] || '')}</td></tr>`
  )).join('');
  const win = window.open('', '_blank', 'width=900,height=1000');
  if (!win) {
    message.warning('浏览器阻止了打印窗口，请允许弹出窗口');
    return;
  }
  win.document.write(`<!doctype html><html><head><meta charset="utf-8">
    <title>${esc(form.name)}</title><style>${PRINT_STYLE}</style></head><body>
    <h1>${esc(form.name)}</h1>
    <h2>${esc(projectName)}</h2>
    <table>${rows}</table>
    <div class="note">原型表：表号、表头、签字栏尚未按陕西地方官方表格替换；本页不构成合规结论，签字盖章需线下完成。</div>
    </body></html>`);
  win.document.close();
  win.focus();
  win.print();
}

export function FormWorkbenchPage() {
  const queryClient = useQueryClient();
  const [projectId, setProjectId] = useState('');
  const [nodeId, setNodeId] = useState('');
  const [editingCode, setEditingCode] = useState('');
  const [form] = Form.useForm<Record<string, string>>();

  const projectsQuery = useQuery({
    queryKey: ['projects', 'form-workbench'],
    queryFn: () => projectsApi.list({ page_size: 100 }),
  });
  const projects = useMemo(() => projectsQuery.data?.items ?? [], [projectsQuery.data]);

  useEffect(() => {
    if (!projectId && projects.length > 0) setProjectId(projects[0].id);
  }, [projectId, projects]);

  const workbenchQuery = useQuery({
    queryKey: ['form-workbench', projectId, nodeId],
    queryFn: () => formWorkbenchApi.get(projectId, nodeId || undefined),
    enabled: Boolean(projectId),
  });
  const data = workbenchQuery.data;

  useEffect(() => {
    if (!data || nodeId) return;
    const leaf = [...data.nodes].reverse().find((n) => n.node_type === 'floor')
      || data.nodes.find((n) => n.node_type !== 'unit')
      || data.nodes[0];
    if (leaf) setNodeId(leaf.id);
  }, [data, nodeId]);

  const editing = useMemo(
    () => data?.forms.find((f) => f.code === editingCode) || null,
    [data, editingCode],
  );

  const openForm = (item: WorkbenchForm) => {
    const values = { ...(data?.dictionary ?? {}), ...(item.instance?.values ?? {}) };
    setEditingCode(item.code);
    form.setFieldsValue(values);
  };

  const save = useMutation({
    mutationFn: (values: Record<string, string>) =>
      formWorkbenchApi.save(projectId, editingCode, nodeId, values),
    onSuccess: (res) => {
      message.success('已保存');
      queryClient.invalidateQueries({ queryKey: ['form-workbench', projectId, nodeId] });
      if (editing) {
        form.setFieldsValue(res.instance.values);
        setEditingCode('');
      }
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const generate = useMutation({
    mutationFn: (code: string) => formWorkbenchApi.generate(projectId, code, nodeId),
    onSuccess: (res, code) => {
      message.success('已从上游表生成，请核对后打印');
      queryClient.invalidateQueries({ queryKey: ['form-workbench', projectId, nodeId] });
      setEditingCode(code);
      form.setFieldsValue(res.instance.values);
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const columns: ColumnsType<WorkbenchForm> = [
    {
      title: '表格',
      dataIndex: 'name',
      render: (name: string, row) => (
        <Space direction="vertical" size={0}>
          <Text strong>{name}</Text>
          <Text type="secondary" style={{ fontSize: 12 }}>{row.code} · {row.document_type}</Text>
        </Space>
      ),
    },
    {
      title: '状态',
      width: 130,
      render: (_, row) => row.instance
        ? <Tag color="green">已填 v{row.instance.version}</Tag>
        : row.can_generate
          ? <Tag color="blue">可自动生成</Tag>
          : <Tag>待填</Tag>,
    },
    {
      title: '上游',
      width: 220,
      render: (_, row) => row.instance
        ? <Text type="secondary">最近保存 {row.instance.updated_at?.slice(0, 16).replace('T', ' ')}</Text>
        : row.missing_sources.length > 0
          ? <Text type="warning">缺少：{row.missing_sources.map((s) => s.name).join('、')}</Text>
          : row.sources.length > 0
            ? <Text type="secondary">来自：{row.sources.map((s) => s.name).join('、')}</Text>
            : <Text type="secondary">手工填写</Text>,
    },
    {
      title: '操作',
      width: 210,
      render: (_, row) => (
        <Space>
          <Button size="small" onClick={() => openForm(row)}>
            {row.instance ? '编辑' : '填写'}
          </Button>
          {!row.instance && row.can_generate ? (
            <Button size="small" type="primary" ghost icon={<ThunderboltOutlined />}
              loading={generate.isPending} onClick={() => generate.mutate(row.code)}>
              自动生成
            </Button>
          ) : null}
          {row.instance ? (
            <Button size="small" icon={<PrinterOutlined />}
              onClick={() => printForm(row, row.instance!.values, data?.project.name || '')}>
              打印
            </Button>
          ) : null}
        </Space>
      ),
    },
  ];

  const sections = useMemo(() => {
    if (!editing) return [];
    const order: string[] = [];
    const map: Record<string, typeof editing.fields> = {};
    editing.fields.forEach((field) => {
      if (!map[field.section]) {
        map[field.section] = [];
        order.push(field.section);
      }
      map[field.section].push(field);
    });
    return order.map((title) => ({ title, fields: map[title] }));
  }, [editing]);

  return (
    <div>
      <PageHeader
        title="资料员模式"
        subtitle="选工程 → 选部位 → 填表 → 从上游表生成 → 打印。当前为五张原型表，不是陕西官方表格。"
      />

      <Alert
        type="warning"
        showIcon
        style={{ marginBottom: 16 }}
        message="原型验证，不构成合规依据"
        description="表号、表头、签字栏仍待陕西官方表格替换；系统不自动判定合格，也不代替签字盖章。"
      />

      <SectionCard title="选择工程与部位">
        <Space wrap size="large" align="end">
          <div>
            <Text type="secondary" style={{ display: 'block', marginBottom: 4 }}>工程</Text>
            <Select
              showSearch
              optionFilterProp="label"
              style={{ minWidth: 320 }}
              value={projectId || undefined}
              placeholder="选择工程"
              onChange={(v) => { setProjectId(v); setNodeId(''); }}
              options={projects.map((p) => ({ value: p.id, label: `${p.name}（${p.code}）` }))}
            />
          </div>
          <div>
            <Text type="secondary" style={{ display: 'block', marginBottom: 4 }}>部位</Text>
            <Select
              style={{ minWidth: 260 }}
              value={nodeId || undefined}
              placeholder={data?.nodes.length ? '选择结构部位' : '该项目还没有结构节点'}
              onChange={setNodeId}
              options={(data?.nodes ?? []).map((n) => ({ value: n.id, label: n.label }))}
            />
          </div>
          <Button onClick={() => workbenchQuery.refetch()} loading={workbenchQuery.isFetching}>
            刷新
          </Button>
        </Space>
      </SectionCard>

      <SectionCard title="应做表格">
        {workbenchQuery.isError ? (
          <Alert type="error" showIcon message={getErrorMessage(workbenchQuery.error)} />
        ) : null}
        <Table<WorkbenchForm>
          rowKey="code"
          size="middle"
          loading={workbenchQuery.isLoading}
          dataSource={data?.forms ?? []}
          columns={columns}
          pagination={false}
          locale={{
            emptyText: <Empty description={projectId ? '请选择结构部位' : '请选择工程'} />,
          }}
        />
      </SectionCard>

      <Drawer
        open={Boolean(editing)}
        width={720}
        title={editing ? `${editing.code} · ${editing.name}` : ''}
        onClose={() => setEditingCode('')}
        extra={editing ? (
          <Space>
            <Button icon={<PrinterOutlined />} onClick={() => {
              const values = form.getFieldsValue();
              printForm(editing, values, data?.project.name || '');
            }}>打印</Button>
            <Button type="primary" loading={save.isPending}
              onClick={() => form.validateFields().then((values) => save.mutate(values))}>
              保存
            </Button>
          </Space>
        ) : null}
      >
        {editing ? (
          <>
            <Paragraph type="secondary">
              工程名、施工单位、监理单位、部位、日期来自工程数据字典；生成字段来自上游表，可覆盖。
            </Paragraph>
            <Form form={form} layout="vertical" requiredMark="optional">
              {sections.map((section) => (
                <Card key={section.title} size="small" title={section.title}
                  style={{ marginBottom: 12 }}>
                  {section.fields.map((field) => {
                    const locked = Boolean(data?.dictionary[field.key]);
                    const origin = editing.instance?.origins?.[field.key];
                    const extra = locked
                      ? '来自工程数据字典（只读）'
                      : origin
                        ? `来自 ${origin.source_name}${origin.overridden ? ' · 已修改，不再自动覆盖' : ''}`
                        : undefined;
                    return (
                      <Form.Item key={field.key} name={field.key} label={field.label}
                        extra={extra}
                        rules={field.required ? [{ required: true, message: `请填写${field.label}` }] : []}>
                        <Input placeholder={field.label} disabled={locked} />
                      </Form.Item>
                    );
                  })}
                </Card>
              ))}
            </Form>
          </>
        ) : null}
      </Drawer>
    </div>
  );
}
