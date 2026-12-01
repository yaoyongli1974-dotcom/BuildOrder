import dayjs from 'dayjs';
import { Button, Checkbox, DatePicker, Input, InputNumber, Select, Table, Tag, Typography } from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import type { FieldDef, ValidationIssue } from '../types/api';

const { Text } = Typography;

function optionsOf(field: FieldDef): Array<{ value: string; label: string }> {
  return (field.options || []).map((option) =>
    typeof option === 'string'
      ? { value: option, label: option }
      : { value: String(option.value), label: option.label },
  );
}

export function FieldPanel({
  fields,
  data,
  computed,
  issues,
  disabled,
  showTips = true,
  onChange,
}: {
  fields: FieldDef[];
  data: Record<string, unknown>;
  computed: Record<string, unknown>;
  issues: ValidationIssue[];
  disabled?: boolean;
  showTips?: boolean;
  onChange: (name: string, value: unknown) => void;
}) {
  const issueFor = (name: string) => issues.find((issue) => issue.field === name);

  if (!fields.length) {
    return <Text type="secondary">当前模板未定义字段，可直接在中间表格中编辑单元格。</Text>;
  }

  return (
    <div className="field-form">
      {fields.map((field) => {
        const name = field.name;
        const value = data[name];
        const issue = issueFor(name);
        const readonly = disabled || field.type === 'autofill' || field.type === 'readonly';
        let control: React.ReactNode;

        if (field.type === 'dynamic_table') {
          const rows = Array.isArray(value) ? (value as Record<string, unknown>[]) : [];
          const columns = field.columns || [];
          control = (
            <div>
              <Table<Record<string, unknown>>
                size="small"
                rowKey={(_, index) => String(index)}
                dataSource={rows}
                pagination={false}
                columns={[
                  ...columns.map((col) => ({
                    title: col.label,
                    dataIndex: col.name,
                    width: col.name.length > 8 ? 140 : 100,
                    render: (cellValue: unknown, record: Record<string, unknown>, index: number) => (
                      <Input
                        size="small"
                        disabled={disabled}
                        value={String(record[col.name] ?? '')}
                        onChange={(e) => {
                          const next = rows.map((row, i) => i === index ? { ...row, [col.name]: e.target.value } : row);
                          onChange(name, next);
                        }}
                      />
                    ),
                  })),
                  {
                    title: '',
                    dataIndex: '_action',
                    width: 36,
                    render: (_, __, index: number) => (
                      <Button
                        size="small"
                        type="text"
                        danger
                        disabled={disabled}
                        icon={<DeleteOutlined />}
                        onClick={() => onChange(name, rows.filter((_, i) => i !== index))}
                      />
                    ),
                  },
                ]}
                locale={{ emptyText: '暂无数据行' }}
              />
              <Button
                size="small"
                block
                icon={<PlusOutlined />}
                style={{ marginTop: 6 }}
                disabled={disabled}
                onClick={() => onChange(name, [...rows, Object.fromEntries(columns.map((c) => [c.name, '']))])}
              >
                添加一行
              </Button>
            </div>
          );
        } else if (field.type === 'textarea') {
          control = (
            <Input.TextArea
              rows={3}
              readOnly={readonly}
              value={String(value ?? '')}
              onChange={(e) => onChange(name, e.target.value)}
            />
          );
        } else if (field.type === 'number') {
          control = (
            <InputNumber
              min={field.min}
              max={field.max}
              readOnly={readonly}
              value={value === '' || value === undefined ? null : Number(value)}
              onChange={(v) => onChange(name, v ?? null)}
              style={{ width: '100%' }}
            />
          );
        } else if (field.type === 'date') {
          control = (
            <DatePicker
              disabled={readonly}
              style={{ width: '100%' }}
              value={value ? dayjs(String(value)) : null}
              onChange={(date) => onChange(name, date ? date.format('YYYY-MM-DD') : '')}
            />
          );
        } else if (field.type === 'select') {
          control = (
            <Select
              disabled={readonly}
              allowClear
              style={{ width: '100%' }}
              value={value === '' || value === undefined ? undefined : String(value)}
              onChange={(v) => onChange(name, v ?? '')}
              options={optionsOf(field)}
              placeholder="请选择"
            />
          );
        } else if (field.type === 'multiselect') {
          control = (
            <Select
              mode="multiple"
              disabled={readonly}
              allowClear
              style={{ width: '100%' }}
              value={Array.isArray(value) ? value.map(String) : []}
              onChange={(v) => onChange(name, v)}
              options={optionsOf(field)}
              placeholder="可多选"
            />
          );
        } else if (field.type === 'checkbox') {
          control = (
            <Checkbox
              disabled={readonly}
              checked={Boolean(value)}
              onChange={(e) => onChange(name, e.target.checked)}
            >
              是
            </Checkbox>
          );
        } else {
          const autoValue = computed[name] ?? value ?? '';
          control = (
            <Input
              readOnly={readonly}
              value={String(autoValue ?? '')}
              onChange={(e) => !readonly && onChange(name, e.target.value)}
              placeholder={readonly ? '由系统自动填充' : '请输入'}
            />
          );
        }

        return (
          <div className="field-form-item" key={name}>
            <label>
              {field.label || name}
              {field.required && <Text type="danger"> *</Text>}
              {readonly && <Tag style={{ marginLeft: 6 }} color="blue">自动</Tag>}
            </label>
            {control}
            {issue && <div className="issue-item" style={{ marginTop: 4 }}>{issue.message}</div>}
            {showTips && field.tip && <Text type="secondary" style={{ fontSize: 11 }}>{field.tip}</Text>}
          </div>
        );
      })}
    </div>
  );
}
