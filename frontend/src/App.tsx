import { Suspense, lazy, useEffect, useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider, QueryCache, MutationCache } from '@tanstack/react-query';
import { App as AntdApp, ConfigProvider, message, Spin, theme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { authApi } from './api/auth';
import { ApiException } from './api/client';
import { useAuthStore } from './store/auth';
import { ProtectedRoute } from './components/ProtectedRoute';
import { AppLayout } from './components/AppLayout';
import { DEFAULT_PREFERENCES, preferences } from './api/misc';
import StandardsPage from './pages/Standards';
const LoginPage = lazy(() => import('./pages/Login').then((m) => ({ default: m.LoginPage })));
const RegisterPage = lazy(() => import('./pages/Register').then((m) => ({ default: m.RegisterPage })));
const DashboardPage = lazy(() => import('./pages/Dashboard').then((m) => ({ default: m.DashboardPage })));
const FormWorkbenchPage = lazy(() => import('./pages/FormWorkbench').then((m) => ({ default: m.FormWorkbenchPage })));
const ProjectListPage = lazy(() => import('./pages/ProjectList').then((m) => ({ default: m.ProjectListPage })));
const ProjectFormPage = lazy(() => import('./pages/ProjectForm').then((m) => ({ default: m.ProjectFormPage })));
const ProjectDetailPage = lazy(() => import('./pages/ProjectDetail').then((m) => ({ default: m.ProjectDetailPage })));
const StructurePage = lazy(() => import('./pages/StructureManage').then((m) => ({ default: m.StructurePage })));
const CategoryPage = lazy(() => import('./pages/CategoryManage').then((m) => ({ default: m.CategoryPage })));
const MembersPage = lazy(() => import('./pages/Members').then((m) => ({ default: m.MembersPage })));
const AuditPage = lazy(() => import('./pages/AuditLog').then((m) => ({ default: m.AuditPage })));
const TemplateListPage = lazy(() => import('./pages/TemplateList').then((m) => ({ default: m.TemplateListPage })));
const TemplateDetailPage = lazy(() => import('./pages/TemplateDetail').then((m) => ({ default: m.TemplateDetailPage })));
const DocumentEditorPage = lazy(() => import('./pages/DocumentEditor').then((m) => ({ default: m.DocumentEditorPage })));
const DocumentPreviewPage = lazy(() => import('./pages/DocumentPreview').then((m) => ({ default: m.DocumentPreviewPage })));
const VersionHistoryPage = lazy(() => import('./pages/VersionHistory').then((m) => ({ default: m.VersionHistoryPage })));
const AttachmentPage = lazy(() => import('./pages/AttachmentManage').then((m) => ({ default: m.AttachmentPage })));
const SettingsPage = lazy(() => import('./pages/Settings').then((m) => ({ default: m.SettingsPage })));
const MigrationPage = lazy(() => import('./pages/TemplateMigration').then((m) => ({ default: m.TemplateMigrationPage })));
const MigrationJobsPage = lazy(() => import('./pages/MigrationJobs').then((m) => ({ default: m.MigrationJobsPage })));
const ReviewTasksPage = lazy(() => import('./pages/ReviewTasks').then((m) => ({ default: m.ReviewTasksPage })));
const OrganizationsPage = lazy(() => import('./pages/Organizations').then((m) => ({ default: m.OrganizationsPage })));
const ProjectWorkbenchPage = lazy(() => import('./pages/ProjectWorkbench').then((m) => ({ default: m.ProjectWorkbenchPage })));
const QualityCenterPage = lazy(() => import('./pages/QualityCenter').then((m) => ({ default: m.QualityCenterPage })));
const BatchCenterPage = lazy(() => import('./pages/BatchCenter').then((m) => ({ default: m.BatchCenterPage })));
const CatalogCenterPage = lazy(() => import('./pages/CatalogCenter').then((m) => ({ default: m.CatalogCenterPage })));
const ArchiveCatalogPage = lazy(() => import('./pages/ArchiveCatalog').then((m) => ({ default: m.ArchiveCatalogPage })));
const InspectionLotsPage = lazy(() => import('./pages/InspectionLots').then((m) => ({ default: m.InspectionLotsPage })));
const BillingPage = lazy(() => import('./pages/Billing').then((m) => ({ default: m.BillingPage })));
const OrdersPage = lazy(() => import('./pages/Orders').then((m) => ({ default: m.OrdersPage })));
const AnalyticsPage = lazy(() => import('./pages/Analytics').then((m) => ({ default: m.AnalyticsPage })));
const ProcessListPage = lazy(() => import('./pages/ProcessList'));
const PlanCenterPage = lazy(() => import('./pages/PlanCenter'));
const MyTasksPage = lazy(() => import('./pages/MyTasks'));
const DocumentRelationsPage = lazy(() => import('./pages/DocumentRelations'));
const CompletenessPage = lazy(() => import('./pages/Completeness'));
const LedgerPage = lazy(() => import('./pages/Ledger'));
const ArchivePage = lazy(() => import('./pages/Archive'));
const QualityRecordsPage = lazy(() => import('./pages/QualityRecords'));
const ApprovalsPage = lazy(() => import('./pages/Approvals'));
const DocumentApprovalsPage = lazy(() => import('./pages/DocumentApprovals'));
const AssistPage = lazy(() => import('./pages/Assist'));
const PortfolioPage = lazy(() => import('./pages/Portfolio'));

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
function RouteFallback() {
  return <div style={{ display: 'grid', placeItems: 'center', minHeight: 240 }}><Spin size="large" /></div>;
}

/**
 * 启动会话探测：Cookie 模式下先通过 HttpOnly Cookie 恢复会话，
 * 避免把长期令牌写入 localStorage；探测完成前不渲染受保护路由。
 */
function SessionGate({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(false);
  const setUser = useAuthStore((s) => s.setUser);
  const setAuthReady = useAuthStore((s) => s.setAuthReady);
  const clearAuth = useAuthStore((s) => s.clearAuth);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const user = await authApi.me();
        if (!cancelled) setUser(user);
      } catch (error) {
        // 网络错误不应把已持久化的用户信息当作有效会话；统一清理，交由登录页处理。
        if (!cancelled && error instanceof ApiException && error.status === 401) clearAuth();
      } finally {
        if (!cancelled) {
          setAuthReady(true);
          setReady(true);
        }
      }
    })();
    return () => { cancelled = true; };
  }, [clearAuth, setAuthReady, setUser]);

  if (!ready) return <RouteFallback />;
  return <>{children}</>;
}

