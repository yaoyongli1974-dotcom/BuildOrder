import { request, requestBlob } from './client';
import type { Attachment, AuditLog, ExportJob, Page } from '../types/api';

export const exportsApi = {
  create: (documentId: string, type: 'pdf' | 'xlsx') =>
    request<ExportJob>(`/documents/${documentId}/export/${type}`, { method: 'POST' }),

  download: (exportId: string) => requestBlob(`/exports/${exportId}`),
};

export const attachmentsApi = {
  list: (documentId: string) => request<Attachment[]>(`/documents/${documentId}/attachments`),

  upload: (documentId: string, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<Attachment>(`/documents/${documentId}/attachments`, {
      method: 'POST',
      body: form,
    });
  },

  download: (attachmentId: string) => requestBlob(`/attachments/${attachmentId}/download`),

  remove: (attachmentId: string) =>
    request<{ message: string }>(`/attachments/${attachmentId}`, { method: 'DELETE' }),
};

export const auditApi = {
  list: (projectId: string, params: { action?: string; page?: number; page_size?: number } = {}) => {
    const search = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== '') search.set(key, String(value));
    });
    const qs = search.toString();
    return request<Page<AuditLog>>(
      `/projects/${projectId}/audit-logs${qs ? `?${qs}` : ''}`,
    );
  },
};

/** 本地偏好设置：不依赖后端用户修改接口，真实持久化到浏览器 */
export interface Preferences {
  theme: 'light' | 'dark';
  compact: boolean;
  autosaveSeconds: number;
  showFieldTips: boolean;
}

export const DEFAULT_PREFERENCES: Preferences = {
  theme: 'light',
  compact: false,
  autosaveSeconds: 3,
  showFieldTips: true,
};

const PREF_KEY = 'zhuxu.preferences.v1';

export const preferences = {
  read(): Preferences {
    try {
      const raw = localStorage.getItem(PREF_KEY);
      return raw ? { ...DEFAULT_PREFERENCES, ...JSON.parse(raw) } : { ...DEFAULT_PREFERENCES };
    } catch {
      return { ...DEFAULT_PREFERENCES };
    }
  },
  write(value: Preferences) {
    localStorage.setItem(PREF_KEY, JSON.stringify(value));
    window.dispatchEvent(new Event('zhuxu:preferences'));
  },
  clearDrafts() {
    Object.keys(localStorage)
      .filter((key) => key.startsWith('zhuxu.draft.'))
      .forEach((key) => localStorage.removeItem(key));
  },
  draftCount() {
    return Object.keys(localStorage).filter((key) => key.startsWith('zhuxu.draft.')).length;
  },
};
