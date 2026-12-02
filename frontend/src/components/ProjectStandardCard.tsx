import { useState } from 'react';
import { Button, Card, Empty, Input, message, Modal, Select, Space, Tag, Typography } from 'antd';
import { SafetyCertificateOutlined } from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { standardSetsApi } from '../api/standards';

const { Text } = Typography;

interface Props {
  projectId: string;
  readOnly?: boolean;
}

/**
 * 工程标准绑定卡片（v2.0 P1）。
 * 只允许绑定“已发布”的标准包；地区/专业用于未显式绑定时的自动匹配。
 */
export default function ProjectStandardCard({ projectId, readOnly }: Props) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [setId, setSetId] = useState<string | undefined>();
  const [region, setRegion] = useState('');
  const [professional, setProfessional] = useState('');

  const current = useQuery({
    queryKey: ['project-standard-set', projectId],
    queryFn: () => standardSetsApi.projectSet(projectId),
  });
  const published = useQuery({
    queryKey: ['standard-sets', 'published'],
    queryFn: () => standardSetsApi.list({ status: 'published' }),
    enabled: open,
  });

  const bind = useMutation({
    mutationFn: () => standardSetsApi.bindProject(projectId, {
      standard_set_id: setId ?? null,
      ...(region ? { region_code: region } : {}),
      ...(professional ? { professional_category: professional } : {}),
    }),
    onSuccess: () => {
      message.success('标准绑定已保存');
      setOpen(false);
      qc.invalidateQueries({ queryKey: ['project-standard-set', projectId] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const set = current.data;

  return (
    <Card
      title={<Space><SafetyCertificateOutlined /><Text strong>适用标准</Text></Space>}
      extra={!readOnly && (
        <Button size="small" onClick={() => {
          setSetId(set?.id);
          setRegion(set?.region_code || '');
          setProfessional(set?.professional || '');
          setOpen(true);
        }}>设置</Button>
      )}
      style={{ marginBottom: 16 }}
    >
      {set ? (
        <Space direction="vertical" size={4}>
          <Space wrap>
            <Tag color="blue">{set.code} v{set.version}</Tag>
            <Text>{set.name}</Text>
          </Space>
          <Text type="secondary">
            {[set.region_code || '全国', set.professional].filter(Boolean).join(' · ')}
            {' · '}{set.members.length} 项标准
          </Text>
        </Space>
      ) : (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="尚未确定适用标准包。资料目录与计划的准确性依赖标准来源。"
        />
      )}

      <Modal
        title="设置工程适用标准"
        open={open}
        onCancel={() => setOpen(false)}
        onOk={() => bind.mutate()}
        confirmLoading={bind.isPending}
        okText="保存"
        destroyOnClose
      >
        <Space direction="vertical" style={{ width: '100%' }} size={12}>
          <div>
            <Text type="secondary">标准包（仅已发布）</Text>
            <Select
              allowClear
              style={{ width: '100%', marginTop: 6 }}
              placeholder="选择标准包；留空则按地区+专业自动匹配"
              value={setId}
              onChange={setSetId}
              loading={published.isLoading}
              options={(published.data || []).map((s) => ({
                value: s.id,
                label: `${s.code} v${s.version} · ${s.name}（${s.member_count} 项）`,
              }))}
            />
          </div>
          <div>
            <Text type="secondary">地区代码</Text>
            <Input style={{ marginTop: 6 }} value={region}
              onChange={(e) => setRegion(e.target.value)} placeholder="如 610000" />
          </div>
          <div>
            <Text type="secondary">专业</Text>
            <Input style={{ marginTop: 6 }} value={professional}
              onChange={(e) => setProfessional(e.target.value)} placeholder="如 房屋建筑" />
          </div>
          <Text type="secondary">
            未显式选择标准包时，系统按地区 + 专业匹配已发布的最新标准包。切换标准不会删除既有资料。
          </Text>
        </Space>
      </Modal>
    </Card>
  );
}
