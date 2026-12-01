import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Card, Descriptions, Form, Input, InputNumber, Modal, Select, Space, Table, Tag, Typography, message,
} from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { organizationsApi } from '../api/organizations';
import { reviewsApi } from '../api/templates';
import { getErrorMessage } from '../api/client';
import { useAuthStore } from '../store/auth';
import { ErrorState, LoadingState, PageHeader } from '../components';
import { formatDate } from '../utils/format';
import type { Organization, OrganizationMember } from '../types/api';

const { Text } = Typography;

export function OrganizationsPage() {
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'system_admin';
  const [orgOpen, setOrgOpen] = useState(false);
  const [memberOpen, setMemberOpen] = useState(false);
  const [quotaOpen, setQuotaOpen] = useState(false);
  const [selected, setSelected] = useState<Organization | null>(null);
  const [orgForm] = Form.useForm<{ name: string; code: string; plan: string }>();
  const [memberForm] = Form.useForm<{ user_id: string; role: string; direct: boolean }>();
  const [quotaForm] = Form.useForm<Record<string, number | string | boolean>>();

  const orgs = useQuery({ queryKey: ['organizations'], queryFn: () => organizationsApi.list() });
  const members = useQuery({
    queryKey: ['organization-members', selected?.id],
    queryFn: () => organizationsApi.members(selected!.id),
    enabled: Boolean(selected),
  });
  const quota = useQuery({
    queryKey: ['organization-quota', selected?.id],
    queryFn: () => organizationsApi.quota(selected!.id),
    enabled: Boolean(selected),
  });
  const users = useQuery({
    queryKey: ['organization-users'],
    queryFn: () => reviewsApi.users(''),
    enabled: memberOpen,
  });

  useEffect(() => {
    if (!quotaOpen || !quota.data) return;
    const policy = (quota.data.policy || {}) as Record<string, unknown>;
    quotaForm.setFieldsValue({
      max_users: policy.max_users as number | undefined,
      max_projects: policy.max_projects as number | undefined,
      max_documents: policy.max_documents as number | undefined,
      max_storage_bytes: policy.max_storage_bytes as number | undefined,
      max_api_calls_per_day: policy.max_api_calls_per_day as number | undefined,
      enabled: policy.enabled !== false,
    });
  }, [quotaOpen, quota.data, quotaForm]);

  const createOrg = useMutation({
    mutationFn: async () => organizationsApi.create(await orgForm.validateFields()),
    onSuccess: () => {
      message.success('企业组织已创建');
      setOrgOpen(false);
      queryClient.invalidateQueries({ queryKey: ['organizations'] });
    },
    onError: (error) => message.error(getErrorMessage(error)),
  });
  const addMember = useMutation({
    mutationFn: async () => {
      const values = await memberForm.validateFields();
      return organizationsApi.addMember(selected!.id, values);
    },
    onSuccess: (result) => {
      message.success(result.invitation_token ? '邀请已创建，请将令牌发送给成员' : '成员已添加');
      setMemberOpen(false);
      queryClient.invalidateQueries({ queryKey: ['organization-members', selected?.id] });
    },
    onError: (error) => message.error(getErrorMessage(error)),
  });
  const saveQuota = useMutation({
    mutationFn: async () => {
      const values = await quotaForm.validateFields();
      return organizationsApi.setQuota(selected!.id, values);
    },
    onSuccess: () => {
      message.success('配额已保存');
      setQuotaOpen(false);
      queryClient.invalidateQueries({ queryKey: ['organization-quota', selected?.id] });
    },
    onError: (error) => message.error(getErrorMessage(error)),
  });
  const changeMember = useMutation({
    mutationFn: ({ member, role }: { member: OrganizationMember; role: string }) =>
      organizationsApi.updateMember(selected!.id, member.id, { role, status: member.status }),
    onSuccess: () => {
      message.success('成员角色已更新');
      queryClient.invalidateQueries({ queryKey: ['organization-members', selected?.id] });
    },
    onError: (error) => message.error(getErrorMessage(error)),
  });

  return (
    <>
      <PageHeader
        title="企业组织与权限"
        subtitle="组织成员、工程隔离、配额与用量基础；本版本不包含真实计费"
        extra={isAdmin ? <Button type="primary" icon={<PlusOutlined />} onClick={() => { orgForm.resetFields(); setOrgOpen(true); }}>创建企业</Button> : undefined}
      />
      {orgs.isLoading ? <LoadingState /> : orgs.isError ? (
        <ErrorState message="企业组织加载失败" onRetry={() => orgs.refetch()} />
      ) : (
        <Space direction="vertical" style={{ width: '100%' }} size={16}>
          {(orgs.data || []).map((org) => (
            <Card
              key={org.id}
              title={<Space><span>{org.name}</span><Tag color="blue">{org.code}</Tag><Tag>{org.plan}</Tag></Space>}
              extra={
                <Space>
                  <Button size="small" onClick={() => {
                    setSelected(org);
                    quotaForm.resetFields();
                    setQuotaOpen(true);
                  }}>配额配置</Button>
                  <Button size="small" onClick={() => { setSelected(org); setMemberOpen(true); }}>添加成员</Button>
                  <Button size="small" type="link" onClick={() => setSelected(org)}>查看成员</Button>
                </Space>
              }
            >
              <Descriptions size="small" column={3}>
                <Descriptions.Item label="角色">{org.role || '—'}</Descriptions.Item>
                <Descriptions.Item label="授权状态">{org.license_status}</Descriptions.Item>
                <Descriptions.Item label="组织状态">{org.status}</Descriptions.Item>
              </Descriptions>
              {selected?.id === org.id && (
                <>
                  <Table<OrganizationMember>
                    rowKey="id"
                    size="small"
                    style={{ marginTop: 12 }}
                    dataSource={members.data || []}
                    pagination={false}
                    loading={members.isLoading}
                    columns={[
                      { title: '成员', dataIndex: 'full_name', render: (_: string, record) => record.full_name || record.username },
                      { title: '用户名', dataIndex: 'username' },
                      { title: '邮箱', dataIndex: 'email' },
                      { title: '状态', dataIndex: 'status', width: 100, render: (value: string) => <Tag>{value}</Tag> },
                      { title: '角色', dataIndex: 'role', width: 160, render: (role: string, record) => (
                        <Select size="small" value={role} style={{ width: 130 }}
                          disabled={!['owner', 'admin'].includes(org.role || '')}
                          onChange={(value) => changeMember.mutate({ member: record, role: value })}
                          options={[
                            { value: 'owner', label: '所有者' }, { value: 'admin', label: '管理员' },
                            { value: 'member', label: '成员' }, { value: 'viewer', label: '只读' },
                          ]} />
                      ) },
                      { title: '加入时间', dataIndex: 'joined_at', width: 170, render: (value?: string | null) => value ? formatDate(value, true) : '—' },
                    ]}
                  />
                  {quota.data && (
                    <Alert
                      style={{ marginTop: 12 }}
                      type="info"
                      showIcon
                      message={`用量：成员 ${quota.data.usage.users} · 工程 ${quota.data.usage.projects} · 资料 ${quota.data.usage.documents} · 存储 ${Math.round((quota.data.usage.storage_bytes || 0) / 1024)} KB`}
                      description={quota.data.configured
                        ? `配额：成员 ${quota.data.policy?.max_users ?? '不限'} / 工程 ${quota.data.policy?.max_projects ?? '不限'} / 资料 ${quota.data.policy?.max_documents ?? '不限'}`
                        : '尚未配置配额；未配置时不限制用量。'}
                    />
                  )}
                </>
              )}
            </Card>
          ))}
          {!orgs.data?.length && <Card><Text type="secondary">暂无所属企业组织。</Text></Card>}
        </Space>
      )}

      <Modal title="创建企业组织" open={orgOpen} onCancel={() => setOrgOpen(false)}
        onOk={() => createOrg.mutate()} confirmLoading={createOrg.isPending} destroyOnHidden forceRender>
        <Form form={orgForm} layout="vertical">
          <Form.Item label="企业名称" name="name" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item label="企业编码" name="code" rules={[{ required: true }]}><Input placeholder="唯一编码，如 ORG-001" /></Form.Item>
          <Form.Item label="套餐" name="plan" initialValue="standard">
            <Select options={[{ value: 'standard', label: '标准版' }, { value: 'enterprise', label: '企业版' }]} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal title={`添加成员 · ${selected?.name || ''}`} open={memberOpen}
        onCancel={() => setMemberOpen(false)} onOk={() => addMember.mutate()}
        confirmLoading={addMember.isPending} destroyOnHidden forceRender>
        <Form form={memberForm} layout="vertical">
          <Form.Item label="用户" name="user_id" rules={[{ required: true }]}>
            <Select showSearch optionFilterProp="label" options={(users.data || []).map((item) => ({
              value: item.id, label: `${item.full_name || item.username}（${item.username}）`,
            }))} />
          </Form.Item>
          <Form.Item label="组织角色" name="role" initialValue="member">
            <Select options={[
              { value: 'admin', label: '管理员' }, { value: 'member', label: '成员' },
              { value: 'viewer', label: '只读' },
            ]} />
          </Form.Item>
          <Form.Item label="加入方式" name="direct" initialValue>
            <Select options={[{ value: true, label: '直接加入' }, { value: false, label: '生成邀请令牌' }]} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal title={`配额配置 · ${selected?.name || ''}`} open={quotaOpen}
        onCancel={() => setQuotaOpen(false)} onOk={() => saveQuota.mutate()}
        confirmLoading={saveQuota.isPending} destroyOnHidden forceRender>
        <Form form={quotaForm} layout="vertical">
          <Space wrap>
            <Form.Item label="最大成员数" name="max_users"><InputNumber min={0} /></Form.Item>
            <Form.Item label="最大工程数" name="max_projects"><InputNumber min={0} /></Form.Item>
            <Form.Item label="最大资料数" name="max_documents"><InputNumber min={0} /></Form.Item>
            <Form.Item label="最大存储字节" name="max_storage_bytes"><InputNumber min={0} style={{ width: 200 }} /></Form.Item>
          </Space>
        </Form>
      </Modal>
    </>
  );
}
