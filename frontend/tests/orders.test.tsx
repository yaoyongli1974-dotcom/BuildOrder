import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { OrdersPage } from '../src/pages/Orders';
import { commerceApi } from '../src/api/commerce';
import { billingApi } from '../src/api/billing';
import { useAuthStore } from '../src/store/auth';

vi.mock('../src/api/commerce', () => ({
  commerceApi: {
    providers: vi.fn(),
    orders: vi.fn(),
    reconciliation: vi.fn(),
    ledger: vi.fn(),
    payments: vi.fn(),
    refunds: vi.fn(),
    createOrder: vi.fn(),
    createPayment: vi.fn(),
    cancelOrder: vi.fn(),
    createRefund: vi.fn(),
  },
}));

vi.mock('../src/api/billing', () => ({
  billingApi: { plans: vi.fn() },
}));

function renderOrders() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <OrdersPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('订单与支付页', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    useAuthStore.setState({
      user: {
        id: 'u1', username: 'admin', email: 'a@example.com', full_name: '管理员',
        role: 'system_admin', is_active: true, created_at: '2026-01-01T00:00:00',
      },
    });
    vi.mocked(billingApi.plans).mockResolvedValue([]);
    vi.mocked(commerceApi.providers).mockResolvedValue({
      providers: ['mock'], mode: 'sandbox', note: '沙箱',
    });
    vi.mocked(commerceApi.orders).mockResolvedValue([]);
    vi.mocked(commerceApi.ledger).mockResolvedValue([]);
    vi.mocked(commerceApi.reconciliation).mockResolvedValue({
      orders_by_status: {},
      payments_by_status: {},
      refunds_by_status: {},
      paid_cents: 9900,
      refunded_cents: 0,
      net_cents: 9900,
      ledger_paid_cents: 9900,
      ledger_refunded_cents: 0,
      paid_ledger_mismatch: false,
      refund_ledger_mismatch: false,
      paid_orders_without_payment: [],
      succeeded_payments_without_ledger: [],
      succeeded_refunds_without_ledger: [],
      over_refunded_payments: [],
      unknown_refunds: [],
      ai_settled_cost_micros: 0,
      consistent: true,
    });
  });

  it('交易对账读取后端扁平字段，不因 totals 缺失白屏', async () => {
    const user = userEvent.setup();
    renderOrders();

    expect(await screen.findByRole('heading', { name: '订单与支付' })).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: '交易对账' }));

    expect(await screen.findByText('已支付（分）')).toBeInTheDocument();
    expect(screen.getByText('不一致记录')).toBeInTheDocument();
    expect(screen.queryByText('发现订单/支付/退款金额或状态不一致，请人工核查')).not.toBeInTheDocument();
  }, 30000);
});
