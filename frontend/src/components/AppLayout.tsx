import { useMemo, useState } from 'react';
import { Avatar, Button, Dropdown, Layout, Menu, Typography, message } from 'antd';
import {
  ApartmentOutlined,
  AppstoreOutlined,
  AuditOutlined,
  BarChartOutlined,
  BookOutlined,
  SafetyCertificateOutlined,
  CreditCardOutlined,
  DatabaseOutlined,
  FileTextOutlined,
  FormOutlined,
  InboxOutlined,
  LogoutOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  ProfileOutlined,
  RobotOutlined,
  ScheduleOutlined,
  SettingOutlined,
  ShoppingCartOutlined,
  TagsOutlined,
  TeamOutlined,
  UserOutlined,
  SafetyOutlined,
} from '@ant-design/icons';
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { authApi } from '../api/auth';
import { useAuthStore } from '../store/auth';
import { getErrorMessage } from '../api/client';
import { ROLE_LABELS } from '../utils/format';

const { Sider, Header, Content } = Layout;
const { Text } = Typography;

interface NavItem {
  key: string;
  icon: React.ReactNode;
  label: string;
  path: string;
  adminOnly?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { key: 'dashboard', icon: <AppstoreOutlined />, label: '工作台', path: '/' },
  { key: 'form-workbench', icon: <FormOutlined />, label: '资料员模式', path: '/form-workbench' },
  { key: 'projects', icon: <DatabaseOutlined />, label: '工程项目', path: '/projects' },
  { key: 'portfolio', icon: <ApartmentOutlined />, label: '多项目视图', path: '/portfolio' },
  { key: 'standards', icon: <SafetyCertificateOutlined />, label: '标准规范', path: '/standards' },
  { key: 'templates', icon: <BookOutlined />, label: '资料模板', path: '/templates' },
  { key: 'catalogs', icon: <TagsOutlined />, label: '资料目录', path: '/catalogs' },
  { key: 'archive-catalog', icon: <InboxOutlined />, label: '归档目录参考', path: '/archive-catalog' },
  { key: 'inspection-lots', icon: <ProfileOutlined />, label: '检验批库', path: '/inspection-lots' },
  { key: 'tasks', icon: <ScheduleOutlined />, label: '我的任务', path: '/tasks' },
  { key: 'reviews', icon: <AuditOutlined />, label: '审核待办', path: '/reviews' },
  { key: 'approvals', icon: <AuditOutlined />, label: '资料审核', path: '/approvals' },
  { key: 'organizations', icon: <TeamOutlined />, label: '企业组织', path: '/organizations' },
  { key: 'billing', icon: <CreditCardOutlined />, label: '套餐权益', path: '/billing' },
  { key: 'orders', icon: <ShoppingCartOutlined />, label: '订单支付', path: '/orders' },
  { key: 'analytics', icon: <BarChartOutlined />, label: '运营统计', path: '/admin/analytics', adminOnly: true },
  { key: 'settings', icon: <SettingOutlined />, label: '用户设置', path: '/settings' },
];

export const PROJECT_NAV_ITEMS: NavItem[] = [
  { key: 'detail', icon: <FileTextOutlined />, label: '项目概览', path: '' },
  { key: 'workbench', icon: <AppstoreOutlined />, label: '工程工作台', path: '/workbench' },
  { key: 'categories', icon: <FileTextOutlined />, label: '资料目录', path: '/categories' },
  { key: 'quality', icon: <AuditOutlined />, label: '质量检查', path: '/quality' },
  { key: 'batches', icon: <DatabaseOutlined />, label: '批量编制', path: '/batches' },
  { key: 'structure', icon: <AppstoreOutlined />, label: '工程结构', path: '/structure' },
  { key: 'processes', icon: <ScheduleOutlined />, label: '施工工序', path: '/processes' },
  { key: 'plan', icon: <ProfileOutlined />, label: '资料计划', path: '/plan' },
  { key: 'completeness', icon: <SafetyOutlined />, label: '完整性检查', path: '/completeness' },
  { key: 'ledger', icon: <ProfileOutlined />, label: '资料台账', path: '/ledger' },
  { key: 'archive', icon: <InboxOutlined />, label: '组卷归档', path: '/archive' },
  { key: 'assist', icon: <RobotOutlined />, label: 'AI 辅助', path: '/assist' },
  { key: 'quality-records', icon: <SafetyCertificateOutlined />, label: '质量验收', path: '/quality-records' },
  { key: 'migration-jobs', icon: <DatabaseOutlined />, label: '批量迁移', path: '/migration-jobs' },
  { key: 'members', icon: <TeamOutlined />, label: '成员权限', path: '/members' },
  { key: 'audit', icon: <AuditOutlined />, label: '操作审计', path: '/audit' },
];

