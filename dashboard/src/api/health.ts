import { decode, ApiError } from './client'
import { validTraceId } from '../domain'

export const diagnosticNames = ['accepted_spans', 'exported_spans', 'failed_spans', 'dropped_spans',
  'pending_spans', 'export_failures', 'instrumentation_failures'] as const
export interface Delivery { mode:'durable'; pending:number; pending_bytes:number; capacity:number; max_bytes:number; recovered:number; write_failures:number; paused:boolean; last_error:string; retry_after_ms:number }
export const deliveryHelp:Record<string,string>={none:'队列正常；待发送数据会在获得 Collector 确认后移除。',network:'检查网络与 Collector 就绪；队列保留，稍后自动重试。',authentication:'核对本机 Trace 凭证，修正后关闭旧 SDK 并以同一目录/目标重启；不要删除队列。',protocol:'检查 endpoint、代理及 Collector 版本；保留目录，修正后重启。',rejected:'Collector 拒绝部分内容；保留队列并核对映射/版本，勿循环强制重发。',capacity:'队列已达容量，新 Span 可能丢弃；恢复发送或在下次启动合理增加容量。',storage:'检查磁盘空间与目录权限；保留文件，不要直接删除积压。',corrupt:'队列校验失败，已暂停；隔离保留目录并联系维护者恢复。'}
export interface HealthInstance {
  instance_id: string; sequence: number; service_name: string; active_spans: number; active_traces: string[]
  activity_truncated: boolean; health_failures: number; age_ms: number; last_received_at: string
  delivery?: Delivery | null
  state: 'reporting' | 'stale'; diagnostics: Record<typeof diagnosticNames[number], number>
}
export interface HealthList { items: HealthInstance[]; evicted_instances: number; stale_after_ms: number; scope: string }

function count(value: unknown): number {
  if (typeof value !== 'bigint' || value < 0n || value > BigInt(Number.MAX_SAFE_INTEGER)) throw new ApiError('invalid')
  return Number(value)
}
export function decodeHealth(raw: string): HealthList {
  const v = decode(raw) as HealthList
  if (!v || v.scope !== 'collector_process' || !Array.isArray(v.items) || v.items.length > 1024 ||
      count(v.stale_after_ms) !== 45000) throw new ApiError('invalid')
  const seen = new Set<string>()
  const items = v.items.map(row => {
    if (!row || typeof row.instance_id !== 'string' || !validTraceId(row.instance_id) || seen.has(row.instance_id) ||
        typeof row.service_name !== 'string' || !row.service_name || row.service_name.length > 128 ||
        /[\x00-\x1f\x7f]/.test(row.service_name) || typeof row.activity_truncated !== 'boolean' ||
        !Array.isArray(row.active_traces) || row.active_traces.length > 16 ||
        row.active_traces.some(id => typeof id !== 'string' || !validTraceId(id)) ||
        new Set(row.active_traces).size !== row.active_traces.length ||
        typeof row.last_received_at !== 'string' || !Number.isFinite(Date.parse(row.last_received_at)) ||
        !row.diagnostics) throw new ApiError('invalid')
    seen.add(row.instance_id)
    const age_ms = count(row.age_ms), active_spans = count(row.active_spans), sequence = count(row.sequence)
    if (!sequence || row.active_traces.length > active_spans ||
        row.state !== (age_ms >= 45000 ? 'stale' : 'reporting')) throw new ApiError('invalid')
    const diagnostics = Object.fromEntries(diagnosticNames.map(key => [key, count(row.diagnostics[key])])) as HealthInstance['diagnostics']
    if (diagnostics.accepted_spans !== diagnostics.exported_spans + diagnostics.failed_spans + diagnostics.pending_spans) throw new ApiError('invalid')
    let delivery:Delivery|null=null
    if(row.delivery!=null){
      const raw=row.delivery
      if(raw.mode!=='durable'||typeof raw.paused!=='boolean'||!Object.hasOwn(deliveryHelp,raw.last_error))throw new ApiError('invalid')
      delivery={...raw,...Object.fromEntries(['pending','pending_bytes','capacity','max_bytes','recovered','write_failures','retry_after_ms'].map(key=>[key,count(raw[key as keyof Delivery])]))} as Delivery
      if(delivery.pending!==diagnostics.pending_spans||delivery.capacity<1||delivery.capacity>100000||delivery.max_bytes<65536||delivery.max_bytes>1073741824||delivery.pending>delivery.capacity||delivery.pending_bytes>delivery.max_bytes||delivery.retry_after_ms>30000)throw new ApiError('invalid')
    }
    return { ...row, delivery, age_ms, active_spans, sequence, diagnostics, health_failures: count(row.health_failures) }
  })
  return { items, evicted_instances: count(v.evicted_instances), stale_after_ms: 45000, scope: v.scope }
}

export function heartbeatState(row: HealthInstance, elapsedMs: number): string {
  return row.age_ms + Math.max(0, elapsedMs) >= 45000 ? '心跳中断' : '心跳正常'
}