export function AppRoutes() {
  return (
    <Suspense fallback={<RouteFallback />}>
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route element={<ProtectedRoute />}>
        <Route element={<AppLayout />}>
          <Route index element={<DashboardPage />} />
          <Route path="form-workbench" element={<FormWorkbenchPage />} />
          <Route path="projects" element={<ProjectListPage />} />
          <Route path="projects/new" element={<ProjectFormPage />} />
          <Route path="projects/:id/edit" element={<ProjectFormPage />} />
          <Route path="projects/:id" element={<ProjectDetailPage />} />
          <Route path="projects/:id/workbench" element={<ProjectWorkbenchPage />} />
          <Route path="projects/:id/quality" element={<QualityCenterPage />} />
          <Route path="projects/:id/batches" element={<BatchCenterPage />} />
          <Route path="projects/:id/structure" element={<StructurePage />} />
          <Route path="projects/:id/processes" element={<ProcessListPage />} />
          <Route path="projects/:id/plan" element={<PlanCenterPage />} />
          <Route path="projects/:id/categories" element={<CategoryPage />} />
          <Route path="projects/:id/members" element={<MembersPage />} />
          <Route path="projects/:id/audit" element={<AuditPage />} />
          <Route path="standards" element={<StandardsPage />} />
          <Route path="templates" element={<TemplateListPage />} />
          <Route path="templates/:id" element={<TemplateDetailPage />} />
          <Route path="documents/:id/edit" element={<DocumentEditorPage />} />
          <Route path="documents/:id/preview" element={<DocumentPreviewPage />} />
          <Route path="documents/:id/versions" element={<VersionHistoryPage />} />
          <Route path="documents/:id/attachments" element={<AttachmentPage />} />
          <Route path="documents/:id/migrate" element={<MigrationPage />} />
          <Route path="documents/:id/relations" element={<DocumentRelationsPage />} />
          <Route path="projects/:id/completeness" element={<CompletenessPage />} />
          <Route path="projects/:id/ledger" element={<LedgerPage />} />
          <Route path="projects/:id/archive" element={<ArchivePage />} />
          <Route path="projects/:id/assist" element={<AssistPage />} />
          <Route path="portfolio" element={<PortfolioPage />} />
          <Route path="projects/:id/quality-records" element={<QualityRecordsPage />} />
          <Route path="projects/:id/migration-jobs" element={<MigrationJobsPage />} />
          <Route path="documents/:id/approvals" element={<DocumentApprovalsPage />} />
          <Route path="tasks" element={<MyTasksPage />} />
          <Route path="reviews" element={<ReviewTasksPage />} />
          <Route path="approvals" element={<ApprovalsPage />} />
          <Route path="organizations" element={<OrganizationsPage />} />
          <Route path="catalogs" element={<CatalogCenterPage />} />
          <Route path="archive-catalog" element={<ArchiveCatalogPage />} />
          <Route path="inspection-lots" element={<InspectionLotsPage />} />
          <Route path="billing" element={<BillingPage />} />
          <Route path="orders" element={<OrdersPage />} />
          <Route path="admin/analytics" element={<AnalyticsPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </Suspense>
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
            <SessionGate>
              <AppRoutes />
            </SessionGate>
          </BrowserRouter>
        </AntdApp>
      </ConfigProvider>
    </QueryClientProvider>
  );
}
