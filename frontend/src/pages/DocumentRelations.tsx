import { useMemo, useState } from 'react'
import { Button, Form, Modal, Popconfirm, Select, Space, Switch, Table, Tag, message } from 'antd'
import { ArrowLeftOutlined, DeleteOutlined, LinkOutlined, PlusOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import {
  EmptyState, ErrorState, LoadingState, PageHeader,
} from '../components'
import { documentsApi } from '../api/documents'
import { getErrorMessage } from '../api/client'
import {
  relationsApi, type DocumentRelationRecord, type RelationCode,
} from '../api/relations'

const CODE_META: Array<{ value: RelationCode; label: string; hint: string }> = [
  { value: 'basis', label: '编制依据', hint: 'A 是 B 的编制依据（标准条文/图纸会审 → 检验批）' },
  { value: 'supports', label: '支撑结论', hint: 'A 支撑 B 的结论（试验报告 → 检验批）' },
  { value: 'summarizes', label: '汇总', hint: 'A 汇总 B（分部验收 → 检验批）' },
  { value: 'attachment', label: '附件', hint: 'A 是 B 的附件（合格证 → 材料报验）' },
  { value: 'prerequisite', label: '前置', hint: 'A 必须先于 B 完成（隐蔽验收 → 下道工序）' },
  { value: 'corrects', label: '更正', hint: 'A 更正 B（整改后 → 被整改资料）' },
  { value: 'copy', label: '复制', hint: '由复制产生的关系（兼容旧数据）' },
]

const CODE_LABEL = Object.fromEntries(CODE_META.map((m) => [m.value, m.label])) as Record<string, string>

function StatusTag({ status }: { status: string }) {
  const map: Record<string, { color: string; text: string }> = {
    draft: { color: 'default', text: '待编制' },
    editing: { color: 'blue', text: '编制中' },
    completed: { color: 'green', text: '已完成' },
    archived: { color: 'orange', text: '已归档' },
  }
  const meta = map[status] ?? { color: 'default', text: status }
  return <Tag color={meta.color}>{meta.text}</Tag>
}

export default function DocumentRelationsPage() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [form] = Form.useForm()

  const detailQuery = useQuery({
    queryKey: ['document', id],
    queryFn: () => documentsApi.get(id),
  })
  const projectId = detailQuery.data?.document?.project_id ?? ''

  const relationsQuery = useQuery({
    queryKey: ['document-relations', id],
    queryFn: () => relationsApi.list(id),
    enabled: Boolean(id),
  })

  const candidatesQuery = useQuery({
    queryKey: ['documents-for-relation', projectId],
    queryFn: () => documentsApi.list(projectId, { page_size: 200 }),
    enabled: Boolean(projectId),
  })

  const createMutation = useMutation({
    mutationFn: (values: { target_id: string; relation_code: RelationCode; required: boolean; note?: string }) =>
      relationsApi.create(id, {
        target_id: values.target_id,
        relation_code: values.relation_code,
        required: values.required,
        meta: values.note ? { note: values.note } : {},
      }),
    onSuccess: () => {
      message.success('关联已建立')
      setOpen(false)
      form.resetFields()
      void qc.invalidateQueries({ queryKey: ['document-relations', id] })
    },
    onError: (e) => message.error(getErrorMessage(e)),
  })

  const removeMutation = useMutation({
    mutationFn: (relationId: string) => relationsApi.remove(id, relationId),
    onSuccess: () => {
      message.success('关联已解除')
      void qc.invalidateQueries({ queryKey: ['document-relations', id] })
    },
    onError: (e) => message.error(getErrorMessage(e)),
  })

  const options = useMemo(() => {
    const items = candidatesQuery.data?.items ?? []
    return items
      .filter((d) => d.id !== id)
      .map((d) => ({ value: d.id, label: d.title, status: d.status }))
  }, [candidatesQuery.data, id])

  if (detailQuery.isLoading) return <LoadingState />
  if (detailQuery.isError) {
    return <ErrorState message="资料加载失败" onRetry={() => void detailQuery.refetch()} />
  }

  const outgoing = relationsQuery.data?.outgoing ?? []
  const incoming = relationsQuery.data?.incoming ?? []

  const columns = (direction: 'outgoing' | 'incoming') => [
    {
      title: '关联类型',
      dataIndex: 'relation_code',
      width: 120,
      render: (code: string) => <Tag color="blue">{CODE_LABEL[code] ?? code}</Tag>,
    },
    {
      title: direction === 'outgoing' ? '关联资料' : '来源资料',
      dataIndex: 'document',
      render: (doc: DocumentRelationRecord['document']) =>
        doc ? (
          <Button type="link" style={{ padding: 0 }} onClick={() => navigate(`/documents/${doc.id}/edit`)}>
            {doc.title}
          </Button>
        ) : (
          <span style={{ color: '#999' }}>（资料不存在）</span>
        ),
    },
    {
      title: '状态',
      dataIndex: 'document',
      width: 100,
      render: (doc: DocumentRelationRecord['document']) => (doc ? <StatusTag status={doc.status} /> : '—'),
    },
    {
      title: '必填',
      dataIndex: 'required',
      width: 80,
      render: (v: boolean) => (v ? <Tag color="red">必填</Tag> : <Tag>可选</Tag>),
    },
    {
      title: '操作',
      width: 100,
      render: (_: unknown, row: DocumentRelationRecord) =>
        direction === 'outgoing' ? (
          <Popconfirm
            title="解除该关联？"
            description={row.required ? '必填关联解除后，相关完整性检查会重新提示缺项。' : undefined}
            onConfirm={() => removeMutation.mutate(row.id)}
          >
            <Button size="small" danger icon={<DeleteOutlined />}>解除</Button>
          </Popconfirm>
        ) : (
          '—'
        ),
    },
  ]

  return (
    <div>
      <PageHeader
        title={`关联资料 · ${detailQuery.data?.document?.title ?? ''}`}
        subtitle="资料之间的业务关系：依据、支撑、汇总、附件、前置、更正。必填关联缺失会阻断归档并计入完整性检查。"
        extra={
          <Space>
            <Button icon={<ArrowLeftOutlined />} onClick={() => navigate(`/documents/${id}/edit`)}>返回编辑</Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setOpen(true)}>建立关联</Button>
          </Space>
        }
      />

      {relationsQuery.isLoading ? (
        <LoadingState />
      ) : relationsQuery.isError ? (
        <ErrorState message="关联加载失败" onRetry={() => void relationsQuery.refetch()} />
      ) : (
        <Space direction="vertical" size="large" style={{ width: '100%' }}>
          <div>
            <h4><LinkOutlined /> 本资料指向（{outgoing.length}）</h4>
            {outgoing.length === 0 ? (
              <EmptyState description="尚未建立任何关联。检验批通常需要关联材料报验、试验报告或隐蔽验收记录。" />
            ) : (
              <Table
                rowKey="id"
                size="small"
                pagination={false}
                dataSource={outgoing}
                columns={columns('outgoing') as never}
              />
            )}
          </div>

          <div>
            <h4>其他资料指向本资料（{incoming.length}）</h4>
            {incoming.length === 0 ? (
              <EmptyState description="暂无其他资料引用本资料。" />
            ) : (
              <Table
                rowKey="id"
                size="small"
                pagination={false}
                dataSource={incoming}
                columns={columns('incoming') as never}
              />
            )}
          </div>
        </Space>
      )}

      <Modal
        title="建立资料关联"
        open={open}
        onCancel={() => setOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={createMutation.isPending}
        destroyOnClose
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{ relation_code: 'supports', required: false }}
          onFinish={(values) => createMutation.mutate(values)}
        >
          <Form.Item name="target_id" label="目标资料" rules={[{ required: true, message: '请选择目标资料' }]}>
            <Select
              showSearch
              optionFilterProp="label"
              placeholder="搜索本项目资料"
              options={options}
              loading={candidatesQuery.isLoading}
            />
          </Form.Item>
          <Form.Item name="relation_code" label="关联类型" rules={[{ required: true }]}>
            <Select
              options={CODE_META.map((m) => ({ value: m.value, label: m.label }))}
              optionRender={(option) => (
                <div>
                  <div>{option.label}</div>
                  <div style={{ fontSize: 12, color: '#888' }}>
                    {CODE_META.find((m) => m.value === option.value)?.hint}
                  </div>
                </div>
              )}
            />
          </Form.Item>
          <Form.Item
            name="required"
            label="必填关联"
            valuePropName="checked"
            extra="必填关联缺失会在完整性检查中报错，并阻止删除被引用资料。"
          >
            <Switch />
          </Form.Item>
          <Form.Item name="note" label="备注（可选）">
            <Select mode="tags" open={false} placeholder="输入后回车，例如：依据 GB 50300 第 5.0.4 条" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}
