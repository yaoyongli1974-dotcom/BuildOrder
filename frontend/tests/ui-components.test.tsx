import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { PageHeader, StatusTag } from '../src/components/ui';

describe('通用 UI 组件', () => {
  it('状态标签映射为中文', () => {
    const { rerender } = render(<StatusTag status="active" />);
    expect(screen.getByText('进行中')).toBeInTheDocument();
    rerender(<StatusTag status="completed" />);
    expect(screen.getByText('已完成')).toBeInTheDocument();
    rerender(<StatusTag status="unknown-state" />);
    expect(screen.getByText('unknown-state')).toBeInTheDocument();
  });

  it('页头支持富文本副标题与附加操作', () => {
    render(
      <MemoryRouter>
        <PageHeader
          title="资料预览"
          subtitle={<span>版本 V2 · 模板 A</span>}
          extra={<button type="button">打印</button>}
        />
      </MemoryRouter>,
    );
    expect(screen.getByRole('heading', { name: '资料预览' })).toBeInTheDocument();
    expect(screen.getByText('版本 V2 · 模板 A')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '打印' })).toBeInTheDocument();
  });
});
