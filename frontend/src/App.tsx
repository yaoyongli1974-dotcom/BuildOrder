import { useEffect, useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider, QueryCache, MutationCache } from '@tanstack/react-query';
import { App as AntdApp, ConfigProvider, message, theme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { ApiException } from './api/client';
import { ProtectedRoute } from './components/ProtectedRoute';
import { AppLayout } from './components/AppLayout';
import { DEFAULT_PREFERENCES, preferences } from './api/misc';
import { LoginPage } from './pages/Login';
import { RegisterPage } from './pages/Register';
import { DashboardPage } from './pages/Dashboard';
import { ProjectListPage } from './pages/ProjectList';
import { ProjectFormPage } from './pages/ProjectForm';
import { ProjectDetailPage } from './pages/ProjectDetail';
import { StructurePage } from './pages/StructureManage';
import { CategoryPage } from './pages/CategoryManage';
import { MembersPage } from './pages/Members';
import { AuditPage } from './pages/AuditLog';
import { TemplateListPage } from './pages/TemplateList';
import { TemplateDetailPage } from './pages/TemplateDetail';
import { DocumentEditorPage } from './pages/DocumentEditor';
import { DocumentPreviewPage } from './pages/DocumentPreview';
import { VersionHistoryPage } from './pages/VersionHistory';
import { AttachmentPage } from './pages/AttachmentManage';
import { SettingsPage } from './pages/Settings';

export const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: (error) => {
      if (error instanceof ApiException && error.status === 401) return;
      message.error(error instanceof Error ? error.message : '加载数据失败');
    },
  }),
  mutationCache: new MutationCache({
    onError: (error) => {
      if (error instanceof ApiException && error.status === 401) return;
      message.error(error instanceof Error ? error.message : '操作失败');
    },
  }),
  defaultOptions: {
    queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 10_000 },
  },
});

/** 可测试的路由树（不绑定 BrowserRouter） */
export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route element={<ProtectedRoute />}>
        <Route element={<AppLayout />}>
          <Route index element={<DashboardPage />} />
          <Route path="projects" element={<ProjectListPage />} />
          <Route path="projects/new" element={<ProjectFormPage />} />
          <Route path="projects/:id/edit" element={<ProjectFormPage />} />
          <Route path="projects/:id" element={<ProjectDetailPage />} />
          <Route path="projects/:id/structure" element={<StructurePage />} />
          <Route path="projects/:id/categories" element={<CategoryPage />} />
          <Route path="projects/:id/members" element={<MembersPage />} />
          <Route path="projects/:id/audit" element={<AuditPage />} />
          <Route path="templates" element={<TemplateListPage />} />
          <Route path="templates/:id" element={<TemplateDetailPage />} />
          <Route path="documents/:id/edit" element={<DocumentEditorPage />} />
          <Route path="documents/:id/preview" element={<DocumentPreviewPage />} />
          <Route path="documents/:id/versions" element={<VersionHistoryPage />} />
          <Route path="documents/:id/attachments" element={<AttachmentPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default function App() {
  const [pref, setPref] = useState(() => preferences.read() || DEFAULT_PREFERENCES);

  useEffect(() => {
    document.body.classList.toggle('theme-dark', pref.theme === 'dark');
    document.body.classList.toggle('compact-mode', Boolean(pref.compact));
  }, [pref.theme, pref.compact]);

  // 用户设置页在同一标签页内切换后同步主题
  useEffect(() => {
    const onStorage = () => setPref(preferences.read());
    window.addEventListener('storage', onStorage);
    window.addEventListener('zhuxu:preferences', onStorage);
    return () => {
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('zhuxu:preferences', onStorage);
    };
  }, []);

  return (
    <QueryClientProvider client={queryClient}>
      <ConfigProvider
        locale={zhCN}
        theme={{
          algorithm: pref.theme === 'dark' ? theme.darkAlgorithm : theme.defaultAlgorithm,
          token: {
            colorPrimary: '#145a8a',
            colorInfo: '#145a8a',
            borderRadius: 6,
            fontSize: 14,
          },
          components: {
            Layout: { headerBg: '#ffffff', bodyBg: '#f2f5f8' },
          },
        }}
      >
        <AntdApp>
          <BrowserRouter>
            <AppRoutes />
          </BrowserRouter>
        </AntdApp>
      </ConfigProvider>
    </QueryClientProvider>
  );
}
