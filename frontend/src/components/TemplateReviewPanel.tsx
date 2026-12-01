import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Card, Empty, Form, Input, Modal, Select, Space, Table, Tag, Typography, message,
} from 'antd';
import { reviewsApi, templatesApi } from '../api/templates';
import { getErrorMessage } from '../api/client';
import { useAuthStore } from '../store/auth';
import { formatDate } from '../utils/format';
import type { TemplateReview, TemplateVersion } from '../types/api';

const { Text, Title } = Typography;

const REVIEW_STATES: Record<string, { text: string; color: string }> = {
  submitted: { text: '已提交', color: 'blue' },
  reviewing: { text: '会签中', color: 'processing' },
  approved: { text: '已批准', color: 'green' },
  returned: { text: '已退回', color: 'orange' },
  rejected: { text: '已拒绝', color: 'red' },
  withdrawn: { text: '已撤回', color: 'default' },
  cancelled: { text: '已失效', color: 'default' },
  none: { text: '未提交', color: 'default' },
};

export function TemplateReviewPanel({
  templateId,
  versions,
  reviewState,
}: {
  templateId: string;
  versions: TemplateVersion[];
  reviewState?: string;
}) {
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  const [submitOpen, setSubmitOpen] = useState(false);
  const [decision, setDecision] = useState<{ review: TemplateReview; action: 'approve' | 'return' | 'reject' } | null>(null);
  const [submitForm] = Form.useForm<{
    version_id: string;
    reviewer_ids: string[];
    mode: 'single' | 'parallel' | 'sequential';
    required_approvals: number;
    due_hours?: number;
  }>();
  const [decisionForm] = Form.useForm<{ comment: string }>();

  const reviews = useQuery({
    queryKey: ['template-reviews', templateId],
    queryFn: () => templatesApi.reviews(templateId),
  });
  const users = useQuery({
    queryKey: ['review-users'],
    queryFn: () => reviewsApi.users(''),
  });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['template-reviews', templateId] });
    queryClient.invalidateQueries({ queryKey: ['template', templateId] });
    queryClient.invalidateQueries({ queryKey: ['review-tasks'] });
  };

  const submit = useMutation({
    mutationFn: async () => {
      const values = await submitForm.validateFields();
      return templatesApi.submitReview(templateId, values);
    },
    onSuccess: () => { message.success('已提交审核'); setSubmitOpen(false); refresh(); },
    onError: (error) => message.error(getErrorMessage(error)),
  });
  const decide = useMutation({
    mutationFn: async () => {
      if (!decision) throw new Error('未选择审核');
      const values = await decisionForm.validateFields();
      return reviewsApi.decide(decision.review.id, decision.action, values.comment || '');
    },
    onSuccess: () => { message.success('审核已处理'); setDecision(null); refresh(); },
    onError: (error) => message.error(getErrorMessage(error)),
  });
  const withdraw = useMutation({
    mutationFn: (review: TemplateReview) => reviewsApi.withdraw(review.id, '提交人撤回'),
    onSuccess: () => { message.success('已撤回'); refresh(); },
    onError: (error) => message.error(getErrorMessage(error)),
  });
  const cancel = useMutation({
    mutationFn: (review: TemplateReview) => reviewsApi.cancel(review.id, '管理员取消'),
    onSuccess: () => { message.success('已取消'); refresh(); },
    onError: (error) => message.error(getErrorMessage(error)),
  });

  const draftVersions = versions.filter((v) => v.status !== 'published' && v.status !== 'active');
  const state = REVIEW_STATES[reviewState || 'none'] || REVIEW_STATES.none;
  const isAdmin = user?.role === 'system_admin';

  return (
    <Card
      style={{ marginTop: 16 }}
      title={<Title level={5} style={{ margin: 0 }}>审核会签</Title>}
      extra={
        <Space>
          <Tag color={state.color}>审核状态：{state.text}</Tag>
          <Button
            size="small"
            type="primary"
            disabled={!draftVersions.length || ['submitted', 'reviewing', 'approved'].includes(reviewState || '')}
            onClick={() => {
              submitForm.resetFields();
              submitForm.setFieldsValue({
                version_id: draftVersions[0]?.id,
                mode: 'parallel',
                required_approvals: 1,
                reviewer_ids: [],
              });
              setSubmitOpen(true);
            }}
          >
            提交审核
          </Button>
        </Space>
      }
    >
      {!reviews.data?.length ? (
        <Empty description="暂无审核记录" />
      ) : (
        <Table<TemplateReview>
          rowKey="id"
          size="small"
          pagination={false}
          dataSource={reviews.data}
          expandable={{
            expandedRowRender: (record) => (
              <div style={{ display: 'grid', gap: 8 }}>
                <Space wrap>
                  {record.steps.map((step) => {
                    const reviewer = users.data?.find((item) => item.id === step.reviewer_id);
                    return (
                      <Tag key={step.id} color={step.status === 'approved' ? 'green' : step.status === 'pending' ? 'blue' : 'red'}>
                        {reviewer?.username || step.reviewer_id.slice(0, 8)} · {step.status}
                      </Tag>
                    );
                  })}
                </Space>
                {record.comments.map((comment) => (
                  <Text key={comment.id} type="secondary" style={{ fontSize: 12 }}>
                    {formatDate(comment.created_at, true)} · {comment.action}：{comment.comment || '—'}
                  </Text>
                ))}
                {record.state === 'submitted' || record.state === 'reviewing' ? (
                  <Space>
                    {record.steps.some((step) => step.reviewer_id === user?.id && step.status === 'pending') && (
                      <>
                        <Button size="small" type="primary" onClick={() => { decisionForm.resetFields(); setDecision({ review: record, action: 'approve' }); }}>通过</Button>
                        <Button size="small" onClick={() => { decisionForm.resetFields(); setDecision({ review: record, action: 'return' }); }}>退回</Button>
                        <Button size="small" danger onClick={() => { decisionForm.resetFields(); setDecision({ review: record, action: 'reject' }); }}>拒绝</Button>
                      </>
                    )}
                    {record.submitted_by === user?.id && (
                      <Button size="small" onClick={() => withdraw.mutate(record)} loading={withdraw.isPending}>撤回</Button>
                    )}
                    {isAdmin && (
                      <Button size="small" danger onClick={() => cancel.mutate(record)} loading={cancel.isPending}>取消审批</Button>
                    )}
                  </Space>
                ) : null}
              </div>
            ),
          }}
          columns={[
            { title: '流程', dataIndex: 'version_no', width: 80, render: (value: number) => `#${value}` },
            { title: '版本', key: 'version', width: 100, render: (_, record) => {
              const version = versions.find((item) => item.id === record.template_version_id);
              return version ? `V${version.version}` : record.template_version_id.slice(0, 8);
            } },
            { title: '模式', dataIndex: 'mode', width: 100 },
            { title: '必要审批数', dataIndex: 'required_approvals', width: 110 },
            { title: '状态', dataIndex: 'state', width: 100, render: (value: string) => (
              <Tag color={(REVIEW_STATES[value] || REVIEW_STATES.none).color}>
                {(REVIEW_STATES[value] || REVIEW_STATES.none).text}
              </Tag>
            ) },
            { title: '提交时间', dataIndex: 'submitted_at', width: 170, render: (value: string) => formatDate(value, true) },
            { title: '内容快照', dataIndex: 'content_hash', width: 130, render: (value: string) => <Text code>{value.slice(0, 10)}…</Text> },
          ]}
        />
      )}

      <Modal
        title="提交模板审核"
        open={submitOpen}
        onCancel={() => setSubmitOpen(false)}
        onOk={() => submit.mutate()}
        confirmLoading={submit.isPending}
        destroyOnHidden
        forceRender
      >
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message="提交后模板内容冻结，审批绑定当前版本与内容快照；内容变更会使审批自动失效。" />
        <Form form={submitForm} layout="vertical">
          <Form.Item label="审核版本" name="version_id" rules={[{ required: true }]}>
            <Select options={draftVersions.map((v) => ({ value: v.id, label: `V${v.version}` }))} />
          </Form.Item>
          <Form.Item label="审核人" name="reviewer_ids" rules={[{ required: true, message: '请选择审核人' }]}>
            <Select mode="multiple" showSearch optionFilterProp="label"
              options={(users.data || []).filter((item) => item.id !== user?.id).map((item) => ({
                value: item.id, label: `${item.full_name || item.username}（${item.username}）`,
              }))} />
          </Form.Item>
          <Form.Item label="审核模式" name="mode" rules={[{ required: true }]}>
            <Select options={[
              { value: 'single', label: '单人审核' },
              { value: 'parallel', label: '并行会签' },
              { value: 'sequential', label: '顺序审批' },
            ]} />
          </Form.Item>
          <Form.Item label="必要审批人数" name="required_approvals" rules={[{ required: true }]}>
            <Input type="number" min={1} max={20} />
          </Form.Item>
          <Form.Item label="审核时限（小时，可选）" name="due_hours">
            <Input type="number" min={1} max={720} placeholder="超时自动退回" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={decision?.action === 'approve' ? '审核通过' : decision?.action === 'return' ? '退回修改' : '拒绝审批'}
        open={Boolean(decision)}
        onCancel={() => setDecision(null)}
        onOk={() => decide.mutate()}
        confirmLoading={decide.isPending}
        okButtonProps={{ danger: decision?.action === 'reject' }}
        destroyOnHidden
        forceRender
      >
        <Form form={decisionForm} layout="vertical">
          <Form.Item label="审核意见" name="comment"
            rules={decision?.action === 'approve' ? [] : [{ required: true, message: '退回/拒绝必须填写原因' }]}>
            <Input.TextArea rows={4} maxLength={4000} showCount />
          </Form.Item>
        </Form>
      </Modal>
    </Card>
  );
}
