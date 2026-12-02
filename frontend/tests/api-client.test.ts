import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  ApiException,
  getErrorMessage,
  request,
} from '../src/api/client';
import { useAuthStore } from '../src/store/auth';

const originalFetch = globalThis.fetch;

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

afterEach(() => {
  useAuthStore.getState().clearAuth();
  document.cookie = 'zhuxu_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/';
  vi.stubGlobal('fetch', originalFetch);
});

describe('API 客户端', () => {
  it('请求自动携带 Bearer 令牌并解析 JSON', async () => {
    useAuthStore.getState().setTokens({
      access_token: 'access-1',
      refresh_token: 'refresh-1',
      expires_in: 60,
    });
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ ok: true }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await request<{ ok: boolean }>('/projects');

    expect(result).toEqual({ ok: true });
    const [, init] = fetchMock.mock.calls[0];
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer access-1');
  });

  it('匿名请求不携带令牌', async () => {
    useAuthStore.getState().setTokens({
      access_token: 'access-1',
      refresh_token: 'refresh-1',
      expires_in: 60,
    });
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ access_token: 'new' }));
    vi.stubGlobal('fetch', fetchMock);

    await request('/auth/login', { anonymous: true, method: 'POST', body: { username: 'a' } });

    const [, init] = fetchMock.mock.calls[0];
    expect(new Headers(init.headers).get('Authorization')).toBeNull();
    expect(init.body).toBe(JSON.stringify({ username: 'a' }));
  });

  it('把后端统一错误结构转换为 ApiException', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        jsonResponse(
          {
            error: {
              code: 'VERSION_CONFLICT',
              message: '资料已被他人修改',
              details: { server_version: 3 },
              request_id: 'req-9',
              status_code: 409,
            },
          },
          409,
        ),
      ),
    );

    await expect(request('/documents/1/save', { body: {} })).rejects.toMatchObject({
      status: 409,
      code: 'VERSION_CONFLICT',
      message: '资料已被他人修改',
      requestId: 'req-9',
    });
  });

  it('网络异常返回可读错误而不是原始异常', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('ECONNREFUSED')));

    await expect(request('/health')).rejects.toMatchObject({
      status: 0,
      code: 'NETWORK_ERROR',
      message: '无法连接服务器，请检查网络后重试',
    });
  });

  it('Cookie 模式写请求携带双提交 CSRF 令牌与 credentials', async () => {
    document.cookie = 'zhuxu_csrf=csrf-abc; path=/';
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ ok: true }));
    vi.stubGlobal('fetch', fetchMock);

    await request('/projects', { method: 'POST', body: { name: 'P' } });

    const [, init] = fetchMock.mock.calls[0];
    expect(init.credentials).toBe('include');
    expect(new Headers(init.headers).get('X-CSRF-Token')).toBe('csrf-abc');
  });

  it('Cookie 会话 access 过期时用 HttpOnly refresh Cookie 刷新并重试一次', async () => {
    document.cookie = 'zhuxu_csrf=csrf-abc; path=/';
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ error: { code: 'INVALID_TOKEN', message: '过期' } }, 401))
      .mockResolvedValueOnce(jsonResponse({ access_token: '', refresh_token: '', expires_in: 1800 }))
      .mockResolvedValueOnce(jsonResponse({ ok: true }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await request<{ ok: boolean }>('/projects');

    expect(result).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    const [refreshUrl, refreshInit] = fetchMock.mock.calls[1];
    expect(String(refreshUrl)).toContain('/auth/refresh');
    expect(refreshInit.credentials).toBe('include');
    expect(refreshInit.body).toBeUndefined();
    expect(new Headers(refreshInit.headers).get('X-CSRF-Token')).toBe('csrf-abc');
  });

  it('无 error 包装时仍生成稳定错误码', () => {
    const err = ApiException.from(500, null);
    expect(err.code).toBe('HTTP_500');
    expect(err.message).toBe('请求失败（500）');
    expect(getErrorMessage(err)).toBe('请求失败（500）');
    expect(getErrorMessage(new Error('boom'))).toBe('boom');
    expect(getErrorMessage(undefined)).toBe('发生未知错误');
  });
});
