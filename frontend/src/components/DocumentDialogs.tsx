import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Form, Input, Modal, Select, Space, Table, Typography, Upload, message,
} from 'antd';
import { InboxOutlined } from '@ant-design/icons';
import type { UploadFile } from 'antd/es/upload/interface';
import { templatesApi } from '../api/templates';
import { projectsApi } from '../api/projects';
import { categoriesApi, documentsApi } from '../api/documents';
import { getErrorMessage } from '../api/client';
import { categoryOptions } from '../utils/format';
import type { Category, DocumentMeta, ImportPreview, TemplateMeta, TemplateVersion } from '../types/api';

const { Text } = Typography;

interface BaseProps {
  open: boolean;
  onClose: () => void;
}

function useActiveTemplates() {
  return useQuery({
    queryKey: ['templates', 'active-options'],
    queryFn: () => templatesApi.list({ status: 'published', effective_only: true, page: 1, page_size: 200 }),
  });
}

function TemplateVersionPicker({
  templateId,
  value,
  onChange,
}: {
  templateId?: string;
  value?: string;
  onChange: (id: string) => void;
}) {
  const { data, isLoading } = useQuery({
    queryKey: ['template', templateId, 'versions'],
    queryFn: () => templatesApi.get(templateId!),
    enabled: Boolean(templateId),
  });
  const versions = (data?.versions || []).filter((v) => v.status === 'active' || v.status === 'published');
  useEffect(() => {
    if (!value && versions.length) onChange(versions[0].id);
  }, [versions, value, onChange]);
  return (
    <Select
      value={value || undefined}
      onChange={onChange}
      loading={isLoading}
      disabled={!templateId}
      placeholder={templateId ? '请选择模板版本' : '请先选择模板'}
      options={versions.map((v: TemplateVersion) => ({
        value: v.id,
        label: `V${v.version} · ${v.change_summary || '正式版本'}`,
      }))}
      style={{ width: '100%' }}
    />
  );
}

function CategoryPicker({
  projectId,
  value,
  onChange,
}: {
  projectId: string;
  value?: string;
  onChange?: (id?: string) => void;
}) {
  const { data } = useQuery({
    queryKey: ['categories', projectId],
    queryFn: () => categoriesApi.list(projectId),
    enabled: Boolean(projectId),
  });
  return (
    <Select
      allowClear
      value={value || undefined}
      onChange={onChange}
      placeholder="根目录（不选）"
      style={{ width: '100%' }}
      options={categoryOptions((data || []) as Category[])}
    />
  );
}

