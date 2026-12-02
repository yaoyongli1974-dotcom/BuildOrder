import { isCookieMode, readCookie, request } from './client';
import type { LoginResult, User } from '../types/api';

export const authApi = {
  register: (payload: {
    email: string;
    username: string;
    password: string;
    full_name?: string;
  }) => request<User>('/auth/register', { method: 'POST', body: payload, anonymous: true }),

  login: (username: string, password: string) =>
    request<LoginResult>('/auth/login', {
      method: 'POST',
      body: { username, password, cookie_session: isCookieMode() },
      anonymous: true,
    }),

  refresh: (refreshToken: string) =>
    request<LoginResult>('/auth/refresh', {
      method: 'POST',
      body: { refresh_token: refreshToken },
      anonymous: true,
    }),

  /** Cookie 模式刷新：依赖 HttpOnly refresh Cookie + 双提交 CSRF 头。 */
  refreshCookie: () => {
    const csrf = readCookie('zhuxu_csrf');
    return request<LoginResult>('/auth/refresh', {
      method: 'POST',
      anonymous: true,
      headers: csrf ? { 'X-CSRF-Token': csrf } : undefined,
    });
  },

  logout: () => request<{ message: string }>('/auth/logout', { method: 'POST' }),

  me: () => request<User>('/auth/me'),
};
