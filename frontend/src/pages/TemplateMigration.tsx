import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Card, Descriptions, Radio, Select, Space, Statistic, Table, Tag,
  Typography, message,
} from 'antd';
import { ArrowRightOutlined } from '@ant-design/icons';
import { useNavigate, useParams } from 'react-router-dom';
import { documentsApi } from '../api/documents';
import { templatesApi } from '../api/templates';
import { getErrorMessage } from '../api/client';
import { ErrorState, LoadingState, PageHeader, StatusTag } from '../components';
import { formatDate } from '../utils/format';
import type { MigrationPreview, TemplateVersion } from '../types/api';

const { Text, Paragraph } = Typography;

interface MappingRow {
  source: string;
  target?: string;
  type?: string;
  drop?: boolean;
  default?: unknown;
}

export function TemplateMigrationPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [targetId, setTargetId] = useState<string>();
  const [layoutMode, setLayoutMode] = useState<'target' | 'preserve'>('target');
  const [mappings, setMappings] = useState<MappingRow[]>([]);
  const [preview, setPreview] = useState<MigrationPreview | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);

  const { data: detail, isLoading, isError, refetch } = useQuery({
    queryKey: ['document', id],
    queryFn: () => documentsApi.get(id),
  });
  const templateId = detail?.document.template_id;
  const { data: templateData } = useQuery({
    queryKey: ['template', templateId],
    queryFn: () => templatesApi.get(templateId!),
    enabled: Boolean(templateId),
  });
  const targets = useMemo(
    () => (templateData?.versions || []).filter((v) =>
      (v.status === 'published' || v.status === 'active') && v.id !== detail?.document.template_version_id),
    [templateData, detail],
  );

  const buildMapping = () => ({
    field_mappings: mappings.filter((m) => m.drop || m.target).map((m) => ({
      source: m.source, target: m.target || null, type: m.type || undefined,
      drop: Boolean(m.drop), default: m.default,
    })),
    layout: layoutMode,
    allow_unmapped: false,
    confirm_all: confirmAll,
  });

  const initMappings = (version: TemplateVersion) => {
    const sourceFields = detail?.template.field_schema.fields || [];
    const targetFields = version.field_schema?.fields || [];
    const targetNames = new Set(targetFields.map((f) => f.name));
    setMappings(sourceFields.map((field) => ({
      source: field.name,
      target: targetNames.has(field.name) ? field.name : undefined,
      type: targetFields.find((f) => f.name === field.name)?.type,
      drop: false,
    })));
    setTargetId(version.id);
    setPreview(null);
  };

  const previewMutation = useMutation({
    mutationFn: () => documentsApi.previewMigration(id, targetId!, buildMapping()),
    onSuccess: (result) => setPreview(result),
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const runMutation = useMutation({
    mutationFn: () => documentsApi.migrate(id, {
      target_template_version_id: targetId!,
      mapping: buildMapping(),
      expected_version: detail!.document.version,
      reason: `从 V${detail!.template.version} 升级到目标模板版本`,
    }),
    onSuccess: () => {
      message.success('迁移完成，已生成新资料版本');
      queryClient.invalidateQueries({ queryKey: ['document', id] });
      queryClient.invalidateQueries({ queryKey: ['documents'] });
      navigate(`/documents/${id}/edit`);
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  if (isLoading) return <LoadingState />;
  if (isError || !detail) return <ErrorState message="资料加载失败" onRetry={() => refetch()} />;

  const target = targets.find((v) => v.id === targetId);
  const targetFields = target?.field_schema?.fields || [];

  return (
    <>
      <PageHeader
        title="模板版本迁移"
        subtitle={`${detail.document.title} · 当前模板 ${detail.template.template_name} V${detail.template.version}`}
        backTo={`/documents/${id}/edit`}
      />
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="迁移预览只读，不会修改历史资料；执行迁移会生成新的资料版本，原版本仍保留并可导出。"
      />
      <Card title="1. 选择目标模板版本" style={{ marginBottom: 16 }}>
        <Space direction="vertical" style={{ width: '100%' }}>
          <Select
            style={{ width: '100%' }}
            placeholder="选择同模板的已发布版本"
            value={targetId}
            onChange={(value) => {
              const version = targets.find((v) => v.id === value);
              if (version) initMappings(version);
            }}
            options={targets.map((v) => ({
              value: v.id,
              label: `V${v.version} · ${v.change_summary || '无变更说明'} · ${formatDate(v.created_at, true)}`,
            }))}
          />
          {!targets.length && <Text type="secondary">当前模板没有其他已发布版本。</Text>}
          {target && (
            <Radio.Group value={layoutMode} onChange={(e) => { setLayoutMode(e.target.value); setPreview(null); }}>
              <Radio value="target">使用目标模板布局（推荐，目标规则/公式可完整校验）</Radio>
              <Radio value="preserve">保留原表格布局（仅适合字段调整、行列不变）</Radio>
            </Radio.Group>
          )}
        </Space>
      </Card>

      {target && (
        <Card title="2. 字段映射" style={{ marginBottom: 16 }}>
          <Paragraph type="secondary">
            未显式映射的同名字段自动保留；新增字段使用目标模板默认值。删除字段或无法转换的值会阻止迁移。
          </Paragraph>
          <Table<MappingRow>
            rowKey="source"
            size="small"
            pagination={false}
            dataSource={mappings}
            columns={[
              { title: '原字段', dataIndex: 'source', width: 220 },
              {
                title: '目标字段', dataIndex: 'target', width: 260,
                render: (value: string | undefined, _, index) => (
                  <Select
                    allowClear
                    style={{ width: '100%' }}
                    value={value}
                    disabled={mappings[index].drop}
                    onChange={(next) => {
                      const copy = [...mappings];
                      copy[index] = { ...copy[index], target: next };
                      setMappings(copy);
                      setPreview(null);
                    }}
                    options={targetFields.map((f) => ({ value: f.name, label: `${f.label || f.name}（${f.name}）` }))}
                  />
                ),
              },
              {
                title: '转换类型', dataIndex: 'type', width: 150,
                render: (value: string | undefined, _, index) => (
                  <Select
                    allowClear
                    style={{ width: '100%' }}
                    value={value}
                    onChange={(next) => {
                      const copy = [...mappings];
                      copy[index] = { ...copy[index], type: next };
                      setMappings(copy);
                      setPreview(null);
                    }}
                    options={['text', 'number', 'integer', 'decimal', 'date', 'checkbox'].map((v) => ({ value: v, label: v }))}
                  />
                ),
              },
              {
                title: '不迁移', dataIndex: 'drop', width: 80,
                render: (value: boolean | undefined, _, index) => (
                  <input type="checkbox" checked={Boolean(value)} onChange={(e) => {
                    const copy = [...mappings];
                    copy[index] = { ...copy[index], drop: e.target.checked };
                    setMappings(copy);
                    setPreview(null);
                  }} />
                ),
              },
            ]}
          />
          <Space style={{ marginTop: 12 }}>
            <Button type="primary" loading={previewMutation.isPending} disabled={!targetId}
              onClick={() => previewMutation.mutate()}>生成迁移预览</Button>
            <label><input type="checkbox" checked={confirmAll} onChange={(e) => { setConfirmAll(e.target.checked); setPreview(null); }} /> 已人工确认高风险映射</label>
          </Space>
        </Card>
      )}

      {preview && (
        <Card title="3. 迁移预览" style={{ marginBottom: 16 }}>
          <Space size="large" style={{ marginBottom: 16 }} wrap>
            <Statistic title="新增字段" value={preview.added_fields.length} />
            <Statistic title="删除字段" value={preview.removed_fields.length} />
            <Statistic title="变更字段" value={preview.changed_fields.length} />
            <Statistic title="错误" value={preview.validation.error_count} valueStyle={{ color: '#cf1322' }} />
            <Statistic title="警告" value={preview.validation.warning_count} valueStyle={{ color: '#d48806' }} />
          </Space>
          <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} style={{ marginBottom: 16 }}>
            <Descriptions.Item label="源版本">V{preview.source_version}</Descriptions.Item>
            <Descriptions.Item label="目标版本">V{preview.target_version}</Descriptions.Item>
            <Descriptions.Item label="布局模式">{preview.layout_mode === 'target' ? '目标模板布局' : '保留原布局'}</Descriptions.Item>
            <Descriptions.Item label="可执行迁移">
              <Tag color={preview.can_migrate ? 'green' : 'red'}>{preview.can_migrate ? '通过' : '未通过'}</Tag>
            </Descriptions.Item>
            <Descriptions.Item label="新增字段" span={2}>{preview.added_fields.join('、') || '—'}</Descriptions.Item>
            <Descriptions.Item label="删除字段" span={2}>{preview.removed_fields.join('、') || '—'}</Descriptions.Item>
          </Descriptions>
          {preview.changed_fields.length > 0 && (
            <Table
              size="small" rowKey={(row) => `${row.source}-${row.kind}`} pagination={false}
              style={{ marginBottom: 16 }} dataSource={preview.changed_fields}
              columns={[
                { title: '源字段', dataIndex: 'source' },
                { title: '目标字段', dataIndex: 'target' },
                { title: '类型', dataIndex: 'kind', render: (v: string) => v === 'renamed' ? '重命名' : '类型变化' },
                { title: '原类型', dataIndex: 'from', render: (v) => v || '—' },
                { title: '新类型', dataIndex: 'to', render: (v) => v || '—' },
              ]}
            />
          )}
          {(preview.errors.length > 0 || preview.conflicts.length > 0 || preview.validation.issues.length > 0) && (
            <Alert
              type={preview.can_migrate ? 'warning' : 'error'}
              showIcon
              message={preview.can_migrate ? '迁移可执行，请确认提示' : '迁移未通过，修正映射后重新预览'}
              description={
                <div>
                  {preview.errors.map((error) => <div key={error}>错误：{error}</div>)}
                  {preview.conflicts.map((conflict, index) => (
                    <div key={`c-${index}`}>冲突：{String(conflict.field)} · {String(conflict.message)}</div>
                  ))}
                  {preview.validation.issues.map((issue, index) => (
                    <div key={`v-${index}`}>[{issue.severity}] {issue.coordinate || issue.field}：{issue.message}</div>
                  ))}
                </div>
              }
            />
          )}
          <Button
            type="primary"
            danger
            style={{ marginTop: 16 }}
            disabled={!preview.can_migrate}
            loading={runMutation.isPending}
            onClick={() => runMutation.mutate()}
          >
            确认执行迁移 <ArrowRightOutlined />
          </Button>
        </Card>
      )}

      <MigrationHistory documentId={id} />
    </>
  );
}

function MigrationHistory({ documentId }: { documentId: string }) {
  const { data } = useQuery({
    queryKey: ['document-migrations', documentId],
    queryFn: () => documentsApi.migrations(documentId),
  });
  if (!data?.length) return null;
  return (
    <Card title="迁移记录">
      <Table
        size="small" rowKey="id" pagination={false} dataSource={data}
        columns={[
          { title: '源版本', dataIndex: 'source_data_version', render: (v) => `资料 V${v}` },
          { title: '目标版本', dataIndex: 'target_data_version', render: (v) => v ? `资料 V${v}` : '—' },
          { title: '状态', dataIndex: 'migration_status', render: (v) => <StatusTag status={v} /> },
          { title: '执行时间', dataIndex: 'created_at', render: (v) => formatDate(v, true) },
        ]}
      />
    </Card>
  );
}
