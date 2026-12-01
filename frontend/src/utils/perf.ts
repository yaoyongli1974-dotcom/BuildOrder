/** 前端性能采集：浏览器真实渲染/交互指标，非纯函数基准。 */
export interface PerfEvent {
  name: string;
  at: number;
  durationMs?: number;
  detail?: Record<string, unknown>;
}

declare global {
  interface Window {
    __ZHUXU_PERF__?: PerfEvent[];
    __ZHUXU_PERF_ENABLED__?: boolean;
  }
}

const MAX_EVENTS = 300;

export function perfEnabled(): boolean {
  if (typeof window === 'undefined') return false;
  if (window.__ZHUXU_PERF_ENABLED__) return true;
  try {
    return window.localStorage.getItem('zhuxu:perf') === '1';
  } catch {
    return false;
  }
}

export function recordPerf(name: string, detail?: Record<string, unknown>, durationMs?: number): void {
  if (typeof window === 'undefined') return;
  const event: PerfEvent = { name, at: Date.now(), durationMs, detail };
  const list = window.__ZHUXU_PERF__ || [];
  list.push(event);
  if (list.length > MAX_EVENTS) list.splice(0, list.length - MAX_EVENTS);
  window.__ZHUXU_PERF__ = list;
  if (perfEnabled()) {
    // 仅开发诊断显式开启；生产默认不输出，避免日志噪声。
    console.debug('[zhuxu-perf]', name, durationMs ?? '', detail ?? '');
  }
}

export async function measurePerf<T>(
  name: string,
  fn: () => Promise<T>,
  detail?: Record<string, unknown>,
): Promise<T> {
  const start = typeof performance !== 'undefined' ? performance.now() : Date.now();
  try {
    return await fn();
  } finally {
    const end = typeof performance !== 'undefined' ? performance.now() : Date.now();
    recordPerf(name, detail, end - start);
  }
}

export function observeLongTasks(): () => void {
  if (typeof window === 'undefined' || typeof PerformanceObserver === 'undefined') {
    return () => undefined;
  }
  let observer: PerformanceObserver | undefined;
  try {
    observer = new PerformanceObserver((list) => {
      list.getEntries().forEach((entry) => {
        recordPerf('longtask', { entryType: entry.entryType }, entry.duration);
      });
    });
    observer.observe({ entryTypes: ['longtask'] });
  } catch {
    return () => undefined;
  }
  return () => observer?.disconnect();
}

export function perfSnapshot(): PerfEvent[] {
  if (typeof window === 'undefined') return [];
  return [...(window.__ZHUXU_PERF__ || [])];
}
