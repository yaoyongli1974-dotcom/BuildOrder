import { useAuthStore } from '../store/auth';

export const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api/v1';

/** 浏览器默认使用 HttpOnly Cookie 会话；VITE_AUTH_MODE=bearer 可回退到纯 Bearer。 */
export function isCookieMode(): boolean {
  return import.meta.env.VITE_AUTH_MODE !== 'bearer';
}

export interface ApiErrorPayload {
  error?: {
    code: string;
    message: string;
    details?: unknown;
    request_id?: string;
    status_code?: number;
  };
}

/** 统一的 API 异常，保留错误码、详情和 request_id 供 UI 展示 */
export class ApiException extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;
  readonly requestId?: string;

  constructor(status: number, code: string, message: string, details?: unknown, requestId?: string) {
    super(message);
    this.name = 'ApiException';
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
  }

  static from(status: number, payload: ApiErrorPayload | null): ApiException {
    const e = payload?.error;
    return new ApiException(
      status,
      e?.code || `HTTP_${status}`,
      e?.message || `请求失败（${status}）`,
      e?.details,
      e?.request_id,
    );
  }
}

export interface RequestOptions extends Omit<RequestInit, 'body'> {
  body?: unknown;
  /** 跳过 Bearer 令牌（登录/注册/刷新接口使用） */
  anonymous?: boolean;
  /** 内部标记：刷新后重试，避免死循环 */
  _retried?: boolean;
}

function buildUrl(path: string): string {
  if (/^https?:\/\//.test(path)) return path;
  return `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;
}

function parsePayload(text: string): unknown {
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

export function readCookie(name: string): string | null {
  if (typeof document === 'undefined') return null;
  const prefix = `${name}=`;
  for (const part of document.cookie.split(';')) {
    const item = part.trim();
    if (item.startsWith(prefix)) return decodeURIComponent(item.slice(prefix.length));
  }
  return null;
}

function csrfHeaders(): Record<string, string> {
  const token = readCookie('zhuxu_csrf');
  return token ? { 'X-CSRF-Token': token } : {};
}

function isUnsafe(method: string): boolean {
  return ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method.toUpperCase());
}

// 单飞刷新：并发 401 只触发一次 refresh
let refreshPromise: Promise<boolean> | null = null;

/** 显式刷新会话：Cookie 模式不接触任何令牌明文，Bearer 模式保留原有轮换行为。 */
export async function refreshSession(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      const cookieMode = isCookieMode();
      const refreshToken = useAuthStore.getState().refreshToken;
      if (!cookieMode && !refreshToken) return false;
      try {
        const res = await fetch(buildUrl('/auth/refresh'), {
          method: 'POST',
          credentials: 'include',
          headers: {
            'Content-Type': 'application/json',
            ...(cookieMode ? csrfHeaders() : {}),
          },
          body: cookieMode ? undefined : JSON.stringify({ refresh_token: refreshToken }),
        });
        if (!res.ok) return false;
        const data = (await res.json()) as {
          access_token: string;
          refresh_token: string;
          expires_in: number;
        };
        // Cookie 模式响应不含令牌明文，HttpOnly Cookie 已由浏览器保存。
        if (!cookieMode) {
          useAuthStore.getState().setTokens({
            access_token: data.access_token,
            refresh_token: data.refresh_token,
            expires_in: data.expires_in,
          });
        }
        return true;
      } catch {
        return false;
      }
    })().finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, anonymous, _retried, headers: customHeaders, ...rest } = options;
  const method = (rest.method || 'GET').toString().toUpperCase();
  const cookieMode = isCookieMode();
  const headers = new Headers(customHeaders);
  const state = useAuthStore.getState();
  const token = anonymous ? undefined : state.accessToken;
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (cookieMode && !anonymous && isUnsafe(method)) {
    for (const [key, value] of Object.entries(csrfHeaders())) headers.set(key, value);
  }
  let serializedBody: BodyInit | undefined;
  if (body instanceof FormData) {
    serializedBody = body;
  } else if (body !== undefined) {
    headers.set('Content-Type', 'application/json');
    serializedBody = JSON.stringify(body);
  }

  let res: Response;
  try {
    res = await fetch(buildUrl(path), {
      ...rest,
      headers,
      credentials: 'include',
      body: serializedBody,
    });
  } catch (e) {
    throw new ApiException(0, 'NETWORK_ERROR', '无法连接服务器，请检查网络后重试', String(e));
  }

  const canRefresh = res.status === 401 && !anonymous && !_retried && !path.startsWith('/auth/');
  if (canRefresh && (!cookieMode || Boolean(token))) {
    const ok = await refreshSession();
    if (ok) return request<T>(path, { ...options, _retried: true });
    useAuthStore.getState().clearAuth();
  } else if (res.status === 401 && !anonymous && !_retried) {
    // Cookie 模式下 access Cookie 过期时，先刷新再重试一次。
    const ok = await refreshSession();
    if (ok) return request<T>(path, { ...options, _retried: true });
    useAuthStore.getState().clearAuth();
  }

  const payload = parsePayload(await res.text()) as ApiErrorPayload | null;
  if (!res.ok) throw ApiException.from(res.status, payload);
  return payload as T;
}

/** 下载二进制文件（携带认证头或 Cookie），返回 Blob 与服务端文件名 */
export async function requestBlob(path: string, init?: RequestInit): Promise<{ blob: Blob; fileName: string }> {
  const headers = new Headers(init?.headers);
  const token = useAuthStore.getState().accessToken;
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const res = await fetch(buildUrl(path), { ...init, headers, credentials: 'include' });
  if (!res.ok) {
    const payload = parsePayload(await res.text()) as ApiErrorPayload | null;
    throw ApiException.from(res.status, payload);
  }
  const blob = await res.blob();
  const disposition = res.headers.get('content-disposition') || '';
  const match = /(?:filename\*=UTF-8''|filename="?)([^";]+)/i.exec(disposition);
  const fileName = match ? decodeURIComponent(match[1].trim()) : 'download';
  return { blob, fileName };
}

export function getErrorMessage(err: unknown): string {
  if (err instanceof ApiException) return err.message;
  if (err instanceof Error) return err.message;
  return '发生未知错误';
}
