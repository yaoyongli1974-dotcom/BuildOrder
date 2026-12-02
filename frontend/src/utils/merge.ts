/** v1.5.2 保存冲突三方合并：只自动合并“双方改动不重叠”的字段。
 *
 * 输入为同一份资料的三个快照：
 * - base：本地编辑开始时的服务端版本；
 * - local：当前本地编辑结果；
 * - server：409 响应中的服务端最新版本。
 *
 * 任何字段/cell 被双方以不同值修改都记为冲突，绝不自动覆盖；
 * 调用方必须让用户选择重新加载、合并保存或显式强制覆盖。
 */
export interface MergeSnapshot {
  data: Record<string, unknown>;
  cells: Record<string, unknown>;
}

export interface MergeResult {
  merged: MergeSnapshot;
  conflicts: string[];
}

function canonical(value: unknown): string {
  if (value === null || typeof value !== 'object') return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  const record = value as Record<string, unknown>;
  return `{${Object.keys(record).sort().map((key) => `${JSON.stringify(key)}:${canonical(record[key])}`).join(',')}}`;
}

function same(a: unknown, b: unknown): boolean {
  return canonical(a) === canonical(b);
}

function mergeRecord(
  base: Record<string, unknown> | undefined,
  local: Record<string, unknown> | undefined,
  server: Record<string, unknown> | undefined,
  prefix: string,
  conflicts: string[],
): Record<string, unknown> {
  const b = base || {};
  const l = local || {};
  const s = server || {};
  const merged: Record<string, unknown> = {};
  const keys = new Set([...Object.keys(b), ...Object.keys(l), ...Object.keys(s)]);
  for (const key of keys) {
    const localChanged = !same(l[key], b[key]);
    const serverChanged = !same(s[key], b[key]);
    if (localChanged && serverChanged && !same(l[key], s[key])) {
      conflicts.push(`${prefix}${key}`);
      // 冲突字段保留服务端值，避免任何形式的静默覆盖。
      merged[key] = s[key];
    } else {
      merged[key] = localChanged ? l[key] : s[key];
    }
  }
  return merged;
}

export function mergeSnapshots(
  base: MergeSnapshot,
  local: MergeSnapshot,
  server: MergeSnapshot,
): MergeResult {
  const conflicts: string[] = [];
  return {
    merged: {
      data: mergeRecord(base.data, local.data, server.data, '', conflicts),
      cells: mergeRecord(base.cells, local.cells, server.cells, 'cells.', conflicts),
    },
    conflicts,
  };
}
