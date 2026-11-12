export interface ActionRow {
  action_id: string; summary: string; subject: string; tool: string; permission: string
  status: string; execution_state: 'available'|'claimed'|'completed'|'failed'
  created_at: string; decided_at: string|null; claimed_at: string|null; finished_at: string|null
  trace_id: string|null; span_id: string|null; reviewer: string|null; executor: string|null
}
export interface Verification { revision:number; request_id:string; conclusion:string; evidence:string; reviewer:string; created_at:string }
export interface ActionEvidence { action:ActionRow; revision:number; history:Verification[]; conflict:boolean; observed_at:string; events_truncated:boolean; events:{trace_id:string;span_id:string;started_ns:string;ended_ns:string;effect:string|null;outcome:string|null}[] }
export const executionNames = {available:'未领取',claimed:'已领取 · 结果未知',completed:'执行方确认完成',failed:'执行方确认失败'}
export const verificationNames:Record<string,string> = {verified_completed:'人工核验完成',verified_failed:'人工核验失败',inconclusive:'仍无法确认'}
export const actionId = (value:string) => /^[a-f0-9]{32}$/.test(value) && !/^0+$/.test(value)
export function decodeActionPage(value:unknown): {items:ActionRow[];total:number;limit:number;offset:number} {
  const v=value as {items:ActionRow[];total:number;limit:number;offset:number}
  if (!v || !Array.isArray(v.items) || !Number.isSafeInteger(v.total) || v.total<0 || !Number.isInteger(v.limit) || v.limit<1 || v.limit>100 || !Number.isInteger(v.offset) || v.offset<0 || v.offset>10000 || v.items.length>v.limit) throw Error('invalid response')
  v.items.forEach(row=>{if(!actionId(row.action_id)||!Object.hasOwn(executionNames,row.execution_state)||typeof row.summary!=='string')throw Error('invalid action')})
  return v
}
export function decodeEvidence(value:unknown):ActionEvidence {
  const v=value as ActionEvidence
  if(!v || !Number.isInteger(v.revision)||v.revision<0||v.revision>100||!Array.isArray(v.history)||v.history.length!==v.revision||!Array.isArray(v.events)||v.events.length>100||typeof v.conflict!=='boolean'||typeof v.events_truncated!=='boolean'||!Number.isFinite(Date.parse(v.observed_at)))throw Error('invalid evidence')
  decodeActionPage({items:[v.action],total:1,limit:1,offset:0})
  v.history.forEach((h,i)=>{if(h.revision!==i+1||!actionId(h.request_id)||!Object.hasOwn(verificationNames,h.conclusion)||typeof h.evidence!=='string'||typeof h.reviewer!=='string'||!Number.isFinite(Date.parse(h.created_at)))throw Error('invalid history')})
  v.events.forEach(e=>{if(!actionId(e.trace_id)||!/^[a-f0-9]{16}$/.test(e.span_id)||!/^\d+$/.test(e.started_ns)||!/^\d+$/.test(e.ended_ns)||BigInt(e.ended_ns)<BigInt(e.started_ns))throw Error('invalid event')})
  return v
}
