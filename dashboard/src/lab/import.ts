import { decode, decodeSpan } from '../api/client'
import type { Span, TraceDetail, TraceSummary } from '../api/types'
import { validTraceId } from '../domain'
import { receivedSignal } from '../trajectory'

export const maxBytes = 4 * 1024 * 1024
export const maxSpans = 500
const versions = new Map([
  ['aegis.span.v1', 'aegis.genai.v1'], ['aegis.span.v2', 'aegis.genai.v2'],
  ['aegis.span.v3', 'aegis.graph.v1'], ['aegis.span.v4', 'aegis.governance.v1'],
  ['aegis.span.v5', 'aegis.governance.v2'],
])
const fields = 'schema_version trace_id span_id parent_span_id name kind start_time_unix_nano end_time_unix_nano status resource scope attributes events'
const base = 'gen_ai.operation.name gen_ai.agent.name aegis.mapping.version error.type'
const tool = 'gen_ai.tool.name aegis.tool.permission'
const governance = 'aegis.action.id aegis.subject.id aegis.policy.revision aegis.decision.rule_id aegis.decision.effect aegis.decision.reason aegis.action.outcome'
const extras: Record<string, string> = {
  'aegis.genai.v1': tool,
  'aegis.genai.v2': 'gen_ai.provider.name gen_ai.request.model gen_ai.response.model aegis.call.api aegis.call.mode aegis.call.outcome gen_ai.usage.input_tokens gen_ai.usage.output_tokens',
  'aegis.graph.v1': 'aegis.graph.mode aegis.graph.outcome',
  'aegis.governance.v1': tool + ' ' + governance,
  'aegis.governance.v2': tool + ' ' + governance + ' aegis.approval.phase',
}
export class ImportError extends Error {}

function check(valid: unknown): asserts valid {
  if (!valid) throw new Error('invalid')
}
function keys(value: unknown, allowed: string): asserts value is Record<string, unknown> {
  check(value && Object.getPrototypeOf(value) === Object.prototype)
  const names = allowed.split(' ')
  check(Object.keys(value as object).every(key => names.includes(key)))
}
const spanId = (s: string) => /^[0-9a-f]{16}$/.test(s) && !/^0+$/.test(s)
const label = (s: unknown) => typeof s === 'string' && !!s.trim() && s.length <= 512

function parseLine(line: string) {
  check(line.length <= 32768)
  const row = decode(line)
  keys(row, fields)
  const mapping = versions.get(String(row.schema_version))
  check(mapping && typeof row.schema_version === 'string')
  keys(row.scope, 'name version')
  keys(row.resource, 'service.name telemetry.sdk.name telemetry.sdk.language telemetry.sdk.version')
  keys(row.attributes, base + ' ' + extras[mapping])
  check(row.scope.name === 'aegis' && label(row.resource['service.name']))
  check(Array.isArray(row.events) && row.events.length <= 128)
  for (const event of row.events) {
    keys(event, 'name time_unix_nano attributes')
    keys(event.attributes, 'exception.type')
    check(event.name === 'exception' && label(event.attributes['exception.type']))
  }
  const a = row.attributes
  check(a['aegis.mapping.version'] === mapping)
  const s = decodeSpan({ ...row, operation: a['gen_ai.operation.name'],
    service_name: row.resource['service.name'], agent_name: a['gen_ai.agent.name'] ?? null })
  check(validTraceId(s.trace_id) && spanId(s.span_id) && (s.parent_span_id === null || spanId(s.parent_span_id)))
  check(s.start_time_unix_nano <= s.end_time_unix_nano && label(s.name))
  check((s.operation === 'chat') === (mapping === 'aegis.genai.v2'))
  if (s.operation === 'execute_tool') check(label(a['gen_ai.tool.name']))
  if (s.operation === 'invoke_agent') check(label(s.agent_name))
  if (mapping === 'aegis.graph.v1') check(s.operation === 'invoke_agent' &&
    ['completed', 'closed', 'cancelled', 'error'].includes(String(a['aegis.graph.outcome'])))
  if (mapping.startsWith('aegis.governance.')) {
    check(s.operation === 'execute_tool' && validTraceId(String(a['aegis.action.id'])))
    const effect = a['aegis.decision.effect'], phase = a['aegis.approval.phase'], outcome = a['aegis.action.outcome']
    if (mapping === 'aegis.governance.v2') check(effect === 'require_approval' && (phase === 'request' || phase === 'execute'))
    else check(effect === 'allow' || effect === 'deny')
    check(effect === 'deny' ? outcome === 'denied' :
      outcome === 'error' || outcome === 'cancelled' || outcome === (phase === 'request' ? 'awaiting_approval' : 'completed'))
  }
  return s
}

