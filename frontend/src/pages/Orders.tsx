import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Card, Descriptions, Drawer, Form, Input, InputNumber, Modal, Select, Space,
  Statistic, Table, Tabs, Tag, Typography, message,
} from 'antd';
import {
  CreditCardOutlined, DollarOutlined, ReloadOutlined, ShoppingCartOutlined,
} from '@ant-design/icons';
import { useAuthStore } from '../store/auth';
import { billingApi } from '../api/billing';
import {
  commerceApi, type LedgerEntry, type Order, type Payment, type Refund,
} from '../api/commerce';
import { PageHeader } from '../components';
import { ErrorState, LoadingState, SectionCard } from '../components/ui';
import { formatDate } from '../utils/format';

const { Text, Paragraph } = Typography;

const ORDER_STATUS: Record<string, { label: string; color: string }> = {
  pending: { label: '待支付', color: 'gold' },
  paid: { label: '已支付', color: 'green' },
  canceled: { label: '已取消', color: 'default' },
  expired: { label: '已过期', color: 'default' },
  refunded: { label: '已退款', color: 'red' },
};

const PAYMENT_STATUS: Record<string, { label: string; color: string }> = {
  pending: { label: '待支付', color: 'gold' },
  succeeded: { label: '支付成功', color: 'green' },
  failed: { label: '支付失败', color: 'red' },
  refunded: { label: '已退款', color: 'red' },
  partially_refunded: { label: '部分退款', color: 'orange' },
};

const REFUND_STATUS: Record<string, { label: string; color: string }> = {
  pending: { label: '处理中', color: 'blue' },
  succeeded: { label: '退款成功', color: 'green' },
  failed: { label: '退款失败', color: 'red' },
};

function money(cents: number, currency = 'CNY') {
  return `${currency === 'CNY' ? '¥' : `${currency} `}${(cents / 100).toFixed(2)}`;
}

function statusTag(map: Record<string, { label: string; color: string }>, value: string) {
  const item = map[value] || { label: value, color: 'default' };
  return <Tag color={item.color}>{item.label}</Tag>;
}

