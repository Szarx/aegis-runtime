import type { Span, TraceDetail } from '../api/types'
import { buildTree, spanOutcome } from '../domain'
import { rankCalls } from '../callDuration'
import { chronological } from './import'
import { summarizeUsage } from '../usage'

export type Finding = {
  kind: 'denied' | 'request' | 'failure' | 'repeat' | 'retry' | 'slow' | 'usage'
  spans: Span[]
}

/** Group evidence, never infer arguments or cause. Trace times are wall clock. */
export function diagnose(run: TraceDetail) {
  const spans = run.spans.filter(s => s.trace_id === run.trace.trace_id).sort(chronological)
  const connected = new Set<string>()
  for (const {span,relation} of buildTree(spans)) {
    if (relation === 'normal' && (!span.parent_span_id || connected.has(span.parent_span_id))) connected.add(span.span_id)
  }
  const incomplete = connected.size !== spans.length || run.missing_parent_ids.length > 0
  const denied: Span[] = [], requests: Span[] = [], failed: Span[] = [], gaps: Span[] = []
  const retries: Span[] = [], repeated: Span[][] = []
  const previous = new Map<string, Span[]>()
  const occupiedUntil = new Map<string, bigint>()
  let longest = 0
  for (const s of spans) {
    const a = s.attributes
    const blocked = a['aegis.decision.effect'] === 'deny'
    const request = a['aegis.approval.phase'] === 'request'
    if (blocked) denied.push(s)
    if (request) requests.push(s)
    if (!blocked && !request && s.status === 'ERROR' && s.operation !== 'invoke_agent') failed.push(s)
    if (s.operation === 'chat' && (a['gen_ai.usage.input_tokens'] == null || a['gen_ai.usage.output_tokens'] == null)) gaps.push(s)
    const parent = s.parent_span_id
    if (!parent || !connected.has(s.span_id)) continue
    const end = occupiedUntil.get(parent) ?? 0n
    if (s.end_time_unix_nano > end) occupiedUntil.set(parent, s.end_time_unix_nano)
    if (blocked || request || s.operation !== 'execute_tool') {
      previous.delete(parent)
      continue
    }
    const chain = previous.get(parent)
    const last = chain?.at(-1)
    if (chain && last && last.name === s.name && last.service_name === s.service_name &&
        end <= s.start_time_unix_nano && last.start_time_unix_nano < s.start_time_unix_nano) {
      chain.push(s)
      if (chain.length === 3) repeated.push(chain)
      if (last.status === 'ERROR' && spanOutcome(last) !== 'cancelled') retries.push(last, s)
      longest = Math.max(longest, chain.length)
    } else {
      previous.set(parent,[s])
      longest = Math.max(longest,1)
    }
  }
  const slow = rankCalls(run).rows[0]
  const findings: Finding[] = [
    {kind:'denied',spans:denied}, {kind:'failure',spans:failed},
    {kind:'retry',spans:[...new Set(retries)]}, {kind:'request',spans:requests},
    {kind:'repeat',spans:repeated.flat()}, {kind:'usage',spans:gaps},
    {kind:'slow',spans:slow && slow.duration > 0n ? [slow.span] : []},
  ]
  return {incomplete, findings:findings.filter(item => item.spans.length), longest, retries: retries.length / 2,
    denied:denied.length, failures:failed.length, requests:requests.length, groups:repeated.length, gaps:gaps.length}
}

export function inspectionReport(run: TraceDetail, d = diagnose(run)) {
  const usage = summarizeUsage(run.spans,run.trace.trace_id)
  return [
    '## Aegis · Run diagnostics', '',
    'Duration (ns): ' + run.trace.duration_ns + '. Observed spans: ' + run.spans.length + '.',
    'Model calls: ' + usage.calls + '. Missing usage: ' + d.gaps + '.',
    'Denied: ' + d.denied + '. Approval requests: ' + d.requests + '. Other model/tool ERROR spans: ' + d.failures + '.',
    'Longest serial same-tool sequence: ' + d.longest + '. Groups of 3+: ' + d.groups + '.',
    'Same tool after error: ' + d.retries + '.',
    ...(d.incomplete ? ['Unresolved parents or cycles. Repetition counts exclude affected branches.'] : []),
    'Only observed sibling calls are compared. Repetition may be intentional. No inputs or outputs inspected.', '',
  ].join('\n')
}
