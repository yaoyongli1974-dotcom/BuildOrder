import { expect, test } from '@playwright/test';

test('登录页在目标浏览器可渲染', async ({ page }) => {
  await page.goto('/login');
  await expect(page.getByRole('heading', { name: '登录' })).toBeVisible();
  await expect(page.getByPlaceholder('请输入用户名')).toBeVisible();
  await expect(page.getByPlaceholder('请输入密码')).toBeVisible();
  await expect(page.getByRole('button', { name: /登\s*录/ })).toBeVisible();
});

test('订单页表格与状态在目标浏览器可渲染', async ({ page }) => {
  await page.addInitScript(() => {
    // v1.5.2 起令牌不再持久化；仅缓存 user 展示信息，会话由 HttpOnly Cookie 恢复。
    localStorage.setItem('zhuxu.auth.v2', JSON.stringify({
      state: {
        user: {
          id: 'e2e-user', email: 'e2e@example.com', username: 'e2e',
          full_name: '端到端用户', role: 'user', is_active: true,
        },
      },
      version: 0,
    }));
  });
  await page.route('**/api/v1/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/auth/me')) {
      return route.fulfill({
        json: {
          id: 'e2e-user', email: 'e2e@example.com', username: 'e2e',
          full_name: '端到端用户', role: 'user', is_active: true,
        },
      });
    }
    if (path.endsWith('/billing/plans')) {
      return route.fulfill({
        json: [{
          code: 'pro', name: '个人专业版', price_cents: 9900, currency: 'CNY',
          billing_period: 'month', trial_days: 14, features: {}, is_active: true,
        }],
      });
    }
    if (path.endsWith('/commerce/providers')) {
      return route.fulfill({ json: { providers: ['sandbox'], mode: 'sandbox', note: 'E2E 模拟渠道' } });
    }
    if (path.endsWith('/commerce/orders')) {
      return route.fulfill({
        json: [{
          id: 'order-1', order_no: 'ORDE2E0001', user_id: 'e2e-user', plan_code: 'pro',
          status: 'pending', currency: 'CNY', subtotal_cents: 19800, discount_cents: 0,
          total_cents: 19800, quantity: 2, provider: 'sandbox',
          created_at: '2026-12-02T00:00:00Z',
        }],
      });
    }
    return route.fulfill({ json: [] });
  });

  await page.goto('/orders');
  await expect(page.getByRole('heading', { name: '订单与支付' })).toBeVisible();
  await expect(page.getByText('ORDE2E0001')).toBeVisible();
  await expect(page.getByText('待支付').first()).toBeVisible();
  await expect(page.getByText('¥198.00').first()).toBeVisible();
  await expect(page.getByRole('button', { name: '新建订单' })).toBeVisible();
  await expect(page.getByText('E2E 模拟渠道').first()).toBeVisible();
});
