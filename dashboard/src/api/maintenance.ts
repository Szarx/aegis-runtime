import { ApiError, decode } from './client'

export const maintenancePath = '/api/v1/maintenance'

export const storageLabels = {
  ready: '可维护',
  uninitialized: '尚未初始化',
  migration_required: '需要迁移',
  unsupported_schema: '版本不兼容',
  schema_incomplete: '表结构不完整',
  database_unavailable: '数据库不可用',
  recovery_read_only: '只读恢复副本',
} as const

export const storageHelp: Record<keyof typeof storageLabels, string> = {
  ready: '可在本机终端检查数据范围、备份或预览清理。',
  uninitialized: '确认连接目标，再从 Collector 主机初始化数据库。',
  migration_required: '先核对目标和备份，再按部署手册升级 Collector 及数据库。',
  unsupported_schema: '确认 Collector 与数据库版本匹配。保留现有数据，暂停执行维护命令。',
  schema_incomplete: '请从 Collector 主机检查表结构和 PostgreSQL 权限。',
  database_unavailable: '确认 PostgreSQL 正在运行，并核对 Collector 的数据库连接和读权限。',
  recovery_read_only: '可查询恢复时的记录。副本禁用遥测写入、审批领取和数据清理。',
}

function invalid(): never { throw new ApiError('invalid') }
function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return invalid()
  return value as Record<string, unknown>
}
function integer(value: unknown, min = 0n) {
  if (typeof value !== 'bigint' || value < min || value > 9223372036854775807n) return invalid()
  return value
}
function versions(value: unknown): string[] {
  if (!Array.isArray(value) || value.length > 100) return invalid()
  return value.map(item => integer(item).toString())
}
function instant(value: unknown) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/.test(value) || !Number.isFinite(Date.parse(value))) return invalid()
  return value
}
function receipt(value: unknown) {
  const { id, cutoff, applied_at, trace_count, span_count } = object(value)
  if (typeof id !== 'string' || !/^[a-f0-9-]{36}$/.test(id)) return invalid()
  const traces = integer(trace_count, 1n), spans = integer(span_count, traces)
  return { id, cutoff: instant(cutoff), appliedAt: instant(applied_at), traces, spans }
}

export function decodeMaintenance(raw: string) {
  const v = object(decode(raw)), status = v.status
  if (typeof status !== 'string' || !Object.hasOwn(storageLabels, status)) return invalid()
  const bytes = v.span_storage_bytes === null ? null : integer(v.span_storage_bytes)
  const restoredAt = v.restored_at === null ? null : instant(v.restored_at)
  if ((status === 'recovery_read_only') !== (restoredAt !== null)) return invalid()
  return {
    status: status as keyof typeof storageLabels,
    applied: versions(v.applied_versions), expected: versions(v.expected_versions), bytes,
    oldest: v.oldest_received_at === null ? null : instant(v.oldest_received_at),
    restoredAt, last: v.last_retention === null ? null : receipt(v.last_retention),
  }
}

export type StorageSummary = ReturnType<typeof decodeMaintenance>

export function storageError(error: unknown) {
  if (error instanceof ApiError) {
    return error.kind === 'missing' ? '当前 Collector 尚未提供数据维护接口，请检查部署版本。' : error.message
  }
  return '无法读取存储状态，请重试。'
}
