import {describe,it,expect} from 'vitest'
import {actionId,decodeActionPage,decodeEvidence} from '../src/api/actions'
describe('action evidence contracts',()=>{
  it('requires bounded safe pagination and valid action identities',()=>{
    expect(actionId('0'.repeat(32))).toBe(false)
    for(const page of [{items:[],total:2**53,limit:20,offset:0},{items:[],total:0,limit:0,offset:0},{items:[{action_id:'bad',execution_state:'claimed'}],total:1,limit:20,offset:0}])expect(()=>decodeActionPage(page)).toThrow()
    expect(decodeActionPage({items:[],total:0,limit:20,offset:0}).total).toBe(0)
  })
  it('rejects mismatched history and preserves nanosecond text',()=>{
    const data={action:{action_id:'1'.repeat(32),execution_state:'claimed',summary:'synthetic'},revision:0,history:[],conflict:false,observed_at:'2026-11-12T00:00:00Z',events_truncated:false,events:[{trace_id:'2'.repeat(32),span_id:'3'.repeat(16),started_ns:'1793956344654733900',ended_ns:'1793956344654733901'}]}
    expect(decodeEvidence(data).events[0]?.started_ns).toBe('1793956344654733900')
    for(const invalid of [{...data,revision:1},{...data,conflict:'false'},{...data,events:[{...data.events[0],ended_ns:'1'}]}])expect(()=>decodeEvidence(invalid)).toThrow()
  })
})
