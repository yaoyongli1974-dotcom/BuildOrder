import { Button, Card, Empty, Result, Spin, Tag, Typography, Modal } from 'antd';
import {
  ArrowLeftOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import type { ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { STATUS_LABELS } from '../utils/format';

const { Title, Text, Paragraph } = Typography;

export function PageHeader({
  title,
  subtitle,
  extra,
  backTo,
}: {
  title: string;
  subtitle?: ReactNode;
  extra?: ReactNode;
  backTo?: string;
}) {
  const navigate = useNavigate();
  return (
    <div className="page-header">
      <div className="page-header-main">
        {backTo && (
          <Button type="text" icon={<ArrowLeftOutlined />} onClick={() => navigate(backTo)} className="back-button">
            返回
          </Button>
        )}
        <div>
          <Title level={3} className="page-title">{title}</Title>
          {subtitle && <Paragraph type="secondary" className="page-subtitle">{subtitle}</Paragraph>}
        </div>
      </div>
      {extra && <div className="page-header-extra">{extra}</div>}
    </div>
  );
}

export function StatusTag({ status }: { status?: string }) {
  const colors: Record<string, string> = {
    active: 'green',
    published: 'green',
    review: 'gold',
    deprecated: 'volcano',
    disabled: 'default',
    completed: 'green',
    editing: 'blue',
    draft: 'default',
    archived: 'orange',
    error: 'red',
  };
  return <Tag color={colors[status || ''] || 'default'}>{STATUS_LABELS[status || ''] || status || '—'}</Tag>;
}

export function LoadingState({ tip = '加载中…' }: { tip?: string }) {
  return (
    <div className="state-container">
      <Spin size="large" tip={tip}>
        <div className="state-spinner-placeholder" />
      </Spin>
    </div>
  );
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div className="state-container">
      <Result
        status="error"
        title="加载失败"
        subTitle={message}
        extra={
          onRetry && (
            <Button type="primary" icon={<ReloadOutlined />} onClick={onRetry}>
              重新加载
            </Button>
          )
        }
      />
    </div>
  );
}

export function EmptyState({ description, extra }: { description?: string; extra?: ReactNode }) {
  return (
    <div className="state-container">
      <Empty description={description || '暂无数据'}>
        {extra}
      </Empty>
    </div>
  );
}

export function SectionCard({
  title,
  extra,
  children,
  bodyStyle,
}: {
  title?: string;
  extra?: ReactNode;
  children: ReactNode;
  bodyStyle?: React.CSSProperties;
}) {
  return (
    <Card title={title ? <Text strong>{title}</Text> : undefined} extra={extra} styles={{ body: bodyStyle }}>
      {children}
    </Card>
  );
}

export function FieldLabel({ children, required }: { children: ReactNode; required?: boolean }) {
  return (
    <span>
      {required && <Text type="danger">* </Text>}
      {children}
    </span>
  );
}

export function Hint({ children }: { children: ReactNode }) {
  return <Text type="secondary" className="hint-text">{children}</Text>;
}

/** 统一的危险操作确认（返回 Promise<boolean>） */
export function confirmDanger(title: string, content: string): Promise<boolean> {
  return new Promise((resolve) => {
    Modal.confirm({
      title,
      content,
      okText: '确认删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: () => resolve(true),
      onCancel: () => resolve(false),
      maskClosable: true,
    });
  });
}

export function confirmAction(title: string, content: string, okText = '确认'): Promise<boolean> {
  return new Promise((resolve) => {
    Modal.confirm({
      title,
      content,
      okText,
      cancelText: '取消',
      onOk: () => resolve(true),
      onCancel: () => resolve(false),
    });
  });
}
