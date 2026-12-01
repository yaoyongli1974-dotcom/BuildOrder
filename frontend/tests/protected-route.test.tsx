import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { ProtectedRoute } from '../src/components/ProtectedRoute';
import { useAuthStore } from '../src/store/auth';
import type { User } from '../src/types/api';

function makeUser(role: string): User {
  return {
    id: 'u1',
    email: 'x@example.com',
    username: 'x',
    full_name: 'X',
    role,
    is_active: true,
  };
}

function renderProtected(adminOnly = false) {
  return render(
    <MemoryRouter initialEntries={['/secret']}>
      <Routes>
        <Route path="/login" element={<div>login-page</div>} />
        <Route path="/" element={<div>home-page</div>} />
        <Route element={<ProtectedRoute adminOnly={adminOnly} />}>
          <Route path="/secret" element={<div>secret-content</div>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

describe('受保护路由', () => {
  it('未登录跳转到登录页', () => {
    useAuthStore.getState().clearAuth();
    renderProtected();
    expect(screen.getByText('login-page')).toBeInTheDocument();
    expect(screen.queryByText('secret-content')).not.toBeInTheDocument();
  });

  it('普通成员不能进入管理员路由', () => {
    useAuthStore.getState().setTokens({
      access_token: 'a',
      refresh_token: 'r',
      expires_in: 60,
    });
    useAuthStore.getState().setUser(makeUser('viewer'));
    renderProtected(true);
    expect(screen.getByText('home-page')).toBeInTheDocument();
  });

  it('已登录成员可进入业务路由', () => {
    useAuthStore.getState().setTokens({
      access_token: 'a',
      refresh_token: 'r',
      expires_in: 60,
    });
    useAuthStore.getState().setUser(makeUser('editor'));
    renderProtected();
    expect(screen.getByText('secret-content')).toBeInTheDocument();
  });
});
