import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Card, Form, Input, Modal, Space, Table, Tabs, Tag, Typography, message } from 'antd';
import { useNavigate } from 'react-router-dom';
import { reviewsApi } from '../api/templates';
import { getErrorMessage } from '../api/client';
import { ErrorState, LoadingState, PageHeader } from '../components';
import { formatDate } from '../utils/format';
import type { ReviewTask } from '../types/api';

const { Text } = Typography;

export function ReviewTasksPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [scope, setScope] = useState<'pending' | 'done'>('pending');
  const [decision, setDecision] = useState<{ task: ReviewTask; action: 'approve' | 'return' | 'reject' } | null>(null);
  const [form] = Form.useForm<{ comment: string }>();

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['review-tasks', scope],
    queryFn: () => reviewsApi.tasks(scope),
  });
  const decide = useMutation({
    mutationFn: async () => {
      if (!decision) throw new Error('未选择任务');
      const values = await form.validateFields();
      return reviewsApi.decide(decision.task.review_id, decision.action, values.comment || '');
    },
    onSuccess: () => {
      message.success('审核已处理');
      setDecision(null);
      queryClient.invalidateQueries({ queryKey: ['review-tasks'] });
      queryClient.invalidateQueries({ queryKey: ['template-reviews'] });
    },
    onError: (error) => message.error(getErrorMessage(error)),
  });

  return (
    <>
      <PageHeader
        title="审核待办"
        subtitle="模板会签任务：支持通过、退回、拒绝；审批操作全部记录审计"
      />
      <Card>
        <Tabs
          activeKey={scope}
          onChange={(key) => setScope(key as 'pending' | 'done')}
          items={[
            { key: 'pending', label: '我的待办' },
            { key: 'done', label: '我的已办' },
          ]}
        />
        {isLoading ? <LoadingState /> : isError ? (
          <ErrorState message="审核任务加载失败" onRetry={() => refetch()} />
        ) : (
          <Table<ReviewTask>
            rowKey="step_id"
            dataSource={data || []}
            pagination={{ pageSize: 20 }}
            columns={[
              { title: '模板', key: 'template', render: (_, record) => (
                <Button type="link" style={{ padding: 0 }} onClick={() => navigate(`/templates/${record.template_id}`)}>
                  {record.template_name}
                </Button>
              ) },
              { title: '编码', dataIndex: 'template_code', width: 140 },
              { title: '模式', dataIndex: 'mode', width: 100 },
              { title: '必要审批', dataIndex: 'required_approvals', width: 100 },
              { title: '状态', key: 'state', width: 110, render: (_, record) => (
                <Tag color={record.step_status === 'approved' ? 'green' : record.step_status === 'pending' ? 'blue' : 'red'}>
                  {record.step_status === 'pending' ? '待处理' : record.step_status}
                </Tag>
              ) },
              { title: '提交时间', dataIndex: 'submitted_at', width: 170, render: (value: string) => formatDate(value, true) },
              { title: '时限', dataIndex: 'due_at', width: 170, render: (value?: string | null) => value ? formatDate(value, true) : <Text type="secondary">未设置</Text> },
              {
                title: '操作',
                key: 'actions',
                width: 240,
                render: (_, record) => record.step_status === 'pending' ? (
                  <Space>
                    <Button size="small" type="primary" onClick={() => { form.resetFields(); setDecision({ task: record, action: 'approve' }); }}>通过</Button>
                    <Button size="small" onClick={() => { form.resetFields(); setDecision({ task: record, action: 'return' }); }}>退回</Button>
                    <Button size="small" danger onClick={() => { form.resetFields(); setDecision({ task: record, action: 'reject' }); }}>拒绝</Button>
                  </Space>
                ) : <Text type="secondary">已处理</Text>,
              },
            ]}
          />
        )}
      </Card>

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
        <Form form={form} layout="vertical">
          <Form.Item label="审核意见" name="comment"
            rules={decision?.action === 'approve' ? [] : [{ required: true, message: '退回/拒绝必须填写原因' }]}>
            <Input.TextArea rows={4} maxLength={4000} showCount />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
