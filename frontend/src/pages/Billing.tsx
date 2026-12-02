import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Col, Empty, List, Progress, Row, Space, Tag, Typography, message } from 'antd';
import { CheckCircleFilled, CrownOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { billingApi, type Plan } from '../api/billing';
import { getErrorMessage } from '../api/client';
import { PageHeader } from '../components';
import { ErrorState, LoadingState } from '../components/ui';
import { formatDate } from '../utils/format';

const { Text, Title, Paragraph } = Typography;

function money(cents: number, currency: string) {
  if (!cents) return '免费';
  return `${currency === 'CNY' ? '¥' : ''}${(cents / 100).toFixed(0)} / 月`;
}

function featureEnabled(plan: Plan, key: string) {
  return Boolean(plan.features?.[key]);
}

export function BillingPage() {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState<string>();
  const entitlements = useQuery({ queryKey: ['entitlements'], queryFn: () => billingApi.entitlements() });
  const plans = useQuery({ queryKey: ['plans'], queryFn: () => billingApi.plans() });
  const events = useQuery({ queryKey: ['subscription-events'], queryFn: () => billingApi.events() });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['entitlements'] });
    queryClient.invalidateQueries({ queryKey: ['subscription'] });
    queryClient.invalidateQueries({ queryKey: ['subscription-events'] });
  };
  const subscribe = useMutation({
    mutationFn: (code: string) => billingApi.subscribe(code),
    onSuccess: () => { message.success('套餐已变更（演示环境不涉及真实支付）'); refresh(); },
    onError: (e) => message.error(getErrorMessage(e)),
    onSettled: () => setBusy(undefined),
  });
  const trial = useMutation({
    mutationFn: (code: string) => billingApi.startTrial(code),
    onSuccess: () => { message.success('试用已开始'); refresh(); },
    onError: (e) => message.error(getErrorMessage(e)),
    onSettled: () => setBusy(undefined),
  });
  const cancel = useMutation({
    mutationFn: () => billingApi.cancel(),
    onSuccess: () => { message.success('已取消订阅，历史数据不会被删除'); refresh(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  if (entitlements.isLoading) return <LoadingState />;
  if (entitlements.isError || !entitlements.data) return <ErrorState message="套餐信息加载失败" onRetry={() => entitlements.refetch()} />;

  const ent = entitlements.data;
  const current = plans.data?.find((p) => p.code === ent.plan_code);

  return (
    <>
      <PageHeader
        title="套餐与权益"
        subtitle="套餐名称、价格与权益均由后端配置；本版本不接入真实支付，订阅仅作为商业化基础能力"
        extra={ent.status !== 'free' ? (
          <Button danger onClick={() => cancel.mutate()} loading={cancel.isPending}>取消订阅</Button>
        ) : undefined}
      />

      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        <Col xs={24} lg={10}>
          <Card className="plan-current">
            <Space align="center">
              <CrownOutlined style={{ fontSize: 28, color: '#d48806' }} />
              <div>
                <Text type="secondary">当前套餐</Text>
                <Title level={4} style={{ margin: 0 }}>{ent.plan_name}</Title>
              </div>
            </Space>
            <Space style={{ marginTop: 12 }} wrap>
              <Tag color={ent.status === 'trialing' ? 'gold' : ent.status === 'active' ? 'green' : 'default'}>
                {ent.status === 'trialing' ? '试用中' : ent.status === 'active' ? '已订阅' : ent.status === 'expired' ? '已到期' : '免费版'}
              </Tag>
              {ent.trial_ends_at && <Text type="secondary">试用截止 {formatDate(ent.trial_ends_at, true)}</Text>}
            </Space>
            <Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
              {current?.description || '当前使用免费体验版。'}
            </Paragraph>
          </Card>
        </Col>
        <Col xs={24} lg={14}>
          <Card title="权益用量">
            {ent.items.map((item) => {
              const pct = item.limit && item.used !== null && item.limit > 0
                ? Math.min(100, Math.round((Number(item.used) / item.limit) * 100)) : 0;
              return (
                <div key={item.key} style={{ marginBottom: 10 }}>
                  <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                    <Text>{item.label}</Text>
                    <Text type="secondary">
                      {item.limit === null ? '不限' : item.limit === undefined ? (item.enabled ? '可用' : '不可用')
                        : `${item.used ?? 0} / ${item.limit}${item.unit === 'MB' ? ' MB' : item.unit || ''}`}
                    </Text>
                  </Space>
                  {item.limit ? <Progress percent={pct} size="small" status={pct >= 100 ? 'exception' : 'normal'} /> : null}
                </div>
              );
            })}
          </Card>
        </Col>
      </Row>

      <Alert
        type="warning"
        showIcon
        style={{ marginBottom: 16 }}
        message="降级不会删除已有数据"
        description="套餐到期或降级后，已有工程与资料仍可查看和导出；新增、批量生成等操作会按当前权益限制并给出提示。"
      />

      <Row gutter={[16, 16]}>
        {(plans.data || []).map((plan) => {
          const isCurrent = plan.code === ent.plan_code;
          return (
            <Col xs={24} md={12} xl={6} key={plan.code}>
              <Card
                className={`plan-card ${isCurrent ? 'plan-card-active' : ''}`}
                title={<Space>{plan.name}{isCurrent && <Tag color="blue">当前</Tag>}</Space>}
                extra={<Text strong>{money(plan.price_cents, plan.currency)}</Text>}
              >
                <Paragraph type="secondary" style={{ minHeight: 44 }}>{plan.description}</Paragraph>
                <ul className="plan-features">
                  <li><CheckCircleFilled /> {plan.features?.max_projects ? `最多 ${plan.features.max_projects} 个工程` : '工程数量不限'}</li>
                  <li><CheckCircleFilled /> {plan.features?.max_documents ? `最多 ${plan.features.max_documents} 份资料` : '资料数量不限'}</li>
                  <li><CheckCircleFilled /> {plan.features?.max_members ? `最多 ${plan.features.max_members} 名成员` : '成员数量不限'}</li>
                  <li className={featureEnabled(plan, 'quality_advanced') ? '' : 'muted'}>
                    {featureEnabled(plan, 'quality_advanced') ? <CheckCircleFilled /> : <ThunderboltOutlined />} 高级质量检查
                  </li>
                  <li className={featureEnabled(plan, 'ai_suggestions') ? '' : 'muted'}>
                    {featureEnabled(plan, 'ai_suggestions') ? <CheckCircleFilled /> : <ThunderboltOutlined />} AI 填写建议
                  </li>
                </ul>
                <Space direction="vertical" style={{ width: '100%' }}>
                  <Button
                    block type={isCurrent ? 'default' : 'primary'} disabled={isCurrent}
                    loading={busy === plan.code && subscribe.isPending}
                    onClick={() => { setBusy(plan.code); subscribe.mutate(plan.code); }}
                  >{isCurrent ? '当前套餐' : '切换到此套餐'}</Button>
                  {plan.trial_days > 0 && !isCurrent && (
                    <Button block loading={busy === plan.code && trial.isPending}
                      onClick={() => { setBusy(plan.code); trial.mutate(plan.code); }}>
                      免费试用 {plan.trial_days} 天
                    </Button>
                  )}
                </Space>
              </Card>
            </Col>
          );
        })}
      </Row>

      <Card title="订阅变更记录" style={{ marginTop: 16 }}>
        {(events.data || []).length === 0 ? <Empty description="暂无记录" /> : (
          <List
            size="small"
            dataSource={events.data}
            renderItem={(e) => (
              <List.Item>
                <List.Item.Meta
                  title={`${e.event} · ${e.plan_code}`}
                  description={`${e.from_status || '—'} → ${e.to_status} · ${formatDate(e.created_at, true)}`}
                />
              </List.Item>
            )}
          />
        )}
      </Card>
    </>
  );
}
