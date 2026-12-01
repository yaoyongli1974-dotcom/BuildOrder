import { request } from './client';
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
      body: { username, password },
      anonymous: true,
    }),

  refresh: (refreshToken: string) =>
    request<LoginResult>('/auth/refresh', {
      method: 'POST',
      body: { refresh_token: refreshToken },
      anonymous: true,
    }),

  logout: () => request<{ message: string }>('/auth/logout', { method: 'POST' }),

  me: () => request<User>('/auth/me'),
};
