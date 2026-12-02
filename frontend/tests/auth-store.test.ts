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
  it('保存会话令牌并计算有效期', () => {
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

  it('只在内存保存令牌，不把令牌写入 localStorage', () => {
    useAuthStore.getState().setTokens({
      access_token: 'access-token',
      refresh_token: 'refresh-token',
      expires_in: 60,
    });
    useAuthStore.getState().setUser(user);

    const stored = JSON.parse(localStorage.getItem('zhuxu.auth.v2') || '{}');
    expect(stored.state.accessToken).toBeUndefined();
    expect(stored.state.refreshToken).toBeUndefined();
    expect(stored.state.user.username).toBe('admin');
    // 旧版本键必须被主动清除，避免升级后仍残留可被 XSS 读取的令牌。
    expect(localStorage.getItem('zhuxu.auth.v1')).toBeNull();

    useAuthStore.getState().clearAuth();
    expect(useAuthStore.getState().isAuthenticated()).toBe(false);
    expect(useAuthStore.getState().user).toBeNull();
  });

  it('Cookie 会话可以仅凭 user 判定已登录', () => {
    useAuthStore.getState().clearAuth();
    useAuthStore.getState().setUser(user);
    expect(useAuthStore.getState().isAuthenticated()).toBe(true);
  });
});