export function chronological(a: Span, b: Span) {
  return a.start_time_unix_nano === b.start_time_unix_nano ? a.span_id.localeCompare(b.span_id) :
    a.start_time_unix_nano < b.start_time_unix_nano ? -1 : 1
}

export function detail(spans: Span[]): TraceDetail {
  const sorted = spans.slice().sort(chronological)
  const start = sorted[0].start_time_unix_nano
  const end = sorted.reduce((max, s) => s.end_time_unix_nano > max ? s.end_time_unix_nano : max, start)
  const ids = new Set(spans.map(s => s.span_id))
  const missing = sorted.flatMap(s => s.parent_span_id && !ids.has(s.parent_span_id) ? [s.parent_span_id] : [])
  const roots = sorted.filter(s => s.parent_span_id === null)
  const graph = roots.length === 1 ? roots[0].attributes['aegis.graph.outcome'] : undefined
  return { spans: sorted, missing_parent_ids: [...new Set(missing)], trace: {
    trace_id: sorted[0].trace_id, start_time_unix_nano: start, end_time_unix_nano: end, duration_ns: end - start,
    agent_names: [...new Set(sorted.flatMap(s => s.agent_name ? [s.agent_name] : []))],
    span_count: spans.length, status: spans.some(s => s.status === 'ERROR') ? 'ERROR' : 'UNSET',
    governance_signal: receivedSignal(sorted), graph_outcome: graph as TraceSummary['graph_outcome'],
  } }
}

export function importRuns(bytes: Uint8Array): TraceDetail[] {
  if (bytes.length > maxBytes) throw new ImportError('文件超过 4 MiB，请按完整 Trace 拆分。')
  let text: string
  try { text = new TextDecoder('utf-8', { fatal: true }).decode(bytes) }
  catch { throw new ImportError('请使用 UTF-8 编码的 SDK JSONL。') }
  const groups = new Map<string, Map<string, Span>>()
  let count = 0, start = 0, number = 0
  while (start < text.length) {
    const end = text.indexOf('\n', start)
    const line = text.slice(start, end < 0 ? text.length : end)
    start = end < 0 ? text.length : end + 1
    number++
    if (!line.trim()) continue
    if (++count > 2000) throw new ImportError('每份文件最多 2,000 个节点。')
    let s: Span
    try { s = parseLine(line) }
    catch { throw new ImportError('第 ' + number + ' 行无效。请检查 SDK JSONL 格式、版本和字段。') }
    const group = groups.get(s.trace_id) ?? new Map<string, Span>()
    if (group.has(s.span_id)) throw new ImportError('第 ' + number + ' 行节点 ID 重复。')
    group.set(s.span_id, s)
    groups.set(s.trace_id, group)
    if (group.size > maxSpans || groups.size > 200) throw new ImportError('最多 200 条 Trace，每条最多 500 个节点。')
  }
  if (!groups.size) throw new ImportError('文件中没有运行记录。')
  return [...groups.values()].map(g => detail([...g.values()])).sort((a,b) =>
    Number(a.trace.start_time_unix_nano - b.trace.start_time_unix_nano))
}
