import type { Span, TraceDetail } from '../api/types'
import { buildTree, displayName, formatDuration, spanOutcome } from '../domain'
import { isGoverned } from '../trajectory'
import { summarizeUsage } from '../usage'
import { chronological } from './import'

type Side = 'a' | 'b'
export const duration = (s: Span) => s.end_time_unix_nano - s.start_time_unix_nano
export const signedTime = (ns: bigint) => (ns < 0n ? '−' : ns > 0n ? '+' : '') + formatDuration(ns < 0n ? -ns : ns)
export const observation = (s: Span) => s.attributes['aegis.approval.phase'] === 'request' ||
  s.attributes['aegis.decision.effect'] === 'deny'
const policyKeys = ['aegis.decision.effect','aegis.decision.reason','aegis.decision.rule_id',
  'aegis.policy.revision','aegis.tool.permission','aegis.subject.id','aegis.approval.phase']
const modelKeys = ['gen_ai.provider.name','gen_ai.request.model','gen_ai.response.model','aegis.call.mode','aegis.call.api']

interface Pair {
  a?: Span
  b?: Span
  number: number
  depth: number
  broken: boolean
}

// Intern the structural path in a shared table. Avoid quadratic path strings on deep traces.
function align(a: TraceDetail, b: TraceDetail) {
  const index = new Map<string, number>(), pairs: Pair[] = []
  function add(side: Side, run: TraceDetail) {
    const parents = new Map<string,number>(), seen = new Map<string,number>()
    for (const {span:s, depth, relation} of buildTree(run.spans.slice().sort(chronological))) {
      const parent = s.parent_span_id ? parents.get(s.parent_span_id) : undefined
      const broken = relation !== 'normal' || (parent !== undefined && pairs[parent].broken)
      const name = s.operation === 'chat' ? '' : displayName(s.name)
      const key = JSON.stringify([parent, s.operation, name, broken ? side : ''])
      const number = (seen.get(key) ?? 0) + 1
      seen.set(key, number)
      const path = key + number
      let id = index.get(path)
      if (id === undefined) {
        id = pairs.length
        pairs.push({ depth, number, broken })
        index.set(path, id)
      }
      pairs[id][side] = s
      parents.set(s.span_id, id)
    }
  }
  add('a',a)
  add('b',b)
  return pairs
}

function changes(pair: Pair, id: number) {
  const {a,b} = pair, s = b ?? a!
  const changed = (keys: string[]) => keys.some(key => a?.attributes[key] !== b?.attributes[key])
  const policy = (!!a && isGoverned(a) || !!b && isGoverned(b)) && changed(policyKeys)
  const model = !!a && !!b && s.operation === 'chat' && changed(modelKeys)
  const failure = b?.status === 'ERROR' && a?.status !== 'ERROR'
  const recovered = !!b && b.status !== 'ERROR' && a?.status === 'ERROR'
  const result = !!a && !!b && (spanOutcome(a) !== spanOutcome(b) || changed(['error.type']))
  const delta = a && b && !observation(a) && !observation(b) ? duration(b) - duration(a) : null
  return { ...pair, id, s, policy, model, failure, recovered, result, delta }
}
export type Difference = ReturnType<typeof changes>

function metrics(run: TraceDetail) {
  const usage = summarizeUsage(run.spans, run.trace.trace_id)
  return {
    time: run.trace.duration_ns, count: run.spans.length, usage,
    errors: run.spans.filter(s => s.status === 'ERROR').length,
    denies: run.spans.filter(s => s.attributes['aegis.decision.effect'] === 'deny').length,
    requests: run.spans.filter(s => s.attributes['aegis.approval.phase'] === 'request').length,
  }
}

export function compare(a: TraceDetail, b: TraceDetail) {
  const rows = align(a,b).map(changes)
  const before = metrics(a), after = metrics(b)
  const slowest = rows.filter(r => r.s.operation !== 'invoke_agent' && r.delta !== null && r.delta > 0n)
    .reduce<Difference | undefined>((best,r) => !best || r.delta! > best.delta! ? r : best, undefined)
  return { before, after, rows, slowest, delta: after.time - before.time,
    added: rows.filter(r => !r.a && !r.broken).length,
    removed: rows.filter(r => !r.b && !r.broken).length,
    broken: rows.filter(r => r.broken).length,
    repeated: rows.some(r => r.number > 1),
    policies: rows.filter(r => r.policy).length,
    failures: rows.filter(r => r.failure).length }
}

export type Comparison = ReturnType<typeof compare>
export function slowdown(c: Comparison) {
  if (c.before.time === 0n) return '—'
  const tenths = c.delta * 1000n / c.before.time
  if (tenths === 0n && c.delta !== 0n) return (c.delta < 0n ? '−' : '+') + '<0.1%'
  const amount = tenths < 0n ? -tenths : tenths
  return (tenths > 0n ? '+' : tenths < 0n ? '−' : '') + (amount / 10n) + '.' + (amount % 10n) + '%'
}

// No names, identifiers, metadata, file paths or raw samples in the shareable report.
export function report(c: Comparison) {
  const {before:a, after:b} = c
  const usage = (m: typeof a, k: 'input'|'output') => m.usage.calls ?
    m.usage[k].total ?? ('unknown (' + m.usage[k].known + '/' + m.usage.calls + ')') : 'n/a'
  return [
    '## Aegis · Trace comparison', '',
    '| Observed | Baseline | Candidate |', '| --- | ---: | ---: |',
    '| Duration (ns) | ' + a.time + ' | ' + b.time + ' |',
    '| Spans | ' + a.count + ' | ' + b.count + ' |',
    '| ERROR spans | ' + a.errors + ' | ' + b.errors + ' |',
    '| Denials | ' + a.denies + ' | ' + b.denies + ' |',
    '| Approval requests | ' + a.requests + ' | ' + b.requests + ' |',
    '| Model calls | ' + a.usage.calls + ' | ' + b.usage.calls + ' |',
    '| Input tokens | ' + usage(a,'input') + ' | ' + usage(b,'input') + ' |',
    '| Output tokens | ' + usage(a,'output') + ' | ' + usage(b,'output') + ' |', '',
    'Duration change: ' + signedTime(c.delta) + ' (' + slowdown(c) + ').',
    'Added: ' + c.added + '. Removed: ' + c.removed + '. Unresolved spans: ' + c.broken + '.',
    'New ERROR spans: ' + c.failures + '. Changed governance rows: ' + c.policies + '.',
    'Observed spans only. Matched by parent, operation, name (except models) and occurrence. ' +
      (c.repeated ? 'Repeated calls may be misaligned. ' : '') + 'Single samples, no causal inference.', '',
  ].join('\n')
}