export function CreateDocumentModal({
  projectId,
  open,
  onClose,
  onCreated,
}: BaseProps & {
  projectId: string;
  onCreated: (doc: DocumentMeta) => void;
}) {
  const [form] = Form.useForm<{
    templateId: string;
    templateVersionId: string;
    title: string;
    code?: string;
    category_id?: string;
    structure_node_id?: string;
  }>();
  const { data: templates, isLoading } = useActiveTemplates();
  const [templateId, setTemplateId] = useState<string>();
  const [versionId, setVersionId] = useState<string>();

  const mutation = useMutation({
    mutationFn: (values: {
      templateId: string;
      title: string;
      code?: string;
      category_id?: string;
      structure_node_id?: string;
    }) =>
      documentsApi.create(projectId, {
        template_version_id: versionId || '',
        title: values.title,
        code: values.code,
        category_id: values.category_id || null,
        structure_node_id: values.structure_node_id || null,
      }),
    onSuccess: (doc) => {
      message.success('资料已创建，正在打开编辑器');
      onCreated(doc);
      onClose();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const close = () => {
    form.resetFields();
    setTemplateId(undefined);
    setVersionId(undefined);
    onClose();
  };

  return (
    <Modal
      title="新建资料"
      open={open}
      onCancel={close}
      footer={null}
      destroyOnHidden
      width={560}
    >
      {(!templates?.items.length && !isLoading) && (
        <Alert
          type="warning"
          showIcon
          message="暂无已发布的模板"
          description="请先在「资料模板」中创建并发布模板，再基于模板创建资料。"
          style={{ marginBottom: 16 }}
        />
      )}
      <Form
        form={form}
        layout="vertical"
        requiredMark={false}
        onFinish={(values) => mutation.mutate(values)}
      >
        <Form.Item label="资料模板" name="templateId" rules={[{ required: true, message: '请选择模板' }]}>
          <Select
            loading={isLoading}
            placeholder="请选择已发布的模板"
            onChange={(value: string) => { setTemplateId(value); setVersionId(undefined); }}
            options={(templates?.items || []).map((t: TemplateMeta) => ({
              value: t.id,
              label: `${t.template_name}（${t.template_code}）`,
            }))}
          />
        </Form.Item>
        <Form.Item label="模板版本" required>
          <TemplateVersionPicker
            templateId={templateId}
            value={versionId}
            onChange={setVersionId}
          />
        </Form.Item>
        <Form.Item label="资料标题" name="title" rules={[{ required: true, message: '请输入资料标题' }]}>
          <Input placeholder="例如：基础分部工程质量验收记录" />
        </Form.Item>
        <Form.Item label="资料编号" name="code">
          <Input placeholder="选填" />
        </Form.Item>
        <Form.Item label="所属目录" name="category_id">
          <CategoryPicker projectId={projectId} />
        </Form.Item>
        <Form.Item>
          <Space>
            <Button type="primary" htmlType="submit" loading={mutation.isPending} disabled={!templates?.items.length}>
              创建并编辑
            </Button>
            <Button onClick={close}>取消</Button>
          </Space>
        </Form.Item>
      </Form>
    </Modal>
  );
}

export function ImportDocumentModal({
  projectId,
  open,
  onClose,
  onImported,
}: BaseProps & {
  projectId: string;
  onImported: (doc: DocumentMeta) => void;
}) {
  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [templateId, setTemplateId] = useState<string>();
  const [versionId, setVersionId] = useState<string>();
  const [title, setTitle] = useState('');
  const [categoryId, setCategoryId] = useState<string>();
  const { data: templates } = useActiveTemplates();

  const previewMutation = useMutation({
    mutationFn: (file: File) => documentsApi.previewImport(file),
    onSuccess: (data, file) => {
      setPreview(data);
      if (!title) setTitle(file.name.replace(/\.(xlsx|xls)$/i, ''));
      if (data.warnings.length) message.warning(data.warnings.join('；'));
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const importMutation = useMutation({
    mutationFn: () => {
      const file = fileList[0]?.originFileObj as File | undefined;
      const sheet = preview?.sheets?.[0];
      if (!file || !versionId || !sheet) throw new Error('请完成文件与模板选择');
      return documentsApi.importXlsx({
        file,
        project_id: projectId,
        template_version_id: versionId,
        title,
        category_id: categoryId,
        rows: sheet.rows,
        cols: sheet.cols,
      });
    },
    onSuccess: (doc) => {
      message.success('Excel 已导入为资料');
      onImported(doc);
      close();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const close = () => {
    setFileList([]);
    setPreview(null);
    setTitle('');
    setTemplateId(undefined);
    setVersionId(undefined);
    setCategoryId(undefined);
    onClose();
  };

  return (
    <Modal
      title="从 Excel 导入资料"
      open={open}
      onCancel={close}
      width={820}
      footer={[
        <Button key="cancel" onClick={close}>取消</Button>,
        <Button
          key="ok"
          type="primary"
          disabled={!preview || !versionId || !title}
          loading={importMutation.isPending}
          onClick={() => importMutation.mutate()}
        >
          确认导入
        </Button>,
      ]}
    >
      <Space direction="vertical" style={{ width: '100%' }} size={12}>
        <Upload.Dragger
          accept=".xlsx,.xls"
          maxCount={1}
          fileList={fileList}
          beforeUpload={(file) => {
            setFileList([file as UploadFile]);
            previewMutation.mutate(file as File);
            return false;
          }}
          onRemove={() => { setFileList([]); setPreview(null); }}
        >
          <p className="ant-upload-drag-icon"><InboxOutlined /></p>
          <p className="ant-upload-text">点击或拖拽 Excel 文件到此处</p>
          <p className="ant-upload-hint">仅支持 .xlsx / .xls，导入预览不会修改数据</p>
        </Upload.Dragger>
        {previewMutation.isPending && <Text type="secondary">正在解析文件…</Text>}
        {preview && (
          <>
            <Alert
              type="info"
              showIcon
              message={`已解析 ${preview.sheets.length} 个工作表，共 ${preview.row_count} 行 / ${preview.col_count} 列`}
            />
            <Table
              size="small"
              rowKey={(_, i) => String(i)}
              dataSource={(preview.sheets[0]?.preview || []).map((row, index) => ({ row, index }))}
              pagination={{ pageSize: 5, size: 'small' }}
              columns={(preview.sheets[0]?.preview?.[0] || []).map((_, colIndex) => ({
                title: `列 ${colIndex + 1}`,
                dataIndex: 'row',
                width: 120,
                render: (row: string[]) => row[colIndex] || '—',
              }))}
            />
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
              <div>
                <Text type="secondary">资料模板</Text>
                <Select
                  style={{ width: '100%' }}
                  value={templateId}
                  onChange={(v) => { setTemplateId(v); setVersionId(undefined); }}
                  options={(templates?.items || []).map((t) => ({ value: t.id, label: t.template_name }))}
                  placeholder="请选择模板"
                />
              </div>
              <div>
                <Text type="secondary">模板版本</Text>
                <TemplateVersionPicker templateId={templateId} value={versionId} onChange={setVersionId} />
              </div>
              <div>
                <Text type="secondary">资料标题</Text>
                <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="请输入标题" />
              </div>
              <div>
                <Text type="secondary">所属目录</Text>
                <CategoryPicker projectId={projectId} value={categoryId} onChange={setCategoryId} />
              </div>
            </div>
          </>
        )}
      </Space>
    </Modal>
  );
}

export function CopyDocumentModal({
  documentId,
  open,
  onClose,
  onDone,
}: BaseProps & {
  documentId: string;
  onDone: (doc: DocumentMeta) => void;
}) {
  const [targetProjectId, setTargetProjectId] = useState<string>();
  const [categoryId, setCategoryId] = useState<string>();
  const [title, setTitle] = useState('');
  const queryClient = useQueryClient();
  const { data: projects } = useQuery({
    queryKey: ['projects', 'copy-options'],
    queryFn: () => projectsApi.list({ page: 1, page_size: 200 }),
    enabled: open,
  });
  const mutation = useMutation({
    mutationFn: () =>
      documentsApi.copy(documentId, {
        target_project_id: targetProjectId,
        target_category_id: categoryId,
        title: title || undefined,
      }),
    onSuccess: (doc) => {
      message.success('资料已复制');
      queryClient.invalidateQueries({ queryKey: ['documents'] });
      onDone(doc);
      close();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const close = () => {
    setTargetProjectId(undefined);
    setCategoryId(undefined);
    setTitle('');
    onClose();
  };
  return (
    <Modal
      title="复制资料"
      open={open}
      onCancel={close}
      destroyOnHidden
      footer={[
        <Button key="cancel" onClick={close}>取消</Button>,
        <Button key="ok" type="primary" loading={mutation.isPending} onClick={() => mutation.mutate()}>复制</Button>,
      ]}
    >
      <Space direction="vertical" style={{ width: '100%' }} size={12}>
        <div>
          <Text type="secondary">目标项目（默认复制到当前项目）</Text>
          <Select
            allowClear
            style={{ width: '100%' }}
            value={targetProjectId}
            onChange={(v) => { setTargetProjectId(v); setCategoryId(undefined); }}
            options={(projects?.items || []).map((p) => ({ value: p.id, label: p.name }))}
            placeholder="当前项目"
          />
        </div>
        <div>
          <Text type="secondary">目标目录</Text>
          {targetProjectId ? (
            <CategoryPicker projectId={targetProjectId} value={categoryId} onChange={setCategoryId} />
          ) : (
            <Text type="secondary">将复制到当前项目的根目录</Text>
          )}
        </div>
        <div>
          <Text type="secondary">新资料标题</Text>
          <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="留空则使用「副本」标题" />
        </div>
      </Space>
    </Modal>
  );
}

export function MoveDocumentModal({
  documentId,
  currentCategoryId,
  open,
  onClose,
  onDone,
}: BaseProps & {
  documentId: string;
  currentCategoryId?: string | null;
  onDone: () => void;
}) {
  const [categoryId, setCategoryId] = useState<string | undefined>(currentCategoryId || undefined);
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => documentsApi.move(documentId, { category_id: categoryId || null }),
    onSuccess: () => {
      message.success('资料已移动');
      queryClient.invalidateQueries({ queryKey: ['documents'] });
      onDone();
      close();
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });
  const close = () => onClose();
  return (
    <Modal
      title="移动资料"
      open={open}
      onCancel={close}
      destroyOnHidden
      footer={[
        <Button key="cancel" onClick={close}>取消</Button>,
        <Button key="ok" type="primary" loading={mutation.isPending} onClick={() => mutation.mutate()}>移动</Button>,
      ]}
    >
      <Text type="secondary">选择目标目录（根目录表示不归类）</Text>
      <ProjectCategoryProvider documentId={documentId}>
        {(projectId) => (
          <CategoryPicker projectId={projectId} value={categoryId} onChange={setCategoryId} />
        )}
      </ProjectCategoryProvider>
    </Modal>
  );
}

function ProjectCategoryProvider({
  documentId,
  children,
}: {
  documentId: string;
  children: (projectId: string) => React.ReactNode;
}) {
  const { data: detail } = useQuery({
    queryKey: ['document', documentId],
    queryFn: () => documentsApi.get(documentId),
    enabled: Boolean(documentId),
  });
  const projectId = detail?.document.project_id;
  return <div style={{ marginTop: 8 }}>{projectId ? children(projectId) : <Text type="secondary">加载中…</Text>}</div>;
}
