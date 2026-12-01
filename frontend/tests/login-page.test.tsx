import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LoginPage } from '../src/pages/Login';
import { useAuthStore } from '../src/store/auth';
import { authApi } from '../src/api/auth';

vi.mock('../src/api/auth', () => ({
  authApi: {
    login: vi.fn(),
    me: vi.fn(),
    register: vi.fn(),
    logout: vi.fn(),
  },
}));

function renderLogin() {
  return render(
    <MemoryRouter initialEntries={['/login']}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/" element={<div>dashboard-page</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  useAuthStore.getState().clearAuth();
  vi.clearAllMocks();
});

describe('登录页', () => {
  it('空表单提交给出必填提示，不调用接口', async () => {
    const user = userEvent.setup();
    renderLogin();
    await user.click(screen.getByRole('button', { name: /登\s*录/ }));
    expect(await screen.findByText('请输入用户名')).toBeInTheDocument();
    expect(await screen.findByText('请输入密码')).toBeInTheDocument();
    expect(authApi.login).not.toHaveBeenCalled();
  });

  it('登录成功后写入令牌并跳转工作台', async () => {
    vi.mocked(authApi.login).mockResolvedValue({
      access_token: 'access-1',
      refresh_token: 'refresh-1',
      token_type: 'bearer',
      expires_in: 1800,
    });
    vi.mocked(authApi.me).mockResolvedValue({
      id: 'u1',
      email: 'admin@example.com',
      username: 'admin',
      full_name: '管理员',
      role: 'system_admin',
      is_active: true,
    });

    const user = userEvent.setup();
    renderLogin();
    await user.type(screen.getByPlaceholderText('请输入用户名'), 'admin');
    await user.type(screen.getByPlaceholderText('请输入密码'), 'StrongPass123!');
    await user.click(screen.getByRole('button', { name: /登\s*录/ }));

    expect(await screen.findByText('dashboard-page')).toBeInTheDocument();
    expect(useAuthStore.getState().accessToken).toBe('access-1');
    expect(useAuthStore.getState().user?.username).toBe('admin');
    await waitFor(() => expect(authApi.login).toHaveBeenCalledWith('admin', 'StrongPass123!'));
  });
});
