import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Popconfirm, Space, Table, Typography, Upload, message } from 'antd';
import { DownloadOutlined, InboxOutlined } from '@ant-design/icons';
import { Link, useParams } from 'react-router-dom';
import { attachmentsApi } from '../api/misc';
import { documentsApi } from '../api/documents';
import { getErrorMessage } from '../api/client';
import { downloadBlob, formatBytes, formatDate } from '../utils/format';
import { ErrorState, LoadingState, PageHeader } from '../components';
import type { Attachment } from '../types/api';

const { Text } = Typography;

export function AttachmentPage() {
  const { id = '' } = useParams();
  const queryClient = useQueryClient();
  const [uploading, setUploading] = useState(false);
  const { data: detail } = useQuery({
    queryKey: ['document', id],
    queryFn: () => documentsApi.get(id),
  });
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['attachments', id],
    queryFn: () => attachmentsApi.list(id),
  });

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['attachments', id] });
  const remove = useMutation({
    mutationFn: (attachmentId: string) => attachmentsApi.remove(attachmentId),
    onSuccess: () => { message.success('附件已删除'); refresh(); },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  const upload = async (file: File) => {
    setUploading(true);
    try {
      await attachmentsApi.upload(id, file);
      message.success('附件上传成功');
      refresh();
    } catch (error) {
      message.error(getErrorMessage(error));
    } finally {
      setUploading(false);
    }
  };

  const download = async (attachment: Attachment) => {
    try {
      const { blob, fileName } = await attachmentsApi.download(attachment.id);
      downloadBlob(blob, fileName);
      message.success('附件已下载');
    } catch (error) {
      message.error(getErrorMessage(error));
    }
  };

  if (isLoading) return <LoadingState />;
  if (isError) return <ErrorState message="附件列表加载失败" onRetry={() => refetch()} />;

  return (
    <>
      <PageHeader
        title="附件管理"
        subtitle={detail ? `${detail.document.title} · 支持 PDF / 图片 / Excel / Word（单文件不超过 20MB）` : '管理资料相关附件'}
        backTo={`/documents/${id}/edit`}
        extra={<Link to={`/documents/${id}/preview`}><Button>返回资料预览</Button></Link>}
      />
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="附件上传、下载与删除均记录在项目操作审计中"
      />
      <Upload.Dragger
        accept=".pdf,.png,.jpg,.jpeg,.gif,.webp,.xlsx,.xls,.doc,.docx"
        maxCount={1}
        showUploadList={false}
        disabled={uploading}
        beforeUpload={(file) => { void upload(file as File); return false; }}
      >
        <p className="ant-upload-drag-icon"><InboxOutlined /></p>
        <p className="ant-upload-text">点击或拖拽文件到此处上传附件</p>
        <p className="ant-upload-hint">{uploading ? '正在上传…' : '支持常见文档与图片格式'}</p>
      </Upload.Dragger>
      <Table<Attachment>
        rowKey="id"
        style={{ marginTop: 16 }}
        dataSource={data || []}
        pagination={false}
        columns={[
          { title: '文件名', dataIndex: 'original_name', render: (v: string) => <Text strong>{v}</Text> },
          { title: '类型', dataIndex: 'content_type', width: 200, render: (v: string) => <Text style={{ fontSize: 12 }}>{v}</Text> },
          { title: '大小', dataIndex: 'size', width: 100, render: (v: number) => formatBytes(v) },
          { title: '上传人', dataIndex: 'uploaded_by', width: 160, render: (v: string) => <Text style={{ fontSize: 12 }}>{v}</Text> },
          { title: '上传时间', dataIndex: 'created_at', width: 160, render: (v: string) => formatDate(v, true) },
          {
            title: '操作',
            key: 'actions',
            width: 160,
            render: (_, record) => (
              <Space>
                <Button type="link" size="small" icon={<DownloadOutlined />} onClick={() => void download(record)}>下载</Button>
                <Popconfirm title="删除附件" description={`确认删除「${record.original_name}」？`} onConfirm={() => remove.mutate(record.id)}>
                  <Button type="link" size="small" danger>删除</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
        locale={{ emptyText: '暂无附件，上传文件后将显示在此处' }}
      />
    </>
  );
}