export function AppLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const user = useAuthStore((s) => s.user);
  const clearAuth = useAuthStore((s) => s.clearAuth);
  const [collapsed, setCollapsed] = useState(false);

  const selectedKey = useMemo(() => {
    if (location.pathname.startsWith('/projects/')) {
      const parts = location.pathname.split('/');
      const sub = parts[3] || 'detail';
      return `project:${sub}`;
    }
    if (location.pathname.startsWith('/form-workbench')) return 'form-workbench';
    if (location.pathname.startsWith('/projects')) return 'projects';
    if (location.pathname.startsWith('/portfolio')) return 'portfolio';
    if (location.pathname.startsWith('/standards')) return 'standards';
    if (location.pathname.startsWith('/templates')) return 'templates';
    if (location.pathname.startsWith('/reviews')) return 'reviews';
    if (location.pathname.startsWith('/approvals')) return 'approvals';
    if (location.pathname.startsWith('/organizations')) return 'organizations';
    if (location.pathname.startsWith('/catalogs')) return 'catalogs';
    if (location.pathname.startsWith('/archive-catalog')) return 'archive-catalog';
    if (location.pathname.startsWith('/inspection-lots')) return 'inspection-lots';
    if (location.pathname.startsWith('/tasks')) return 'tasks';
    if (location.pathname.startsWith('/billing')) return 'billing';
    if (location.pathname.startsWith('/orders')) return 'orders';
    if (location.pathname.startsWith('/admin/analytics')) return 'analytics';
    if (location.pathname.startsWith('/settings')) return 'settings';
    if (location.pathname.startsWith('/documents')) return 'projects';
    return 'dashboard';
  }, [location.pathname]);

  const menuItems = useMemo(
    () =>
      NAV_ITEMS.filter((item) => !item.adminOnly || user?.role === 'system_admin').map((item) => ({
        key: item.key,
        icon: item.icon,
        label: <Link to={item.path}>{item.label}</Link>,
      })),
    [user?.role],
  );

  const doLogout = async () => {
    try {
      await authApi.logout();
    } catch {
      // 即使撤销令牌失败，也要清除本地会话
    } finally {
      clearAuth();
      message.success('已退出登录');
      navigate('/login', { replace: true });
    }
  };

  const userMenu = {
    items: [
      {
        key: 'settings',
        icon: <SettingOutlined />,
        label: '用户设置',
        onClick: () => navigate('/settings'),
      },
      { type: 'divider' as const },
      {
        key: 'logout',
        icon: <LogoutOutlined />,
        label: '退出登录',
        onClick: doLogout,
      },
    ],
  };

  return (
    <Layout className="app-layout">
      <Sider
        className="app-sider"
        collapsible
        collapsed={collapsed}
        onCollapse={setCollapsed}
        breakpoint="lg"
        trigger={null}
        width={228}
        collapsedWidth={72}
        theme="dark"
      >
        <div className="app-logo" onClick={() => navigate('/')} role="button" tabIndex={0}>
          <div className="app-logo-mark">筑</div>
          {!collapsed && (
            <div className="app-logo-text">
              <strong>筑序</strong>
              <span>建筑资料云</span>
            </div>
          )}
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[selectedKey]}
          items={menuItems}
          className="app-menu"
        />
        {!collapsed && (
          <div className="sider-footer">
            <Text type="secondary">v1.4 · 资料全过程管理</Text>
          </div>
        )}
      </Sider>
      <Layout className="app-main">
        <Header className="app-header">
          <Button
            type="text"
            icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            onClick={() => setCollapsed(!collapsed)}
            className="collapse-button"
            aria-label="切换侧边栏"
          />
          <div className="header-spacer" />
          <Dropdown menu={userMenu} placement="bottomRight">
            <button type="button" className="user-chip">
              <Avatar size="small" icon={<UserOutlined />} className="user-avatar" />
              <span className="user-name">{user?.full_name || user?.username || '用户'}</span>
              <span className="user-role">{ROLE_LABELS[user?.role || ''] || '成员'}</span>
            </button>
          </Dropdown>
        </Header>
        <Content className="app-content">
          <div className="content-wrapper">
            <Outlet />
          </div>
        </Content>
      </Layout>
    </Layout>
  );
}

export function showError(err: unknown) {
  message.error(getErrorMessage(err));
}
