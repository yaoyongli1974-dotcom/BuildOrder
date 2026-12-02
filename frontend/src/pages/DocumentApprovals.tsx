import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Card, Form, Input, InputNumber, Modal, Select, Space, Table, Tag, Typography,
  message,
} from 'antd';
import { MinusCircleOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { useParams } from 'react-router-dom';
import {
  approvalsApi, type ApprovalRecord, type ApprovalTask, type SignatureRecord, type StepRole,
} from '../api/qualityRecords';
import { documentsApi } from '../api/documents';
import { projectsApi } from '../api/projects';
import { getErrorMessage } from '../api/client';
import {
  EmptyState, ErrorState, LoadingState, PageHeader, SectionCard,
} from '../components';
import { formatDate } from '../utils/format';

const { Text } = Typography;

const CHAIN: Array<{ role: StepRole; label: string }> = [
  { role: 'self_check', label: '编制自检' },
  { role: 'project_review', label: '项目技术负责人' },
  { role: 'supervisor', label: '监理' },
  { role: 'client', label: '建设代表' },
];

const STEP_ROLE_LABEL: Record<string, string> = Object.fromEntries(
  CHAIN.map((item) => [item.role, item.label]),
);

const PROJECT_ROLE_LABEL: Record<string, string> = {
  owner: '项目负责人',
  reviewer: '审核人',
  editor: '编辑者',
  viewer: '只读',
};

const TASK_STATUS_META: Record<string, { label: string; color: string }> = {
  pending: { label: '待处理', color: 'default' },
  in_progress: { label: '处理中', color: 'blue' },
  approved: { label: '已通过', color: 'green' },
  returned: { label: '已退回', color: 'red' },
  cancelled: { label: '已取消', color: 'default' },
};

const WORKFLOW_LABEL: Record<string, string> = {
  draft: '草稿',
  submitted: '已提交',
  reviewing: '审核中',
  returned: '已退回',
  approved: '已通过',
  withdrawn: '已撤回',
};

const DOC_STATUS_META: Record<string, { label: string; color: string }> = {
  draft: { label: '草稿', color: 'default' },
  editing: { label: '编制中', color: 'blue' },
  completed: { label: '已完成', color: 'green' },
  reviewing: { label: '审核中', color: 'gold' },
  approved: { label: '已通过', color: 'green' },
  archived: { label: '已归档', color: 'orange' },
};

const DECISION_META: Record<string, { label: string; color: string }> = {
  approved: { label: '通过', color: 'green' },
  returned: { label: '退回', color: 'red' },
};

interface StepFormValue {
  role?: StepRole;
  assignee_id?: string | null;
}

interface SubmitFormValues {
  steps?: StepFormValue[];
  due_days?: number | null;
  comment?: string;
}

interface SignFormValues {
  signer_name?: string;
  signer_role?: string;
  remark?: string;
}

export default function DocumentApprovalsPage() {
  const { id = '' } = useParams();
  const qc = useQueryClient();

  const [submitOpen, setSubmitOpen] = useState(false);
  const [withdrawOpen, setWithdrawOpen] = useState(false);
  const [signOpen, setSignOpen] = useState(false);
  const [revokeTarget, setRevokeTarget] = useState<SignatureRecord | null>(null);

  const [submitForm] = Form.useForm<SubmitFormValues>();
  const [withdrawForm] = Form.useForm<{ reason?: string }>();
  const [signForm] = Form.useForm<SignFormValues>();
  const [revokeForm] = Form.useForm<{ reason?: string }>();
  const stepValues = Form.useWatch('steps', submitForm) as StepFormValue[] | undefined;

  const detail = useQuery({
    queryKey: ['document', id],
    queryFn: () => documentsApi.get(id),
    enabled: !!id,
  });
  const projectId = detail.data?.document.project_id ?? '';
  const createdBy = detail.data?.document.created_by ?? '';

  const approvals = useQuery({
    queryKey: ['document-approvals', id],
    queryFn: () => approvalsApi.documentApprovals(id),
    enabled: !!id,
  });
  const members = useQuery({
    queryKey: ['members', projectId],
    queryFn: () => projectsApi.listMembers(projectId),
    enabled: !!projectId,
  });

  const memberName = useMemo(() => {
    const map: Record<string, string> = {};
    (members.data || []).forEach((member) => { map[member.user_id] = member.full_name || member.username; });
    return map;
  }, [members.data]);

  const memberOptions = useMemo(
    () => (members.data || []).map((member) => ({
      value: member.user_id,
      label: `${member.full_name || member.username}（${PROJECT_ROLE_LABEL[member.role] || member.role}）`,
    })),
    [members.data],
  );

  const invalidateAll = () => {
    qc.invalidateQueries({ queryKey: ['document-approvals', id] });
    qc.invalidateQueries({ queryKey: ['document', id] });
    qc.invalidateQueries({ queryKey: ['my-approvals'] });
    qc.invalidateQueries({ queryKey: ['project-approval-tasks'] });
  };

  const submit = useMutation({
    mutationFn: (values: SubmitFormValues) => approvalsApi.submit(id, {
      steps: (values.steps || [])
        .filter((step): step is { role: StepRole; assignee_id?: string | null } => Boolean(step.role))
        .map((step) => ({ role: step.role, assignee_id: step.assignee_id || null })),
      due_days: values.due_days ?? null,
      comment: values.comment ?? '',
    }),
    onSuccess: () => {
      message.success('资料已提交审核');
      setSubmitOpen(false);
      submitForm.resetFields();
      invalidateAll();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const withdraw = useMutation({
    mutationFn: (values: { reason?: string }) =>
      approvalsApi.withdraw(id, { reason: values.reason ?? '' }),
    onSuccess: () => {
      message.success('审核已撤回');
      setWithdrawOpen(false);
      withdrawForm.resetFields();
      invalidateAll();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const sign = useMutation({
    mutationFn: (values: SignFormValues) => approvalsApi.sign(id, {
      signer_name: values.signer_name ?? '',
      signer_role: values.signer_role ?? '',
      evidence: values.remark ? { remark: values.remark } : {},
    }),
    onSuccess: () => {
      message.success('业务签认已记录');
      setSignOpen(false);
      signForm.resetFields();
      invalidateAll();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const revoke = useMutation({
    mutationFn: (values: { reason?: string }) =>
      approvalsApi.revokeSignature(revokeTarget!.id, { reason: values.reason ?? '' }),
    onSuccess: () => {
      message.success('签认已作废');
      setRevokeTarget(null);
      revokeForm.resetFields();
      invalidateAll();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const openSubmit = () => {
    submitForm.setFieldsValue({
      steps: CHAIN.map((item) => ({ role: item.role })),
      due_days: null,
      comment: '',
    });
    setSubmitOpen(true);
  };

  const rounds = useMemo(() => {
    const map = new Map<number, ApprovalTask[]>();
    (approvals.data?.tasks || []).forEach((task) => {
      const list = map.get(task.round) || [];
      list.push(task);
      map.set(task.round, list);
    });
    return Array.from(map.entries())
      .sort((a, b) => b[0] - a[0])
      .map(([round, tasks]) => [round, [...tasks].sort((a, b) => a.step_no - b.step_no)] as const);
  }, [approvals.data]);

  const taskMap = useMemo(() => {
    const map: Record<string, ApprovalTask> = {};
    (approvals.data?.tasks || []).forEach((task) => { map[task.id] = task; });
    return map;
  }, [approvals.data]);

  const assigneeOptionsFor = (role?: StepRole) =>
    memberOptions.filter((option) => role === 'self_check' || option.value !== createdBy);

  if (approvals.isLoading) return <LoadingState />;
  if (approvals.isError) {
    return <ErrorState message="审核记录加载失败" onRetry={() => approvals.refetch()} />;
  }

  const data = approvals.data;
  const docTitle = detail.data?.document.title || '';
  const canSubmit = data?.document_status === 'completed';
  const canWithdraw = Boolean(data && ['submitted', 'reviewing'].includes(data.workflow_state));
  const canSign = Boolean(
    data
    && data.document_status === 'approved'
    && data.workflow_state === 'approved'
    && !data.stale_review,
  );

  return (
    <>
      <PageHeader
        title={`审核记录 · ${docTitle || '资料'}`}
        subtitle={(
          <Space size={8} wrap>
            <Tag color={DOC_STATUS_META[data?.document_status || '']?.color}>
              {DOC_STATUS_META[data?.document_status || '']?.label || data?.document_status || '—'}
            </Tag>
            <Tag>{WORKFLOW_LABEL[data?.workflow_state || ''] || data?.workflow_state || '—'}</Tag>
            <Text type="secondary">当前第 {data?.round ?? 0} 轮</Text>
          </Space>
        )}
        backTo={`/documents/${id}/edit`}
        extra={(
          <Space wrap>
            <Button icon={<ReloadOutlined />} onClick={() => { void approvals.refetch(); void detail.refetch(); }}>
              刷新
            </Button>
            <Button type="primary" onClick={openSubmit} disabled={!canSubmit}>提交审核</Button>
            <Button onClick={() => setWithdrawOpen(true)} disabled={!canWithdraw}>撤回</Button>
            <Button onClick={() => setSignOpen(true)} disabled={!canSign}>业务签认</Button>
          </Space>
        )}
      />

      {!canSubmit && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message="提交条件"
          description="只有已完成编制（completed）的资料可以提交审核；审核通过后才能进行业务签认，编制人不能审核或签认自己编制的资料。"
        />
      )}

      {data?.stale_review && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="审核内容已变更"
          description="资料内容在提交审核后发生变化，当前审核已过期。请重新提交审核后再继续处理。"
        />
      )}

      {rounds.length === 0 ? (
        <Card style={{ marginBottom: 12 }}>
          <Text type="secondary">该资料尚未提交过审核。资料完成编制后点击「提交审核」发起审核链。</Text>
        </Card>
      ) : (
        rounds.map(([round, tasks]) => (
          <SectionCard
            key={round}
            title={`第 ${round} 轮审核链`}
            extra={round === data?.round ? <Tag color="blue">当前轮次</Tag> : <Tag>历史轮次</Tag>}
            bodyStyle={{ padding: 0 }}
          >
            <Table<ApprovalTask>
              rowKey="id"
              size="small"
              dataSource={tasks}
              pagination={false}
              columns={[
                { title: '步骤', dataIndex: 'step_no', width: 70, render: (v: number) => `第 ${v} 步` },
                {
                  title: '角色', dataIndex: 'step_role', width: 160,
                  render: (v: string) => <Tag>{STEP_ROLE_LABEL[v] || v}</Tag>,
                },
                {
                  title: '受理人', dataIndex: 'assignee_id', width: 140,
                  render: (v: string | null) => (v ? memberName[v] || '成员' : <Text type="secondary">未指派</Text>),
                },
                {
                  title: '状态', dataIndex: 'status', width: 100,
                  render: (v: string) => (
                    <Tag color={TASK_STATUS_META[v]?.color}>{TASK_STATUS_META[v]?.label || v}</Tag>
                  ),
                },
                {
                  title: '截止', dataIndex: 'due_at', width: 170,
                  render: (v: string | null) => (v ? formatDate(v, true) : '—'),
                },
                {
                  title: '完成时间', dataIndex: 'completed_at', width: 170,
                  render: (v: string | null) => (v ? formatDate(v, true) : '—'),
                },
                {
                  title: '审核意见', dataIndex: 'comment',
                  render: (v: string) => v || <Text type="secondary">—</Text>,
                },
              ]}
            />
          </SectionCard>
        ))
      )}

      <SectionCard
        title={`审核记录（${data?.records.length ?? 0}）`}
        bodyStyle={{ padding: 0 }}
      >
        {(data?.records.length ?? 0) === 0 ? (
          <EmptyState description="暂无审核决策记录。" />
        ) : (
          <Table<ApprovalRecord>
            rowKey="id"
            size="small"
            dataSource={data?.records || []}
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            columns={[
              { title: '轮次', dataIndex: 'round', width: 80, render: (v: number) => `第 ${v} 轮` },
              {
                title: '步骤', dataIndex: 'task_id', width: 200,
                render: (v: string) => {
                  const task = taskMap[v];
                  return task
                    ? `第 ${task.step_no} 步 · ${STEP_ROLE_LABEL[task.step_role] || task.step_role}`
                    : '—';
                },
              },
              {
                title: '结论', dataIndex: 'decision', width: 100,
                render: (v: string) => (
                  <Tag color={DECISION_META[v]?.color}>{DECISION_META[v]?.label || v}</Tag>
                ),
              },
              { title: '审核意见', dataIndex: 'comment', render: (v: string) => v || '—' },
              {
                title: '审核人', dataIndex: 'decided_by', width: 130,
                render: (v: string | null) => (v ? memberName[v] || '成员' : '—'),
              },
              {
                title: '时间', dataIndex: 'decided_at', width: 170,
                render: (v: string | null) => formatDate(v, true),
              },
            ]}
          />
        )}
      </SectionCard>

      <SectionCard
        title={`签认记录（${data?.signatures.length ?? 0}）`}
        bodyStyle={{ padding: 0 }}
      >
        <Alert
          type="warning"
          showIcon
          style={{ margin: 12 }}
          message="业务签认非电子签名"
          description="本签认为业务确认记录，不具电子签名/电子签章法律效力。"
        />
        {(data?.signatures.length ?? 0) === 0 ? (
          <EmptyState description="暂无签认记录。仅审核通过的资料可由编制人以外的人员进行业务签认。" />
        ) : (
          <Table<SignatureRecord>
            rowKey="id"
            size="small"
            dataSource={data?.signatures || []}
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            columns={[
              { title: '签署人', dataIndex: 'signer_name', width: 140, render: (v: string) => v || '—' },
              {
                title: '角色', dataIndex: 'signer_role', width: 120,
                render: (v: string) => <Tag>{PROJECT_ROLE_LABEL[v] || STEP_ROLE_LABEL[v] || v || '—'}</Tag>,
              },
              { title: '签署时间', dataIndex: 'signed_at', width: 170, render: (v: string | null) => formatDate(v, true) },
              {
                title: '方式', dataIndex: 'signature_kind', width: 110,
                render: (v: string) => <Tag>{v === 'business_confirm' ? '业务确认' : v}</Tag>,
              },
              {
                title: '状态', dataIndex: 'revoked_at', width: 100,
                render: (v: string | null) => (v ? <Tag color="red">已作废</Tag> : <Tag color="green">有效</Tag>),
              },
              {
                title: '作废原因', dataIndex: 'revoke_reason',
                render: (v: string) => v || '—',
              },
              {
                title: '操作', width: 90,
                render: (_, record) => (record.revoked_at ? '—' : (
                  <Button size="small" type="link" danger onClick={() => {
                    revokeForm.resetFields();
                    setRevokeTarget(record);
                  }}>作废</Button>
                )),
              },
            ]}
          />
        )}
      </SectionCard>

      <Modal
        title="提交资料审核"
        open={submitOpen}
        onCancel={() => { setSubmitOpen(false); submitForm.resetFields(); }}
        onOk={() => submitForm.submit()}
        confirmLoading={submit.isPending}
        width={720}
        forceRender
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message="审核链按顺序流转"
          description="每轮按步骤顺序审核；任一步退回后本轮后续步骤作废，修改并重新完成编制后可再次提交（轮次加 1）。"
        />
        <Form form={submitForm} layout="vertical" onFinish={(values) => submit.mutate(values)}>
          <Form.List name="steps">
            {(fields, { add, remove }) => (
              <>
                {fields.map(({ key, name, ...restField }) => {
                  const role = stepValues?.[name]?.role;
                  return (
                    <Space key={key} align="baseline" style={{ display: 'flex', width: '100%' }}>
                      <Form.Item
                        {...restField}
                        name={[name, 'role']}
                        rules={[{ required: true, message: '请选择审核角色' }]}
                        style={{ flex: 1, marginBottom: 8 }}
                      >
                        <Select
                          placeholder="审核角色"
                          options={CHAIN.map((item) => ({ value: item.role, label: item.label }))}
                        />
                      </Form.Item>
                      <Form.Item {...restField} name={[name, 'assignee_id']} style={{ flex: 1, marginBottom: 8 }}>
                        <Select
                          allowClear
                          showSearch
                          optionFilterProp="label"
                          placeholder={role === 'self_check' ? '留空=编制人' : '指派成员（可留空）'}
                          options={assigneeOptionsFor(role)}
                        />
                      </Form.Item>
                      <Button
                        type="text"
                        danger
                        icon={<MinusCircleOutlined />}
                        disabled={fields.length <= 1}
                        onClick={() => remove(name)}
                      />
                    </Space>
                  );
                })}
                {fields.length < CHAIN.length && (
                  <Button
                    type="dashed"
                    block
                    icon={<PlusOutlined />}
                    onClick={() => add({ role: undefined })}
                    style={{ marginBottom: 12 }}
                  >
                    添加审核步骤
                  </Button>
                )}
              </>
            )}
          </Form.List>
          <Form.Item name="due_days" label="审核时限（天，可留空）">
            <InputNumber min={0} max={90} style={{ width: 180 }} placeholder="例如 7" />
          </Form.Item>
          <Form.Item name="comment" label="提交说明">
            <Input.TextArea rows={3} maxLength={2000} showCount />
          </Form.Item>
          <Text type="secondary">编制人不能作为其他步骤的审核人；自检步骤留空时默认由编制人处理。</Text>
        </Form>
      </Modal>

      <Modal
        title="撤回审核"
        open={withdrawOpen}
        onCancel={() => { setWithdrawOpen(false); withdrawForm.resetFields(); }}
        onOk={() => withdrawForm.submit()}
        confirmLoading={withdraw.isPending}
        forceRender
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="已有步骤通过审核时不能撤回"
          description="如已有审核步骤通过，请通过退回流程处理。撤回后资料恢复为已完成编制状态。"
        />
        <Form form={withdrawForm} layout="vertical" onFinish={(values) => withdraw.mutate(values)}>
          <Form.Item name="reason" label="撤回原因">
            <Input.TextArea rows={3} maxLength={500} showCount />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="业务签认"
        open={signOpen}
        onCancel={() => { setSignOpen(false); signForm.resetFields(); }}
        onOk={() => signForm.submit()}
        confirmLoading={sign.isPending}
        forceRender
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="本签认为业务确认记录，不具电子签名/电子签章法律效力"
          description="签认仅用于记录项目内部业务确认；不能替代手写签名、电子签章或法定验收程序。请确认资料已审核通过且非本人编制。"
        />
        <Form form={signForm} layout="vertical" onFinish={(values) => sign.mutate(values)}>
          <Form.Item name="signer_name" label="签署人姓名">
            <Input placeholder="留空=当前用户姓名" maxLength={128} />
          </Form.Item>
          <Form.Item name="signer_role" label="签署角色">
            <Select
              allowClear
              placeholder="留空=当前项目成员角色"
              options={Object.entries(PROJECT_ROLE_LABEL).map(([value, label]) => ({ value, label }))}
            />
          </Form.Item>
          <Form.Item name="remark" label="签认说明">
            <Input.TextArea rows={3} maxLength={1000} showCount />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="作废签认"
        open={!!revokeTarget}
        onCancel={() => { setRevokeTarget(null); revokeForm.resetFields(); }}
        onOk={() => revokeForm.submit()}
        confirmLoading={revoke.isPending}
        okButtonProps={{ danger: true }}
        forceRender
      >
        {revokeTarget && (
          <Text type="secondary" style={{ display: 'block', marginBottom: 12 }}>
            将作废 {revokeTarget.signer_name || '该成员'} 于 {formatDate(revokeTarget.signed_at, true)} 的业务签认记录。
          </Text>
        )}
        <Form form={revokeForm} layout="vertical" onFinish={(values) => revoke.mutate(values)}>
          <Form.Item name="reason" label="作废原因">
            <Input.TextArea rows={3} maxLength={500} showCount />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
