import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Card, Col, DatePicker, Form, Input, InputNumber, Row, Select, Space, Spin, Typography, message } from 'antd';
import { useNavigate, useParams } from 'react-router-dom';
import dayjs from 'dayjs';
import { projectsApi } from '../api/projects';
import { getErrorMessage } from '../api/client';
import { ErrorState, PageHeader } from '../components/ui';
import type { ProjectCreateInput } from '../types/api';

const { Title } = Typography;

const PROJECT_TYPES = ['房屋建筑工程', '市政基础设施', '装饰装修工程', '机电安装工程', '水利水电工程', '公路工程', '其他'];
const STRUCTURE_TYPES = ['框架结构', '剪力墙结构', '框架-剪力墙', '砖混结构', '钢结构', '其他'];

interface FormValues {
  name: string;
  code: string;
  build_unit?: string;
  construction_unit?: string;
  supervision_unit?: string;
  design_unit?: string;
  survey_unit?: string;
  address?: string;
  project_type?: string;
  structure_type?: string;
  building_area?: number | null;
  floors?: number | null;
  start_date?: dayjs.Dayjs | null;
  planned_end_date?: dayjs.Dayjs | null;
  project_manager?: string;
  remarks?: string;
  change_reason?: string;
}

export function ProjectFormPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [form] = Form.useForm<FormValues>();
  const [initialLoading, setInitialLoading] = useState(Boolean(id));

  const { data: project, isError, refetch } = useQuery({
    queryKey: ['project', id],
    queryFn: () => projectsApi.get(id!),
    enabled: Boolean(id),
  });

  useEffect(() => {
    if (!project) return;
    form.setFieldsValue({
      ...project,
      start_date: project.start_date ? dayjs(project.start_date) : null,
      planned_end_date: project.planned_end_date ? dayjs(project.planned_end_date) : null,
      change_reason: undefined,
    });
    setInitialLoading(false);
  }, [project, form]);

  const mutation = useMutation({
    mutationFn: (values: FormValues) => {
      const payload: ProjectCreateInput = {
        name: values.name,
        code: values.code,
        build_unit: values.build_unit,
        construction_unit: values.construction_unit,
        supervision_unit: values.supervision_unit,
        design_unit: values.design_unit,
        survey_unit: values.survey_unit,
        address: values.address,
        project_type: values.project_type,
        structure_type: values.structure_type,
        building_area: values.building_area ?? null,
        floors: values.floors ?? null,
        start_date: values.start_date?.format('YYYY-MM-DD') || null,
        planned_end_date: values.planned_end_date?.format('YYYY-MM-DD') || null,
        project_manager: values.project_manager,
        remarks: values.remarks,
      };
      return id
        ? projectsApi.update(id, { ...payload, change_reason: values.change_reason })
        : projectsApi.create(payload);
    },
    onSuccess: (result) => {
      message.success(id ? '项目信息已保存' : '项目创建成功');
      queryClient.invalidateQueries({ queryKey: ['projects'] });
      queryClient.invalidateQueries({ queryKey: ['project', id] });
      navigate(`/projects/${result.id}`);
    },
    onError: (e) => message.error(getErrorMessage(e)),
  });

  if (isError && id) return <ErrorState message="项目信息加载失败" onRetry={() => refetch()} />;
  if (initialLoading) return <Spin size="large" style={{ display: 'block', margin: '80px auto' }} />;

  return (
    <>
      <PageHeader
        title={id ? '编辑项目信息' : '新建工程项目'}
        subtitle={id ? '修改内容将记录在审计日志中，请填写变更原因' : '填写项目基本信息，创建后可继续维护结构与资料目录'}
        backTo={id ? `/projects/${id}` : '/projects'}
      />
      <Card>
        <Form<FormValues>
          form={form}
          layout="vertical"
          requiredMark={false}
          initialValues={{ project_type: '房屋建筑工程' }}
          onFinish={(values) => mutation.mutate(values)}
        >
          <Title level={5}>基本信息</Title>
          <Row gutter={16}>
            <Col xs={24} md={12}>
              <Form.Item label="项目名称" name="name" rules={[{ required: true, message: '请输入项目名称' }]}>
                <Input placeholder="例如：XX 小区 1# 住宅楼工程" />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item
                label="工程编号"
                name="code"
                rules={[{ required: true, message: '请输入工程编号' }]}
                extra={id ? '工程编号创建后不可修改' : undefined}
              >
                <Input placeholder="例如：XM-2026-001" disabled={Boolean(id)} />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item label="建设单位" name="build_unit">
                <Input placeholder="请输入建设单位" />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item label="施工单位" name="construction_unit">
                <Input placeholder="请输入施工单位" />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item label="监理单位" name="supervision_unit">
                <Input placeholder="请输入监理单位" />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item label="设计单位" name="design_unit">
                <Input placeholder="请输入设计单位" />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item label="勘察单位" name="survey_unit">
                <Input placeholder="请输入勘察单位" />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item label="项目经理" name="project_manager">
                <Input placeholder="请输入项目经理" />
              </Form.Item>
            </Col>
            <Col xs={24} md={24}>
              <Form.Item label="项目地址" name="address">
                <Input placeholder="请输入工程所在地详细地址" />
              </Form.Item>
            </Col>
          </Row>

          <Title level={5} style={{ marginTop: 8 }}>工程参数</Title>
          <Row gutter={16}>
            <Col xs={24} md={12}>
              <Form.Item label="工程类型" name="project_type">
                <Select allowClear options={PROJECT_TYPES.map((v) => ({ value: v, label: v }))} placeholder="请选择" />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item label="结构形式" name="structure_type">
                <Select allowClear options={STRUCTURE_TYPES.map((v) => ({ value: v, label: v }))} placeholder="请选择" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item label="建筑面积（㎡）" name="building_area">
                <InputNumber min={0} style={{ width: '100%' }} placeholder="0" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item label="层数" name="floors">
                <InputNumber min={0} precision={0} style={{ width: '100%' }} placeholder="0" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item label="开工日期" name="start_date">
                <DatePicker style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item label="计划竣工日期" name="planned_end_date">
                <DatePicker style={{ width: '100%' }} />
              </Form.Item>
            </Col>
          </Row>

          <Title level={5} style={{ marginTop: 8 }}>备注</Title>
          <Form.Item label="项目备注" name="remarks">
            <Input.TextArea rows={4} placeholder="其他需要记录的信息（选填）" />
          </Form.Item>
          {id && (
            <Form.Item label="本次变更原因" name="change_reason" rules={[{ required: true, message: '请填写变更原因以便追溯' }]}>
              <Input.TextArea rows={2} placeholder="例如：修正建设单位名称" />
            </Form.Item>
          )}
          <Space>
            <Button type="primary" htmlType="submit" loading={mutation.isPending}>
              {id ? '保存修改' : '创建项目'}
            </Button>
            <Button onClick={() => navigate(id ? `/projects/${id}` : '/projects')}>取消</Button>
          </Space>
        </Form>
      </Card>
    </>
  );
}
