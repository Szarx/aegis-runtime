import type { Span } from '../api/types'
import { detail } from './import'

// Fixed synthetic timings. No prompts, provider requests, real actions or wall-clock measurements.
export const titles = ['原版 · 正常退款', '改版 · 模型变慢与重试', '审批版 · 等待人工审核']
export function sampleRuns() {
  return titles.map((_, i) => {
    const origin = 1793577600000000000n + BigInt(i) * 60000000000n
    const spans: Span[] = []
    function step(name: string, op: Span['operation'], start: number, end: number, attrs: Span['attributes'], error = false) {
      spans.push({
        trace_id: String(i+1).repeat(32), span_id: (spans.length+1).toString(16).padStart(16,'0'),
        parent_span_id: spans[0]?.span_id ?? null, operation: op, name: op + ' ' + name,
        kind: op === 'chat' ? 'CLIENT' : 'INTERNAL', status: error ? 'ERROR' : 'UNSET',
        service_name: 'synthetic-orders', agent_name: 'refund-agent',
        start_time_unix_nano: origin + BigInt(start)*1000000n, end_time_unix_nano: origin + BigInt(end)*1000000n,
        events: [], resource: {'service.name':'synthetic-orders'}, scope: {name:'aegis'},
        attributes: {'aegis.mapping.version':'aegis.genai.v1', 'gen_ai.agent.name':'refund-agent',
          'gen_ai.operation.name':op, ...(op === 'execute_tool' ? {'gen_ai.tool.name':name} : {}), ...attrs},
      })
    }
    const slow = i === 1, review = i === 2, model = slow ? 'atlas-large' : 'atlas-mini'
    const end = [1240, 3180, 1100][i]
    step('refund-agent','invoke_agent',0,end,{})
    step('lookup_order','execute_tool',20,slow ? 380 : 135, slow ? {'error.type':'TimeoutError'} : {},slow)
    if (slow) step('lookup_order','execute_tool',410,580,{})
    step(model,'chat',slow ? 600 : 160, slow ? 2700 : 910,{
      'aegis.mapping.version':'aegis.genai.v2', 'aegis.call.outcome':'completed', 'aegis.call.api':'chat.completions',
      'gen_ai.provider.name':'synthetic', 'gen_ai.request.model':model, 'gen_ai.response.model':model,
      'gen_ai.usage.input_tokens':slow ? 1430n : 640n, 'gen_ai.usage.output_tokens':slow ? 208n : 96n,
    })
    step('refund_order','execute_tool',slow ? 2760 : 950,review ? 985 : slow ? 2770 : 1160,{
      'aegis.mapping.version':review ? 'aegis.governance.v2' : 'aegis.governance.v1',
      'aegis.decision.effect':['allow','deny','require_approval'][i],
      'aegis.decision.rule_id':['refund-auto','freeze-refunds','review-refunds'][i],
      'aegis.decision.reason':['explicit_allow','explicit_deny','explicit_require_approval'][i],
      'aegis.action.outcome':['completed','denied','awaiting_approval'][i],
      'aegis.action.id': ['a','b','c'][i].repeat(32), 'aegis.subject.id':'demo',
      'aegis.policy.revision':'demo-' + i, 'aegis.tool.permission':'orders.refund',
      ...(review ? {'aegis.approval.phase':'request'} : {}),
    },slow)
    if (!review) step('notify_customer','execute_tool',slow ? 2800 : 1170,end-10,{})
    return detail(spans)
  })
}
