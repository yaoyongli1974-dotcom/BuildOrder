import { describe, expect, it } from 'vitest';
import { useAuthStore } from '../src/store/auth';
import type { User } from '../src/types/api';

const user = {
  id: 'u1',
  email: 'admin@example.com',
  username: 'admin',
  full_name: '管理员',
  role: 'system_admin',
  is_active: true,
} as User;

describe('登录状态 store', () => {
  it('保存令牌并计算有效期', () => {
    const before = Date.now();
    useAuthStore.getState().setTokens({
      access_token: 'access-token',
      refresh_token: 'refresh-token',
      expires_in: 120,
    });
    const state = useAuthStore.getState();
    expect(state.accessToken).toBe('access-token');
    expect(state.refreshToken).toBe('refresh-token');
    expect(state.expiresAt).toBeGreaterThanOrEqual(before + 119_000);
    expect(state.expiresAt).toBeLessThanOrEqual(Date.now() + 121_000);
    expect(state.isAuthenticated()).toBe(true);
  });

  it('持久化到 localStorage 并清除', () => {
    useAuthStore.getState().setTokens({
      access_token: 'access-token',
      refresh_token: 'refresh-token',
      expires_in: 60,
    });
    useAuthStore.getState().setUser(user);

    const stored = JSON.parse(localStorage.getItem('zhuxu.auth.v1') || '{}');
    expect(stored.state.accessToken).toBe('access-token');
    expect(stored.state.user.username).toBe('admin');

    useAuthStore.getState().clearAuth();
    expect(useAuthStore.getState().isAuthenticated()).toBe(false);
    expect(useAuthStore.getState().user).toBeNull();
  });
});
