import { useState } from 'react';
import { Alert, Button, Card, Descriptions, Form, InputNumber, Select, Space, Switch, Tag, Typography, message } from 'antd';
import { LogoutOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { authApi } from '../api/auth';
import { getErrorMessage } from '../api/client';
import { DEFAULT_PREFERENCES, preferences, type Preferences } from '../api/misc';
import { useAuthStore } from '../store/auth';
import { confirmAction, PageHeader } from '../components';
import { ROLE_LABELS, formatDate } from '../utils/format';

const { Text, Title } = Typography;

export function SettingsPage() {
  const navigate = useNavigate();
  const user = useAuthStore((s) => s.user);
  const clearAuth = useAuthStore((s) => s.clearAuth);
  const [form] = Form.useForm<Preferences>();
  const [draftCount, setDraftCount] = useState(() => preferences.draftCount());

  const savePreferences = async () => {
    const values = await form.validateFields();
    preferences.write(values);
    message.success('偏好设置已保存');
  };

  const clearDrafts = async () => {
    const ok = await confirmAction('清理本地草稿', `将删除本机 ${preferences.draftCount()} 份未保存的编辑器草稿，此操作不可恢复。`, '确认清理');
    if (!ok) return;
    preferences.clearDrafts();
    setDraftCount(0);
    message.success('本地草稿已清理');
  };

  const logout = async () => {
    const ok = await confirmAction('退出登录', '确认退出当前账号？未保存的编辑器草稿会保留在本机。', '退出登录');
    if (!ok) return;
    try { await authApi.logout(); } catch { /* 忽略撤销失败 */ }
    clearAuth();
    navigate('/login', { replace: true });
  };

  return (
    <>
      <PageHeader title="用户设置" subtitle="查看账号信息，配置编辑器偏好与本地数据" />
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(380px, 1fr))', gap: 16 }}>
        <Card title={<Title level={5} style={{ margin: 0 }}>账号信息</Title>}>
          <Descriptions column={1} bordered size="small">
            <Descriptions.Item label="姓名">{user?.full_name || '—'}</Descriptions.Item>
            <Descriptions.Item label="用户名">{user?.username || '—'}</Descriptions.Item>
            <Descriptions.Item label="邮箱">{user?.email || '—'}</Descriptions.Item>
            <Descriptions.Item label="角色">{ROLE_LABELS[user?.role || ''] || user?.role || '—'}</Descriptions.Item>
            <Descriptions.Item label="用户 ID">
              <Text copyable code>{user?.id || '—'}</Text>
            </Descriptions.Item>
            <Descriptions.Item label="最近登录">{formatDate(user?.last_login_at, true)}</Descriptions.Item>
          </Descriptions>
          <Alert
            type="info"
            showIcon
            style={{ marginTop: 16 }}
            message="账号资料由管理员统一维护"
            description="将您的用户 ID 发送给项目负责人即可被添加为项目成员。"
          />
          <Button danger icon={<LogoutOutlined />} style={{ marginTop: 16 }} onClick={() => void logout()}>退出登录</Button>
        </Card>

        <Card title={<Title level={5} style={{ margin: 0 }}>界面与编辑偏好</Title>}>
          <Form form={form} layout="vertical" initialValues={preferences.read() || DEFAULT_PREFERENCES} requiredMark={false}>
            <Form.Item label="主题" name="theme">
              <Select options={[
                { value: 'light', label: '浅色' },
                { value: 'dark', label: '深色' },
              ]} />
            </Form.Item>
            <Form.Item label="紧凑模式" name="compact" valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item label="自动保存间隔（秒）" name="autosaveSeconds" rules={[{ required: true, type: 'number', min: 1, max: 60, message: '请输入 1-60 之间的秒数' }]}>
              <InputNumber min={1} max={60} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item label="显示字段提示" name="showFieldTips" valuePropName="checked">
              <Switch />
            </Form.Item>
            <Space>
              <Button type="primary" onClick={() => void savePreferences()}>保存偏好</Button>
              <Button onClick={() => { form.setFieldsValue(DEFAULT_PREFERENCES); preferences.write(DEFAULT_PREFERENCES); message.success('已恢复默认设置'); }}>恢复默认</Button>
            </Space>
          </Form>
        </Card>

        <Card title={<Title level={5} style={{ margin: 0 }}>本地数据</Title>}>
          <Descriptions column={1} size="small">
            <Descriptions.Item label="未同步草稿"><Tag color={draftCount ? 'orange' : 'green'}>{draftCount} 份</Tag></Descriptions.Item>
            <Descriptions.Item label="存储位置">当前浏览器本地存储</Descriptions.Item>
          </Descriptions>
          <ParagraphText>编辑器会在内容变更时自动保存草稿到本机，刷新页面后可恢复。成功保存到服务器后草稿会自动清除。</ParagraphText>
          <Button danger disabled={!draftCount} onClick={() => void clearDrafts()}>清理全部草稿</Button>
        </Card>
      </div>
    </>
  );
}

function ParagraphText({ children }: { children: React.ReactNode }) {
  return <Text type="secondary" style={{ display: 'block', margin: '12px 0', fontSize: 13 }}>{children}</Text>;
}
