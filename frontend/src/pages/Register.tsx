import { useState } from 'react';
import { Button, Form, Input, Typography, message } from 'antd';
import { Link, useNavigate } from 'react-router-dom';
import { authApi } from '../api/auth';
import { getErrorMessage } from '../api/client';

const { Title, Text } = Typography;

export function RegisterPage() {
  const navigate = useNavigate();
  const [submitting, setSubmitting] = useState(false);

  const onFinish = async (values: {
    email: string;
    username: string;
    password: string;
    confirm: string;
    full_name?: string;
  }) => {
    if (values.password !== values.confirm) {
      message.error('两次输入的密码不一致');
      return;
    }
    setSubmitting(true);
    try {
      await authApi.register({
        email: values.email,
        username: values.username,
        password: values.password,
        full_name: values.full_name,
      });
      message.success('注册成功，请使用账号登录');
      navigate('/login', { replace: true });
    } catch (err) {
      message.error(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="auth-logo">
          <div className="app-logo-mark">筑</div>
          <strong>筑序</strong>
        </div>
        <Text type="secondary">建筑资料云 · 工程资料全过程管理</Text>
        <Title level={2} className="auth-title">注册账号</Title>
        <Text type="secondary" className="auth-subtitle">创建账号后即可加入工程项目</Text>
        <Form layout="vertical" onFinish={onFinish} requiredMark={false} size="large">
          <Form.Item label="姓名" name="full_name">
            <Input placeholder="请输入真实姓名（选填）" />
          </Form.Item>
          <Form.Item label="用户名" name="username" rules={[{ required: true, message: '请输入用户名', min: 2 }]}>
            <Input placeholder="2-100 个字符" autoComplete="username" />
          </Form.Item>
          <Form.Item label="邮箱" name="email" rules={[{ required: true, message: '请输入邮箱', type: 'email' }]}>
            <Input placeholder="name@example.com" autoComplete="email" />
          </Form.Item>
          <Form.Item
            label="密码"
            name="password"
            rules={[
              { required: true, message: '请输入密码' },
              { min: 8, message: '密码至少 8 位' },
            ]}
          >
            <Input.Password placeholder="至少 8 位字符" autoComplete="new-password" />
          </Form.Item>
          <Form.Item
            label="确认密码"
            name="confirm"
            dependencies={['password']}
            rules={[{ required: true, message: '请再次输入密码' }]}
          >
            <Input.Password placeholder="请再次输入密码" autoComplete="new-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={submitting}>
            注册
          </Button>
        </Form>
        <div className="auth-footer">
          <Text type="secondary">已有账号？</Text> <Link to="/login">返回登录</Link>
        </div>
      </div>
    </div>
  );
}
