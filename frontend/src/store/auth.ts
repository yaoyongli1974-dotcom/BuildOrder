import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { LoginResult, User } from '../types/api';

interface AuthState {
  user: User | null;
  accessToken: string | null;
  refreshToken: string | null;
  expiresAt: number | null;
  /** 启动时的会话探测是否完成（Cookie 模式需要先刷新再判定登录态）。 */
  authReady: boolean;
  setTokens: (tokens: Pick<LoginResult, 'access_token' | 'refresh_token' | 'expires_in'>) => void;
  setUser: (user: User | null) => void;
  setAuthReady: (ready: boolean) => void;
  clearAuth: () => void;
  isAuthenticated: () => boolean;
}

// v1.5.2 迁移：旧版本把 access/refresh token 持久化在 localStorage，XSS 可直接窃取。
// 升级后主动删除旧键，新版本只持久化非敏感的 user 展示信息。
if (typeof window !== 'undefined') {
  try {
    window.localStorage.removeItem('zhuxu.auth.v1');
  } catch {
    // 隐私模式/配额异常不应阻断应用启动。
  }
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      user: null,
      accessToken: null,
      refreshToken: null,
      expiresAt: null,
      authReady: true,
      setTokens: ({ access_token, refresh_token, expires_in }) =>
        set({
          accessToken: access_token || null,
          refreshToken: refresh_token || null,
          expiresAt: access_token ? Date.now() + expires_in * 1000 : null,
        }),
      setUser: (user) => set({ user }),
      setAuthReady: (authReady) => set({ authReady }),
      clearAuth: () =>
        set({ user: null, accessToken: null, refreshToken: null, expiresAt: null }),
      isAuthenticated: () => Boolean(get().user || get().accessToken),
    }),
    {
      name: 'zhuxu.auth.v2',
      partialize: (state) => ({ user: state.user }),
    },
  ),
);
