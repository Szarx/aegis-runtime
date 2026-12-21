import { describe, it, expect } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { stringify } from 'lossless-json'
import type { Span } from '../src/api/types'
import { sampleRuns } from '../src/lab/sample'
import { compare, report, slowdown } from '../src/lab/compare'
import { detail, importRuns, maxBytes } from '../src/lab/import'
import TraceLab from '../src/views/TraceLab.vue'
import RunComparison from '../src/components/RunComparison.vue'

const bytes = (text:string) => new TextEncoder().encode(text)
function jsonl(s: Span) {
  const { operation, service_name, agent_name, ...raw } = s
  const version = ['aegis.genai.v1','aegis.genai.v2','aegis.graph.v1','aegis.governance.v1','aegis.governance.v2']
    .indexOf(String(raw.attributes['aegis.mapping.version'])) + 1
  return stringify({ ...raw, schema_version: 'aegis.span.v' + version })!
}

describe('SDK run files', () => {
  it('groups reversed rows, all five mappings, exact nanoseconds and int64 usage', () => {
    const [a,b,r] = sampleRuns()
    const root = a.spans[0]
    root.attributes['aegis.mapping.version'] = 'aegis.graph.v1'
    root.attributes['aegis.graph.outcome'] = 'closed'
    root.start_time_unix_nano += 123n
    a.spans[2].attributes['gen_ai.usage.input_tokens'] = 9223372036854775807n
    const data = [r,b,a].flatMap(t => t.spans.slice().reverse().map(jsonl)).join('\r\n')
    const runs = importRuns(bytes(data))
    expect(runs.map(t => t.trace.span_count)).toEqual([5,6,4])
    expect(runs[0].trace.graph_outcome).toBe('closed')
    expect(runs[0].trace.start_time_unix_nano).toBe(root.start_time_unix_nano)
    expect(runs[2].trace.governance_signal).toBe('approval_requested')
    expect(compare(runs[0],runs[1]).before.usage.input.total).toBe(9223372036854775807n)
  })
  it('rejects invalid files atomically, never echoes raw values', () => {
    const line = jsonl(sampleRuns()[0].spans[0])
    for (const bad of ['private-note',line.replace('aegis.span.v1','aegis.span.v9'),line.replace('invoke_agent','chat').replace('"INTERNAL"','"CLIENT"'),
      line.replace('aegis.genai.v1','private-note'),line.replace('11111111111111111111111111111111','0'),
      line.replace('"events":[]','"events":[],"private-note":"secret"'),line.replace('1793577600000000000','9223372036854775807')]) {
      expect(() => importRuns(bytes(line+'\n'+bad))).toThrow(/^第 2 行无效。请检查 SDK JSONL 格式、版本和字段。$/)
    }
    expect(() => importRuns(bytes(line+'\n'+line))).toThrow(/重复/)
    expect(() => importRuns(new Uint8Array(maxBytes+1))).toThrow(/4 MiB/)
    expect(() => importRuns(new Uint8Array([255]))).toThrow(/UTF-8/)
    expect(() => importRuns(bytes('  '))).toThrow(/没有/)
  })
  it('preserves file order when system timestamps tie across runs', () => {
    const [a,b] = sampleRuns()
    const r = {...a.spans[0], trace_id:b.trace.trace_id, span_id:'ffffffffffffffff'}
    const runs = importRuns(bytes(jsonl(r)+'\n'+jsonl(a.spans[0])))
    expect(runs[0].trace.trace_id).toBe(b.trace.trace_id)
  })
  it('bounds a single run even inside a small file', () => {
    const s = sampleRuns()[0].spans[0]
    const lines = Array.from({length:501},(_,i) => jsonl({...s,span_id:(i+1).toString(16).padStart(16,'0')}))
    expect(() => importRuns(bytes(lines.join('\n')))).toThrow(/500/)
  })
})

describe('regression analysis', () => {
  it('matches changed models, distinguishes retries, ignores blocked execution time and reverses direction', () => {
    const [a,b,r] = sampleRuns()
    const c = compare(a,b)
    expect(c).toMatchObject({added:1,removed:0,broken:0,policies:1,repeated:true,failures:2,delta:1940000000n})
    expect(c.slowest).toMatchObject({model:true,delta:1350000000n})
    expect(c.rows.find(row => row.policy)?.delta).toBeNull()
    expect(compare(b,a).removed).toBe(1)
    expect(compare(a,r).after.requests).toBe(1)
    expect(compare(a,r).rows.find(row => row.policy)?.delta).toBeNull()
    expect(compare(a,a).policies).toBe(0)
  })
  it('never pairs cycles or descendants of missing parents', () => {
    const [a,b] = sampleRuns()
    for (const run of [a,b]) run.spans[0].parent_span_id = run.spans[1].span_id
    const c = compare(a,b)
    expect(c.broken).toBe(11)
    expect(c.rows.some(r => r.a && r.b)).toBe(false)
    b.spans[0].parent_span_id = 'a'.repeat(16)
    expect(compare(a,b).broken).toBe(11)
  })
  it('respects parent identity even for identically named tools', () => {
    const [a,b] = sampleRuns()
    b.spans[1].parent_span_id = b.spans[3].span_id
    const c = compare(a,b)
    expect(c.rows.find(r => r.a?.span_id === a.spans[1].span_id)?.b).toBe(b.spans[2])
  })
  it('keeps reports aggregate only and avoids invented token or percentage values', () => {
    const [a,b] = sampleRuns()
    a.trace.duration_ns = 0n
    delete b.spans[3].attributes['gen_ai.usage.output_tokens']
    const c = compare(a,b)
    expect(slowdown(c)).toBe('—')
    expect(report(c)).toContain('unknown (0/1)')
    for (const s of [...a.spans,...b.spans]) {
      for (const value of [s.name,s.service_name,s.trace_id,s.span_id,'freeze-refunds','TimeoutError']) expect(report(c)).not.toContain(value)
    }
  })
  it('renders the first actionable difference with a route back to the trace', async () => {
    const html = await renderToString(createSSRApp(TraceLab))
    expect(html).toContain('atlas-large')
    expect(html).toContain('+1.35 s')
    expect(html).toContain('在候选轨迹中查看')
  })
  it('keeps a single offline request separate from live approvals', async () => {
    const run = sampleRuns()[2]
    const html = await renderToString(createSSRApp(RunComparison, {base:detail([run.spans[3]])}))
    expect(html).toContain('待审批快照')
    expect(html).not.toContain('#/reviewed-actions')
    expect(html).not.toContain('#/demo')
  })
})
