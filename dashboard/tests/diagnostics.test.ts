import { describe, expect, it } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { diagnose, inspectionReport } from '../src/lab/diagnostics'
import { sampleRuns } from '../src/lab/sample'
import { rankCalls } from '../src/callDuration'
import RunDiagnostics from '../src/components/RunDiagnostics.vue'

function repeated(count: number) {
  const run = sampleRuns()[0]
  const [root, tool] = run.spans
  const start = root.start_time_unix_nano
  run.spans = [root, ...Array.from({length:count}, (_, i) => ({
    ...tool, attributes:{...tool.attributes}, span_id:(i+2).toString(16).padStart(16,'0'),
    start_time_unix_nano:start + BigInt(10*i), end_time_unix_nano:start + BigInt(10*i+5),
  }))]
  run.trace.span_count = run.spans.length
  return run
}

describe('single-run diagnostics', () => {
  it('separates blocked and approval decisions from execution and actual errors', () => {
    const [,b,c] = sampleRuns()
    expect(diagnose(b)).toMatchObject({denied:1,failures:1,retries:1,longest:2,groups:0})
    expect(rankCalls(b).total).toBe(4)
    c.spans[3].status = 'ERROR'
    expect(diagnose(c)).toMatchObject({requests:1,failures:0})
    expect(rankCalls(c).total).toBe(2)
  })
  it('resets on overlap, tied starts, interleaved operations and other services', () => {
    const r = repeated(7)
    r.spans[1].end_time_unix_nano = r.spans[4].start_time_unix_nano
    r.spans[5].start_time_unix_nano = r.spans[4].start_time_unix_nano
    r.spans[6].service_name = 'elsewhere'
    expect(diagnose(r).longest).toBe(2)
    r.spans[4].operation = 'chat'
    expect(diagnose(r)).toMatchObject({gaps:1,groups:0,longest:1})
  })
  it('skips cycles, unresolved ancestors and cross-trace data', () => {
    const r = repeated(5)
    r.spans[0].parent_span_id = 'f'.repeat(16)
    expect(diagnose(r)).toMatchObject({incomplete:true,longest:0})
    r.spans[0].parent_span_id = r.spans[1].span_id
    expect(diagnose(r)).toMatchObject({incomplete:true,longest:0})
    r.spans[0].parent_span_id = null
    r.spans[2].trace_id = 'f'.repeat(32)
    expect(diagnose(r)).toMatchObject({longest:4})
  })
  it('retains all 499 targets but renders a single cursor on a long run', async () => {
    const r = repeated(499)
    r.spans.reverse()
    const d = diagnose(r)
    expect(d).toMatchObject({longest:499,groups:1,incomplete:false})
    expect(d.findings.find(f => f.kind === 'repeat')?.spans).toHaveLength(499)
    const html = await renderToString(createSSRApp(RunDiagnostics, {detail:r}))
    expect(html).toContain('1 / 499')
    expect(html.length).toBeLessThan(6000)
    expect(inspectionReport(r)).not.toMatch(/lookup_order|synthetic-orders|refund|11111111/)
  })
})
