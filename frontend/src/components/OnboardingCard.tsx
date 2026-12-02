import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Card, Progress, Space, Steps, Typography } from 'antd';
import { useNavigate } from 'react-router-dom';
import { productApi } from '../api/product';

const { Text } = Typography;

const TARGETS: Record<string, string> = {
  create_project: '/projects/new',
  complete_profile: '/projects',
  choose_catalog: '/catalogs',
  create_document: '/projects',
  try_review: '/templates',
  try_export: '/projects',
};

/** 首页新手引导：进度来自后端真实数据，不使用本地假状态。 */
export function OnboardingCard() {
  const navigate = useNavigate();
  const { data } = useQuery({
    queryKey: ['onboarding'],
    queryFn: () => productApi.onboarding(),
    staleTime: 30_000,
  });

  if (!data || data.completed || data.completion_rate >= 100) return null;
  const currentIndex = data.steps.findIndex((s) => s.key === data.current_step);
  const current = data.steps.find((s) => s.key === data.current_step);

  return (
    <Card style={{ marginBottom: 16 }} className="onboarding-card">
      <Space direction="vertical" size={12} style={{ width: '100%' }}>
        <Space wrap style={{ justifyContent: 'space-between', width: '100%' }}>
          <Text strong>快速上手（{data.completion_rate}%）</Text>
          <Progress percent={data.completion_rate} size="small" style={{ width: 180 }} showInfo={false} />
        </Space>
        <Steps
          size="small"
          responsive
          current={Math.max(0, currentIndex)}
          items={data.steps.map((s) => ({ title: s.label, status: s.completed ? 'finish' : undefined }))}
        />
        <Alert
          type="info"
          showIcon
          message={current ? `下一步：${current.label}` : '按步骤完成首次资料闭环'}
          description="创建工程、配置目录、编制第一份资料，并体验审核与导出。所有进度均来自真实业务数据。"
          action={current ? (
            <Button size="small" type="primary" onClick={() => navigate(TARGETS[current.key] || '/projects')}>
              去完成
            </Button>
          ) : undefined}
        />
      </Space>
    </Card>
  );
}
