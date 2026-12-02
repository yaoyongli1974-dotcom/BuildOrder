import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Button, Card, Form, Input, Modal, Radio, Space, Table, Tag, Typography, message,
} from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import dayjs from 'dayjs';
import {
  approvalsApi, type ApprovalDecision, type ApprovalTaskDetail,
} from '../api/qualityRecords';
import { getErrorMessage } from '../api/client';
import { ErrorState, LoadingState, PageHeader } from '../components';
import { formatDate } from '../utils/format';

const { Text } = Typography;

const STEP_ROLE_LABEL: Record<string, string> = {
  self_check: '编制自检',
  project_review: '项目技术负责人',
  supervisor: '监理',
  client: '建设代表',
};

const TASK_STATUS_META: Record<string, { label: string; color: string }> = {
  pending: { label: '待处理', color: 'default' },
  in_progress: { label: '处理中', color: 'blue' },
  approved: { label: '已通过', color: 'green' },
  returned: { label: '已退回', color: 'red' },
  cancelled: { label: '已取消', color: 'default' },
};

interface DecideFormValues {
  decision: ApprovalDecision;
  comment?: string;
}

export default function ApprovalsPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [target, setTarget] = useState<ApprovalTaskDetail | null>(null);
  const [form] = Form.useForm<DecideFormValues>();

  const tasks = useQuery({
    queryKey: ['my-approvals'],
    queryFn: () => approvalsApi.myApprovals(),
  });

  const decide = useMutation({
    mutationFn: (values: DecideFormValues) =>
      approvalsApi.decide(target!.id, {
        decision: values.decision,
        comment: values.comment ?? '',
      }),
    onSuccess: () => {
      message.success('审核已处理');
      setTarget(null);
      form.resetFields();
      qc.invalidateQueries({ queryKey: ['my-approvals'] });
      qc.invalidateQueries({ queryKey: ['document-approvals'] });
      qc.invalidateQueries({ queryKey: ['project-approval-tasks'] });
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const openDecide = (task: ApprovalTaskDetail) => {
    setTarget(task);
    form.setFieldsValue({ decision: 'approved', comment: '' });
  };

  if (tasks.isLoading) return <LoadingState />;
  if (tasks.isError) {
    return <ErrorState message="审核待办加载失败" onRetry={() => tasks.refetch()} />;
  }

  const rows = tasks.data || [];
  const overdueCount = rows.filter((task) => task.due_at && dayjs(task.due_at).isBefore(dayjs())).length;

  return (
    <>
      <PageHeader
        title="资料审核待办"
        subtitle="按审核链顺序处理分配给自己的资料审核任务；退回必须说明原因。"
        extra={<Button icon={<ReloadOutlined />} onClick={() => tasks.refetch()}>刷新</Button>}
      />
      <Card>
        <Space style={{ marginBottom: 12 }}>
          <Text strong>待我审核 {rows.length} 项</Text>
          {overdueCount > 0 && <Tag color="red">已逾期 {overdueCount} 项</Tag>}
          <Text type="secondary">仅显示状态为待处理/处理中、且自己仍有项目权限的任务。</Text>
        </Space>
        <Table<ApprovalTaskDetail>
          rowKey="id"
          size="small"
          dataSource={rows}
          pagination={{ pageSize: 20, hideOnSinglePage: true }}
          columns={[
            { title: '项目', dataIndex: 'project_name', width: 160, render: (v: string) => v || '—' },
            {
              title: '资料', dataIndex: 'document_title', ellipsis: true,
              render: (v: string, record) => (
                <Button
                  type="link"
                  style={{ padding: 0 }}
                  onClick={() => navigate(`/documents/${record.document_id}/approvals`)}
                >
                  {v || '（资料已删除）'}
                </Button>
              ),
            },
            { title: '轮次', dataIndex: 'round', width: 70, render: (v: number) => `第 ${v} 轮` },
            {
              title: '步骤角色', dataIndex: 'step_role', width: 150,
              render: (v: string, record) => (
                <Space size={4}>
                  <Text type="secondary">{record.step_no}.</Text>
                  <Tag>{STEP_ROLE_LABEL[v] || v}</Tag>
                </Space>
              ),
            },
            {
              title: '状态', dataIndex: 'status', width: 100,
              render: (v: string) => (
                <Tag color={TASK_STATUS_META[v]?.color}>{TASK_STATUS_META[v]?.label || v}</Tag>
              ),
            },
            {
              title: '截止', dataIndex: 'due_at', width: 190,
              render: (v: string | null) => {
                if (!v) return <Text type="secondary">未设置</Text>;
                const overdue = dayjs(v).isBefore(dayjs());
                return (
                  <Space size={4}>
                    <span>{formatDate(v, true)}</span>
                    {overdue && <Tag color="red">逾期</Tag>}
                  </Space>
                );
              },
            },
            {
              title: '操作', width: 100,
              render: (_, record) => (
                <Button size="small" type="primary" onClick={() => openDecide(record)}>处理</Button>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title="处理审核任务"
        open={!!target}
        onCancel={() => { setTarget(null); form.resetFields(); }}
        onOk={() => form.submit()}
        confirmLoading={decide.isPending}
        forceRender
      >
        {target && (
          <Space direction="vertical" size={4} style={{ width: '100%', marginBottom: 12 }}>
            <Text strong>{target.document_title || '（资料已删除）'}</Text>
            <Text type="secondary">
              {target.project_name} · 第 {target.round} 轮 · 第 {target.step_no} 步
              {' · '}{STEP_ROLE_LABEL[target.step_role] || target.step_role}
            </Text>
          </Space>
        )}
        <Form form={form} layout="vertical" onFinish={(values) => decide.mutate(values)}>
          <Form.Item name="decision" label="审核结论" rules={[{ required: true, message: '请选择审核结论' }]}>
            <Radio.Group>
              <Radio.Button value="approved">通过</Radio.Button>
              <Radio.Button value="returned">退回</Radio.Button>
            </Radio.Group>
          </Form.Item>
          <Form.Item
            name="comment"
            label="审核意见"
            dependencies={['decision']}
            rules={[
              ({ getFieldValue }) => ({
                validator(_, value: string) {
                  if (getFieldValue('decision') === 'returned' && !value?.trim()) {
                    return Promise.reject(new Error('退回必须填写审核意见'));
                  }
                  return Promise.resolve();
                },
              }),
            ]}
          >
            <Input.TextArea rows={4} maxLength={2000} showCount placeholder="通过可留空；退回请说明需修改的内容" />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