function newKey() {
  return typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID() : `order-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export function OrdersPage() {
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'system_admin';
  const [createOpen, setCreateOpen] = useState(false);
  const [orderKey, setOrderKey] = useState(newKey);
  const [selected, setSelected] = useState<Order | null>(null);
  const [lastPayment, setLastPayment] = useState<Payment | null>(null);
  const [refundTarget, setRefundTarget] = useState<Payment | null>(null);
  const [createForm] = Form.useForm();
  const [refundForm] = Form.useForm();

  const plans = useQuery({ queryKey: ['plans'], queryFn: () => billingApi.plans() });
  const providers = useQuery({ queryKey: ['payment-providers'], queryFn: () => commerceApi.providers() });
  const availableProviders = providers.data?.providers ?? [];
  const noProvider = Boolean(providers.data) && availableProviders.length === 0;
  const orders = useQuery({ queryKey: ['commerce-orders'], queryFn: () => commerceApi.orders() });
  const reconcile = useQuery({
    queryKey: ['commerce-reconciliation'],
    queryFn: () => commerceApi.reconciliation(),
    enabled: isAdmin,
  });
  const ledger = useQuery({
    queryKey: ['commerce-ledger'],
    queryFn: () => commerceApi.ledger(100),
    enabled: isAdmin,
  });
  const payments = useQuery({
    queryKey: ['commerce-payments', selected?.order_no],
    queryFn: () => commerceApi.payments(selected!.order_no),
    enabled: Boolean(selected),
    refetchInterval: (q) => (q.state.data || []).some((p) => p.status === 'pending') ? 4000 : false,
  });
  const refunds = useQuery({
    queryKey: ['commerce-refunds', refundTarget?.payment_no],
    queryFn: () => commerceApi.refunds(refundTarget!.payment_no),
    enabled: Boolean(refundTarget),
  });

  const refreshOrders = () => {
    queryClient.invalidateQueries({ queryKey: ['commerce-orders'] });
    queryClient.invalidateQueries({ queryKey: ['commerce-payments'] });
    queryClient.invalidateQueries({ queryKey: ['entitlements'] });
    queryClient.invalidateQueries({ queryKey: ['subscription-events'] });
  };

  const create = useMutation({
    mutationFn: (values: { plan_code: string; quantity: number; provider: string }) =>
      commerceApi.createOrder({ ...values, idempotency_key: orderKey }),
    onSuccess: (order) => {
      message.success(`订单 ${order.order_no} 已创建，请在 30 分钟内完成支付`);
      setCreateOpen(false);
      setSelected(order);
      setOrderKey(newKey());
      refreshOrders();
    },
  });

  const pay = useMutation({
    mutationFn: (order: Order) => commerceApi.createPayment(order.order_no, order.provider || ''),
    onSuccess: (payment) => {
      setLastPayment(payment);
      message.info('支付单已创建；权益只在渠道验签回调后开通');
      queryClient.invalidateQueries({ queryKey: ['commerce-payments'] });
    },
  });

  const cancel = useMutation({
    mutationFn: (order: Order) => commerceApi.cancelOrder(order.order_no),
    onSuccess: () => { message.success('订单已取消'); refreshOrders(); },
  });

  const refund = useMutation({
    mutationFn: (values: { amount: number; reason: string }) =>
      commerceApi.createRefund(refundTarget!.payment_no, values.amount, values.reason),
    onSuccess: (r: Refund) => {
      message.success(`退款 ${r.refund_no}：${REFUND_STATUS[r.status]?.label || r.status}`);
      setRefundTarget(null);
      queryClient.invalidateQueries({ queryKey: ['commerce-payments'] });
      refreshOrders();
    },
  });

  const planName = useMemo(
    () => Object.fromEntries((plans.data || []).map((p) => [p.code, p.name])),
    [plans.data],
  );
  const orderTotalCents = (orders.data || []).reduce((sum, o) => sum + o.total_cents, 0);
  const reconcileIssues = reconcile.data
    ? (reconcile.data.paid_ledger_mismatch ? 1 : 0)
      + (reconcile.data.refund_ledger_mismatch ? 1 : 0)
      + reconcile.data.paid_orders_without_payment.length
      + reconcile.data.succeeded_payments_without_ledger.length
      + reconcile.data.succeeded_refunds_without_ledger.length
      + reconcile.data.over_refunded_payments.length
      + reconcile.data.unknown_refunds.length
    : 0;

  const orderColumns = [
    { title: '订单号', dataIndex: 'order_no', width: 210, render: (v: string) => <Text copyable>{v}</Text> },
    { title: '套餐', dataIndex: 'plan_code', width: 120, render: (v: string) => planName[v] || v },
    { title: '数量', dataIndex: 'quantity', width: 70 },
    { title: '金额', dataIndex: 'total_cents', width: 120, render: (v: number, o: Order) => money(v, o.currency) },
    { title: '状态', dataIndex: 'status', width: 100, render: (v: string) => statusTag(ORDER_STATUS, v) },
    { title: '创建时间', dataIndex: 'created_at', width: 160, render: (v: string) => formatDate(v, true) },
    {
      title: '操作', width: 200,
      render: (_: unknown, o: Order) => (
        <Space>
          <Button size="small" type="link" onClick={() => { setSelected(o); setLastPayment(null); }}>详情</Button>
          {o.status === 'pending' && (
            <>
              <Button size="small" type="primary" ghost loading={pay.isPending}
                onClick={() => pay.mutate(o)}>支付</Button>
              <Button size="small" danger onClick={() => cancel.mutate(o)}>取消</Button>
            </>
          )}
        </Space>
      ),
    },
  ];

  const paymentColumns = [
    { title: '支付单号', dataIndex: 'payment_no', width: 200, render: (v: string) => <Text copyable>{v}</Text> },
    { title: '渠道', dataIndex: 'provider', width: 90 },
    { title: '金额', dataIndex: 'amount_cents', width: 100, render: (v: number, p: Payment) => money(v, p.currency) },
    { title: '已退款', dataIndex: 'refunded_cents', width: 100, render: (v: number, p: Payment) => money(v || 0, p.currency) },
    { title: '状态', dataIndex: 'status', width: 110, render: (v: string) => statusTag(PAYMENT_STATUS, v) },
    { title: '支付时间', dataIndex: 'paid_at', width: 160, render: (v: string) => formatDate(v, true) },
    {
      title: '操作', width: 110,
      render: (_: unknown, p: Payment) => p.status === 'succeeded' && p.refunded_cents < p.amount_cents ? (
        <Button size="small" onClick={() => setRefundTarget(p)}>申请退款</Button>
      ) : <Text type="secondary">—</Text>,
    },
  ];

  const refundColumns = [
    { title: '退款单号', dataIndex: 'refund_no', width: 200 },
    { title: '金额', dataIndex: 'amount_cents', width: 100, render: (v: number, r: Refund) => money(v, r.currency) },
    { title: '状态', dataIndex: 'status', width: 100, render: (v: string) => statusTag(REFUND_STATUS, v) },
    { title: '原因', dataIndex: 'reason', ellipsis: true },
    { title: '申请时间', dataIndex: 'created_at', width: 160, render: (v: string) => formatDate(v, true) },
  ];

  if (orders.isLoading) return <LoadingState />;
  if (orders.isError) return <ErrorState message="订单加载失败" onRetry={() => orders.refetch()} />;

  const remaining = refundTarget ? refundTarget.amount_cents - refundTarget.refunded_cents : 0;

  return (
    <>
      <PageHeader
        title="订单与支付"
        subtitle="金额按整数分存储；支付成功状态以后端验签回调为准，前端展示不构成开通依据"
        extra={<Button type="primary" icon={<ShoppingCartOutlined />} disabled={noProvider}
          title={noProvider ? '当前环境未配置可用支付渠道' : undefined}
          onClick={() => { setOrderKey(newKey()); createForm.setFieldsValue({ quantity: 1, provider: availableProviders[0] || '' }); setCreateOpen(true); }}>
          新建订单
        </Button>}
      />

      {providers.data && (
        <Alert
          type={noProvider ? 'warning' : 'info'} showIcon style={{ marginBottom: 16 }}
          message={noProvider
            ? '当前环境未配置可用支付渠道，已禁用新建订单'
            : `当前支付渠道：${availableProviders.join(' / ')}（${providers.data.mode}）`}
          description={providers.data.note}
        />
      )}

      <Tabs
        items={[
          {
            key: 'orders',
            label: '我的订单',
            children: (
              <SectionCard title="订单列表" bodyStyle={{ padding: 0 }}>
                <Table<Order>
                  rowKey="id" size="small" dataSource={orders.data || []} columns={orderColumns}
                  pagination={{ pageSize: 10 }} scroll={{ x: 1000 }}
                  locale={{ emptyText: '暂无订单，点击右上角新建订单' }}
                />
              </SectionCard>
            ),
          },
          ...(isAdmin ? [{
            key: 'reconcile',
            label: '交易对账',
            children: (
              <Space direction="vertical" size={16} style={{ width: '100%' }}>
                <Card
                  title="对账汇总"
                  extra={<Button size="small" icon={<ReloadOutlined />} onClick={() => { reconcile.refetch(); ledger.refetch(); }}>刷新</Button>}
                >
                  {reconcile.data ? (
                    <>
                      <Space size={32} wrap>
                        <Statistic title="订单总额（分）" value={orderTotalCents} prefix={<DollarOutlined />} />
                        <Statistic title="已支付（分）" value={reconcile.data.paid_cents} />
                        <Statistic title="已退款（分）" value={reconcile.data.refunded_cents} />
                        <Statistic title="净额（分）" value={reconcile.data.net_cents} />
                        <Statistic title="不一致记录" value={reconcileIssues}
                          valueStyle={{ color: reconcileIssues ? '#cf1322' : '#3f8600' }} />
                      </Space>
                      <Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
                        订单状态：{JSON.stringify(reconcile.data.orders_by_status)} · 支付状态：{JSON.stringify(reconcile.data.payments_by_status)}
                        {' '}· 退款状态：{JSON.stringify(reconcile.data.refunds_by_status)}
                      </Paragraph>
                      {!reconcile.data.consistent && (
                        <Alert type="error" showIcon style={{ marginTop: 12 }}
                          message="发现订单/支付/退款金额或状态不一致，请人工核查" />
                      )}
                    </>
                  ) : <Text type="secondary">加载中…</Text>}
                </Card>
                <SectionCard title="交易流水（append-only）" bodyStyle={{ padding: 0 }}>
                  <Table<LedgerEntry>
                    rowKey="id" size="small" dataSource={ledger.data || []}
                    pagination={{ pageSize: 10 }} scroll={{ x: 900 }}
                    columns={[
                      { title: '时间', dataIndex: 'created_at', width: 160, render: (v: string) => formatDate(v, true) },
                      { title: '类型', dataIndex: 'entry_type', width: 170 },
                      { title: '方向', dataIndex: 'direction', width: 80 },
                      { title: '金额（分）', dataIndex: 'amount_cents', width: 110 },
                      { title: '关联', width: 220, render: (_: unknown, e: LedgerEntry) => e.order_id || e.payment_id || e.refund_id || '—' },
                      { title: '明细', dataIndex: 'detail', ellipsis: true, render: (v: Record<string, unknown>) => JSON.stringify(v) },
                    ]}
                  />
                </SectionCard>
              </Space>
            ),
          }] : []),
        ]}
      />

      <Modal
        open={createOpen} title="新建订单" okText="创建订单" confirmLoading={create.isPending}
        onCancel={() => setCreateOpen(false)}
        onOk={() => createForm.validateFields().then((values) => create.mutate(values))}
      >
        <Form form={createForm} layout="vertical" initialValues={{ quantity: 1, provider: availableProviders[0] || '' }}>
          <Form.Item name="plan_code" label="套餐" rules={[{ required: true, message: '请选择套餐' }]}>
            <Select placeholder="选择套餐" options={(plans.data || []).filter((p) => p.is_active).map((p) => ({
              value: p.code, label: `${p.name} · ${money(p.price_cents, p.currency)}${p.billing_period === 'monthly' ? ' / 月' : ''}`,
            }))} />
          </Form.Item>
          <Form.Item name="quantity" label="购买数量（周期数）" rules={[{ required: true }]}>
            <InputNumber min={1} max={12} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="provider" label="支付渠道" rules={[{ required: true }]}>
            <Select options={availableProviders.map((p) => ({ value: p, label: p }))} />
          </Form.Item>
          <Alert type="warning" showIcon
            message="当前未配置真实商户账户，仅沙箱验证；不会产生真实扣款。" />
        </Form>
      </Modal>

      <Drawer
        open={Boolean(selected)} width={860} title={`订单 ${selected?.order_no || ''}`}
        onClose={() => { setSelected(null); setLastPayment(null); }}
      >
        {selected && (
          <>
            <Descriptions size="small" column={2} bordered style={{ marginBottom: 16 }}>
              <Descriptions.Item label="状态">{statusTag(ORDER_STATUS, selected.status)}</Descriptions.Item>
              <Descriptions.Item label="套餐">{planName[selected.plan_code] || selected.plan_code}</Descriptions.Item>
              <Descriptions.Item label="金额">{money(selected.total_cents, selected.currency)}</Descriptions.Item>
              <Descriptions.Item label="数量">{selected.quantity}</Descriptions.Item>
              <Descriptions.Item label="渠道">{selected.provider}</Descriptions.Item>
              <Descriptions.Item label="过期时间">{formatDate(selected.expires_at, true)}</Descriptions.Item>
              <Descriptions.Item label="创建时间">{formatDate(selected.created_at, true)}</Descriptions.Item>
              <Descriptions.Item label="支付时间">{formatDate(selected.paid_at, true)}</Descriptions.Item>
            </Descriptions>

            {selected.status === 'pending' && (
              <Space style={{ marginBottom: 16 }}>
                <Button type="primary" icon={<CreditCardOutlined />} loading={pay.isPending}
                  onClick={() => pay.mutate(selected)}>创建支付单</Button>
                <Button danger onClick={() => cancel.mutate(selected)}>取消订单</Button>
              </Space>
            )}

            {lastPayment && (
              <Alert
                type="info" showIcon closable style={{ marginBottom: 16 }}
                onClose={() => setLastPayment(null)}
                message={`支付单 ${lastPayment.payment_no} · ${PAYMENT_STATUS[lastPayment.status]?.label || lastPayment.status}`}
                description={
                  <>
                    <div>{String(lastPayment.checkout?.note || '等待支付渠道回调')}</div>
                    <div>指标金额：{money(lastPayment.amount_cents, lastPayment.currency)}；回调验签通过后自动开通权益。</div>
                  </>
                }
              />
            )}

            <SectionCard title="支付记录" bodyStyle={{ padding: 0 }}>
              <Table<Payment>
                rowKey="id" size="small" loading={payments.isLoading}
                dataSource={payments.data || []} columns={paymentColumns}
                pagination={false} scroll={{ x: 800 }} locale={{ emptyText: '暂无支付记录' }}
              />
            </SectionCard>
          </>
        )}
      </Drawer>

      <Modal
        open={Boolean(refundTarget)} title="申请退款"
        okText="提交退款" confirmLoading={refund.isPending}
        onCancel={() => setRefundTarget(null)}
        onOk={() => refundForm.validateFields(['refund_amount', 'refund_reason'])
          .then((values) => refund.mutate({ amount: values.refund_amount, reason: values.refund_reason || '' }))}
      >
        <Alert type="warning" showIcon style={{ marginBottom: 12 }}
          message={`可退金额 ${money(remaining, refundTarget?.currency || 'CNY')}`}
          description="沙箱环境退款同步结算；真实渠道退款以渠道回调为准，状态以后端记录为准。" />
        <Form form={refundForm} layout="vertical">
          <Form.Item name="refund_amount" label="退款金额（分）" initialValue={remaining}
            rules={[{ required: true, message: '请输入退款金额' }]}>
            <InputNumber min={1} max={remaining} precision={0} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="refund_reason" label="退款原因">
            <Input.TextArea rows={3} maxLength={500} showCount />
          </Form.Item>
        </Form>
        {(refunds.data || []).length > 0 && (
          <Table<Refund>
            rowKey="id" size="small" pagination={false} dataSource={refunds.data}
            columns={refundColumns.slice(0, 4)} />
        )}
      </Modal>
    </>
  );
}
