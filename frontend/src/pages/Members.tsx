import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Form, Input, Modal, Popconfirm, Select, Table, Typography, message } from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { useParams } from 'react-router-dom';
import { projectsApi } from '../api/projects';
import { getErrorMessage } from '../api/client';
import { ErrorState, LoadingState, PageHeader, ProjectTabs } from '../components';
import type { Member } from '../types/api';

const { Text } = Typography;

const ROLE_OPTIONS = [
  { value: 'owner', label: '负责人（可管理项目、成员和归档）' },
  { value: 'editor', label: '编辑者（可创建和编辑资料）' },
  { value: 'reviewer', label: '审核者（可查看与审核资料）' },
  { value: 'viewer', label: '只读（仅查看项目与资料）' },
];

export function MembersPage() {
  const { id = '' } = useParams();
  const queryClient = useQueryClient();
  const [addOpen, setAddOpen] = useState(false);
  const [form] = Form.useForm<{ user_id: string; role: Member['role'] }>();

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['members', id],
    queryFn: () => projectsApi.listMembers(id),
  });

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['members', id] });
  const add = useMutation({
    mutationFn: (values: { user_id: string; role: Member['role'] }) =>
      projectsApi.addMember(id, values.user_id.trim(), values.role),
    onSuccess: () => { message.success('成员已添加'); invalidate(); setAddOpen(false); form.resetFields(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const changeRole = useMutation({
    mutationFn: ({ memberId, role }: { memberId: string; role: Member['role'] }) =>
      projectsApi.updateMember(id, memberId, role),
    onSuccess: () => { message.success('成员角色已更新'); invalidate(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (memberId: string) => projectsApi.removeMember(id, memberId),
    onSuccess: () => { message.success('成员已移除'); invalidate(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  return (
    <>
      <PageHeader
        title="项目成员与权限"
        subtitle="为项目添加成员并分配角色，所有变更均记录在操作审计中"
        backTo={`/projects/${id}`}
        extra={<Button type="primary" icon={<PlusOutlined />} onClick={() => setAddOpen(true)}>添加成员</Button>}
      />
      <ProjectTabs active="members" />
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="权限说明"
        description="负责人：可编辑项目、管理成员、归档与删除；编辑者：可创建和编辑资料；审核者：可查看与审核；只读：仅查看与导出。服务端统一校验，导出权限可在成员权限中单独撤销。"
      />
      {isLoading ? (
        <LoadingState />
      ) : isError ? (
        <ErrorState message="成员列表加载失败" onRetry={() => refetch()} />
      ) : (
        <Table<Member>
          rowKey="id"
          dataSource={data || []}
          pagination={false}
          columns={[
            { title: '姓名', dataIndex: 'full_name', render: (v: string) => v || '—' },
            { title: '用户名', dataIndex: 'username' },
            { title: '邮箱', dataIndex: 'email', render: (v: string) => v || '—' },
            { title: '用户 ID', dataIndex: 'user_id', render: (v: string) => <Text type="secondary" copyable style={{ fontSize: 12 }}>{v}</Text> },
            {
              title: '项目角色',
              dataIndex: 'role',
              width: 220,
              render: (role: Member['role'], record) => (
                <Select
                  size="small"
                  value={role}
                  style={{ width: 190 }}
                  onChange={(value: Member['role']) => changeRole.mutate({ memberId: record.id, role: value })}
                  options={ROLE_OPTIONS}
                />
              ),
            },
            {
              title: '操作',
              key: 'actions',
              width: 120,
              render: (_, record) => (
                <Popconfirm
                  title="移除成员"
                  description={`确认将「${record.full_name || record.username}」移出项目？`}
                  onConfirm={() => remove.mutate(record.id)}
                >
                  <Button type="link" size="small" danger icon={<DeleteOutlined />}>移除</Button>
                </Popconfirm>
              ),
            },
          ]}
          locale={{ emptyText: '暂无成员' }}
        />
      )}

      <Modal
        title="添加项目成员"
        open={addOpen}
        onCancel={() => { setAddOpen(false); form.resetFields(); }}
        onOk={() => form.validateFields().then((values) => add.mutate(values))}
        confirmLoading={add.isPending}
        destroyOnHidden
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message="请输入已注册用户的 ID"
          description="用户可在「用户设置」页面复制自己的用户 ID 并发送给项目负责人。"
        />
        <Form form={form} layout="vertical" requiredMark={false}>
          <Form.Item label="用户 ID" name="user_id" rules={[{ required: true, message: '请输入用户 ID' }]}>
            <Input placeholder="粘贴对方的用户 ID" />
          </Form.Item>
          <Form.Item label="项目角色" name="role" initialValue="viewer" rules={[{ required: true }]}>
            <Select options={ROLE_OPTIONS} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
