import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Descriptions, Modal, Space, Tabs, Tag, Typography, message } from 'antd';
import { DownloadOutlined, PrinterOutlined } from '@ant-design/icons';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { documentsApi } from '../api/documents';
import { exportsApi } from '../api/misc';
import { downloadBlob, formatDate, normalizeCell } from '../utils/format';
import { resolveLayout } from '../utils/tableOps';
import { getErrorMessage } from '../api/client';
import { ErrorState, LoadingState, PageHeader, StatusTag } from '../components';
import { PrintSheet, SheetTable, applyPrintConfig, type NormalizedCell } from '../components/SheetTable';
import type { CellValue } from '../types/api';

const { Text, Title } = Typography;

export function DocumentPreviewPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const [pdfUrl, setPdfUrl] = useState<string>();
  const { data: detail, isLoading, isError, refetch } = useQuery({
    queryKey: ['document', id],
    queryFn: () => documentsApi.get(id),
  });

  if (isLoading) return <LoadingState />;
  if (isError || !detail) return <ErrorState message="资料预览加载失败" onRetry={() => refetch()} />;

  const doc = detail.document;
  const layout = resolveLayout(
    detail.template.table_layout || { rows: 10, cols: 6, merges: [] },
    detail.data || {},
  );
  const cells: Record<string, NormalizedCell> = {};
  Object.entries(detail.cells || {}).forEach(([key, value]) => {
    cells[key] = normalizeCell(value as CellValue);
  });
  const merges = layout.merges;
  const fields = detail.template.field_schema?.fields || [];

  const doExport = async (type: 'pdf' | 'xlsx', preview = false) => {
    try {
      const job = await exportsApi.create(id, type);
      if (job.status !== 'done') {
        message.warning('导出尚未完成，请稍后重试');
        return;
      }
      const { blob, fileName } = await exportsApi.download(job.id);
      if (preview && type === 'pdf') {
        if (pdfUrl) URL.revokeObjectURL(pdfUrl);
        setPdfUrl(URL.createObjectURL(blob));
      } else {
        downloadBlob(blob, fileName);
        message.success('文件已下载');
      }
    } catch (error) {
      message.error(getErrorMessage(error));
    }
  };

  const doPrint = () => {
    const cleanup = applyPrintConfig(detail.template.print_config, layout);
    window.print();
    window.setTimeout(cleanup, 1000);
  };

  return (
    <>
      <PageHeader
        title={`资料预览 · ${doc.title}`}
        subtitle={
          <Space wrap>
            <StatusTag status={doc.status} />
            <Text type="secondary">V{doc.version} · {detail.template.template_name} · 更新于 {formatDate(doc.updated_at, true)}</Text>
          </Space>
        }
        backTo={`/projects/${doc.project_id}`}
        extra={
          <Space wrap>
            <Button icon={<DownloadOutlined />} onClick={() => void doExport('xlsx')}>导出 Excel</Button>
            <Button icon={<DownloadOutlined />} onClick={() => void doExport('pdf')}>导出 PDF</Button>
            <Button onClick={() => void doExport('pdf', true)}>PDF 预览</Button>
            <Button icon={<PrinterOutlined />} onClick={doPrint}>打印</Button>
            <Button type="primary" onClick={() => navigate(`/documents/${id}/edit`)}>返回编辑</Button>
          </Space>
        }
      />
      <div className="preview-screen">
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message="预览内容来自服务器保存的最新数据"
          description={
            <span>
              如需修改请返回编辑器；其他操作：
              <Link to={`/documents/${id}/versions`}> 版本历史</Link> ·
              <Link to={`/documents/${id}/attachments`}> 附件管理</Link>
            </span>
          }
        />
        <Tabs
          items={[
            {
              key: 'sheet',
              label: '资料表格',
              children: (
                <div className="preview-sheet-wrap">
                  <div className="preview-sheet">
                    <h2>{doc.title}</h2>
                    <div className="preview-info-grid">
                      {([
                        ['工程名称', detail.project_info.name],
                        ['工程编号', detail.project_info.code],
                        ['建设单位', detail.project_info.build_unit],
                        ['施工单位', detail.project_info.construction_unit],
                        ['监理单位', detail.project_info.supervision_unit],
                        ['项目经理', detail.project_info.project_manager],
                      ] as Array<[string, unknown]>).map(([label, value]) => (
                        <div key={String(label)}><Text type="secondary">{label}：</Text>{String(value ?? '—')}</div>
                      ))}
                    </div>
                    <SheetTable layout={layout} cells={cells} merges={merges} className="preview-table"
                      formulaValues={detail.formula_results} formulaErrors={detail.formula_errors} />
                    {Object.keys(detail.formula_errors || {}).length > 0 && (
                      <Alert
                        type="error"
                        showIcon
                        style={{ marginTop: 12 }}
                        message="公式计算错误"
                        description={Object.entries(detail.formula_errors || {}).map(([ref, err]) => (
                          <div key={ref}>{ref}：{err.message}（{err.code}）</div>
                        ))}
                      />
                    )}
                    <div style={{ marginTop: 14 }}>
                      <Title level={5}>资料字段信息</Title>
                      <div className="preview-info-grid">
                        {fields.filter((f) => f.type !== 'dynamic_table').map((field) => (
                          <div key={field.name}>
                            <Text type="secondary">{field.label || field.name}：</Text>
                            {String(detail.computed[field.name] ?? detail.data[field.name] ?? '—')}
                          </div>
                        ))}
                      </div>
                      {fields.filter((f) => f.type === 'dynamic_table' && Array.isArray(detail.data[f.name]) && (detail.data[f.name] as unknown[]).length > 0).map((field) => {
                        const rows = (detail.data[field.name] as Array<Record<string, unknown>>) || [];
                        const columns = field.columns || [];
                        return (
                          <div key={field.name} style={{ marginTop: 12 }}>
                            <div style={{ marginBottom: 4 }}><strong>{field.label}：</strong></div>
                            <table className="preview-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
                              <thead>
                                <tr>{columns.map((col) => <th key={col.name} style={{ border: '1px solid #000', padding: 4 }}>{col.label || col.name}</th>)}</tr>
                              </thead>
                              <tbody>
                                {rows.map((row, index) => (
                                  <tr key={index}>{columns.map((col) => <td key={col.name} style={{ border: '1px solid #000', padding: 4 }}>{String(row[col.name] ?? '')}</td>)}</tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </div>
              ),
            },
            {
              key: 'fields',
              label: '字段数据',
              children: (
                <Descriptions bordered column={{ xs: 1, md: 2 }} size="small">
                  {fields.map((field) => (
                    <Descriptions.Item key={field.name} label={field.label || field.name}>
                      {field.type === 'dynamic_table'
                        ? `${Array.isArray(detail.data[field.name]) ? (detail.data[field.name] as unknown[]).length : 0} 行`
                        : String(detail.computed[field.name] ?? detail.data[field.name] ?? '—')}
                    </Descriptions.Item>
                  ))}
                </Descriptions>
              ),
            },
            {
              key: 'print',
              label: '打印配置',
              children: (
                <div>
                  <Descriptions bordered column={1} size="small">
                    <Descriptions.Item label="纸张">{detail.template.print_config?.page_size || 'A4'}</Descriptions.Item>
                    <Descriptions.Item label="方向">{detail.template.print_config?.orientation || 'portrait'}</Descriptions.Item>
                    <Descriptions.Item label="页边距">{JSON.stringify(detail.template.print_config?.margins || {})}</Descriptions.Item>
                    <Descriptions.Item label="签字栏">{detail.template.print_config?.signature || '—'}</Descriptions.Item>
                  </Descriptions>
                  <div style={{ marginTop: 12 }}>
                    <Tag>提示</Tag>
                    <Text type="secondary"> 打印样式仅在打印时生效，不会影响屏幕预览；纸张与方向会应用到 @page 规则。</Text>
                  </div>
                </div>
              ),
            },
          ]}
        />
        <div style={{ marginTop: 16 }}>
          <Title level={5}>自动填充字段</Title>
          <Space wrap>
            {Object.entries(detail.computed || {}).map(([key, value]) => (
              <Tag key={key}>{key}: {String(value ?? '—')}</Tag>
            ))}
          </Space>
        </div>
      </div>

      <PrintSheet
        title={doc.title}
        projectInfo={detail.project_info || {}}
        fields={fields}
        data={detail.data || {}}
        computed={detail.computed || {}}
        layout={layout}
        cells={cells}
        merges={merges}
        printConfig={detail.template.print_config}
        formulaValues={detail.formula_results}
        formulaErrors={detail.formula_errors}
      />

      <Modal
        title="PDF 预览（后端生成）"
        open={Boolean(pdfUrl)}
        onCancel={() => { if (pdfUrl) URL.revokeObjectURL(pdfUrl); setPdfUrl(undefined); }}
        footer={null}
        width={900}
        destroyOnHidden
      >
        {pdfUrl && <iframe className="pdf-frame" src={pdfUrl} title="PDF 预览" />}
      </Modal>
    </>
  );
}
