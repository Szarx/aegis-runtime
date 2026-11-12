<script setup lang="ts">
import {onBeforeUnmount,ref,shallowRef} from 'vue'
import {actionId,decodeActionPage,decodeEvidence,executionNames,verificationNames} from '../api/actions'
import type {ActionRow,ActionEvidence} from '../api/actions'
const approvalNames:Record<string,string>={pending:'待审核',approved:'已批准',rejected:'已拒绝',expired:'已过期'}
const params=new URLSearchParams(window.location.hash.split('?')[1]??'')
const draft=ref(''),token=ref(''),connected=ref(false),busy=ref(false),error=ref(''),notice=ref('')
const filters=ref({action_id:params.get('action_id')??'',subject:'',tool:'',execution_state:''})
const items=ref<ActionRow[]>([]),total=ref(0),offset=ref(0),detail=shallowRef<ActionEvidence>()
const conclusion=ref('inconclusive'),evidence=ref(''),ack=ref(false),uncertain=ref(false)
let requestId=crypto.randomUUID().replaceAll('-',''),controller:AbortController|undefined,sequence=0
function disconnect(){sequence++;controller?.abort();token.value='';draft.value='';connected.value=false;items.value=[];detail.value=undefined;error.value='';busy.value=false;uncertain.value=false;reset()}
function reset(){requestId=crypto.randomUUID().replaceAll('-','');evidence.value='';ack.value=false;conclusion.value='inconclusive'}
async function fetchData(path:string,body?:unknown){
  const generation=sequence, current=new AbortController();controller=current;const timer=setTimeout(()=>current.abort(),8000)
  try{
    const response=await fetch('/api/v1/reviewed-actions/workbench'+path,{method:body?'POST':'GET',headers:{Authorization:'Bearer '+token.value,...(body?{'Content-Type':'application/json'}:{})},body:body?JSON.stringify(body):undefined,signal:controller.signal,credentials:'omit',redirect:'error',cache:'no-store'})
    if(!response.ok)throw Error(response.status===401?'凭证无效或无审核权限，请重新连接。':response.status===409?'记录已变化或提交冲突，请刷新并核对历史。':response.status===404?'动作不存在，请核对 Action ID。':response.status===503?'审批服务未启用或暂时不可用，请检查配置后重试。':'请求未完成，请核对筛选条件和服务状态。')
    const value=await response.json();if(generation!==sequence)throw new DOMException('Cancelled','AbortError');return value
  }finally{clearTimeout(timer)}
}
async function perform(operation:()=>Promise<void>){const seq=++sequence;busy.value=true;error.value='';try{await operation()}catch(e){if(seq===sequence)error.value=e instanceof Error&&e.name!=='AbortError'?e.message:'请求超时或连接中断，请刷新确认。'}finally{if(seq===sequence)busy.value=false}}
async function search(first=true){if(busy.value)return;if(first)offset.value=0;items.value=[];total.value=0;detail.value=undefined;notice.value='';reset();await perform(async()=>{
  const query=new URLSearchParams({limit:'20',offset:String(offset.value)})
  for(const [key,value]of Object.entries(filters.value)){if(value){if(key==='action_id'?!actionId(value):key!=='execution_state'&&!/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(value))throw Error('请输入完整 Action ID 或精确身份/工具名称。');query.set(key,value)}}
  const page=decodeActionPage(await fetchData('?'+query));items.value=page.items;total.value=page.total;connected.value=true;draft.value=''
})}
async function open(id:string){if(busy.value)return;detail.value=undefined;reset();uncertain.value=false;notice.value='';await perform(async()=>{detail.value=decodeEvidence(await fetchData('/'+id))})}
async function refresh(){const id=detail.value?.action.action_id;if(!id)return;await perform(async()=>{
  detail.value=decodeEvidence(await fetchData('/'+id));uncertain.value=false;reset();notice.value='已重新读取，请核对核验历史后再决定是否追加。'
})}
async function submit(){const current=detail.value;if(!current||!ack.value||busy.value||uncertain.value)return;await perform(async()=>{
  uncertain.value=true
  await fetchData('/'+current.action.action_id+'/reconciliations',{request_id:requestId,expected_revision:current.revision,conclusion:conclusion.value,evidence:evidence.value})
  detail.value=decodeEvidence(await fetchData('/'+current.action.action_id));uncertain.value=false;reset();notice.value='核验记录已保存。原始执行状态与执行权保持独立。'
})}
onBeforeUnmount(disconnect)
</script>
<template>
  <div class="page-heading"><div><p class="eyebrow">ACTION INVESTIGATION</p><h1>动作与异常处置</h1><p class="subtitle">找到动作、核对证据，记录业务核验结果。</p></div><button v-if="connected" @click="disconnect" class="secondary-button">断开审核会话</button></div>
  <p class="notice">执行回执、已接收遥测与人工核验分别保留。已领取且无回执表示结果未知；核验记录不会重新执行工具或恢复执行权。</p>
  <section v-if="!connected" class="panel connect-card"><h2>连接动作工作台</h2><p>使用独立 reviewer 凭证；仅保存在本页内存。需要启用执行审批角色。</p><form @submit.prevent="token=draft.trim();search()" class="connect-form"><label>Reviewer token<input v-model="draft" type="password" autocomplete="off" required :disabled="busy" /></label><button class="primary-button" :disabled="busy">{{busy?'正在连接…':'连接工作台'}}</button></form></section>
  <p v-if="error" role="alert" class="notice error-notice">{{error}}<template v-if="uncertain"> 提交结果尚未确认，请先刷新证据并检查历史，勿重复录入。</template></p><p v-if="notice" role="status" class="notice">{{notice}}</p>
  <template v-if="connected">
    <form v-if="!detail" class="panel filters" @submit.prevent="search()"><label>完整 Action ID<input v-model="filters.action_id" maxlength="32" /></label><label>主体（精确）<input v-model="filters.subject" maxlength="128" /></label><label>工具（精确）<input v-model="filters.tool" maxlength="128" /></label><label>执行回执<select v-model="filters.execution_state"><option value="">全部</option><option v-for="(label,key) in executionNames" :value="key" :key="key">{{label}}</option></select></label><button class="primary-button" :disabled="busy">查询全部记录</button></form>
    <p v-if="busy" role="status">正在读取或保存，请稍候…</p>
    <section v-if="!detail" :aria-busy="busy"><p class="muted">上次查询匹配 {{total}} 条 · 本页 {{items.length}} 条；修改条件后点击查询，筛选由服务端应用于全部记录。</p><article v-for="row in items" :key="row.action_id" class="panel action-card"><button class="text-button" :disabled="busy" @click="open(row.action_id)">{{row.summary}} →</button><p>{{executionNames[row.execution_state]}} · {{row.subject}} · {{row.tool}}</p><code>{{row.action_id}}</code></article><div v-if="!items.length&&!busy" class="panel empty-state"><h2>没有匹配动作</h2><p>调整筛选；尚未接入时，先按执行审批指南创建一个合成动作。</p></div><div class="table-footer"><button :disabled="busy||!offset" @click="offset-=20;search(false)">上一页</button><span>{{total?offset+1:0}}–{{offset+items.length}} / {{total}}</span><button :disabled="busy||offset+20>=total||offset>=10000" @click="offset+=20;search(false)">下一页</button></div></section>
    <section v-else :aria-busy="busy" class="panel action-detail"><button class="text-button" @click="detail=undefined;notice='';search(false)" :disabled="busy">← 返回动作列表</button><h2>{{detail.action.summary}}</h2><code>{{detail.action.action_id}}</code><p><strong>{{executionNames[detail.action.execution_state]}}</strong> · 主体 {{detail.action.subject}} · 工具 {{detail.action.tool}}</p><p>审批事实：{{approvalNames[detail.action.status]??detail.action.status}} · 查询于 {{new Date(detail.observed_at).toLocaleString()}}，请刷新确认最新状态。</p><a :href="'#/reviewed-actions?action_id='+detail.action.action_id">查看完整审批与参数 ↗</a><p v-if="detail.conflict" role="alert" class="notice error-notice">存在冲突证据。人工结论之间或与执行方回执不一致，请进一步核验业务。</p>
      <h3>权威记录时间线</h3><ol><li>申请 {{new Date(detail.action.created_at).toLocaleString()}}</li><li v-if="detail.action.decided_at">人工决定 {{new Date(detail.action.decided_at).toLocaleString()}} · {{detail.action.reviewer}}</li><li v-if="detail.action.claimed_at">永久领取 {{new Date(detail.action.claimed_at).toLocaleString()}} · {{detail.action.executor}}</li><li v-if="detail.action.finished_at">执行方回执 {{new Date(detail.action.finished_at).toLocaleString()}}</li></ol>
      <h3>已接收治理证据 · {{detail.events.length}} 条</h3><p class="muted">遥测由宿主上报，不证明业务结果或授予执行权。原始纳秒保留为文本。</p><p v-if="!detail.events.length">尚无已接收证据；可能未导出、采集失败或动作尚未执行。</p><p v-if="detail.events_truncated" class="notice">仅显示最早 100 条。请在安全事件中按 Action 查询其他记录。</p><article v-for="event in detail.events" :key="event.trace_id+event.span_id" class="event"><p>{{event.effect??'未知决策'}} / {{event.outcome??'未知结果'}}</p><a :href="'#/traces/'+event.trace_id+'?span='+event.span_id">查看原轨迹节点 ↗</a><details><summary>原始时间</summary><code>{{event.started_ns}} → {{event.ended_ns}}</code></details></article>
      <h3>人工业务核验历史 · {{detail.revision}} / 100</h3><p v-if="!detail.history.length">尚无人记录业务核验。没有记录不代表失败。</p><article v-for="entry in detail.history" :key="entry.revision" class="event"><strong>#{{entry.revision}} {{verificationNames[entry.conclusion]}}</strong><p>{{entry.evidence}}</p><small>{{entry.reviewer}} · {{new Date(entry.created_at).toLocaleString()}}</small></article>
      <button class="secondary-button" :disabled="busy" @click="refresh">刷新证据与核验历史</button>
      <form v-if="detail.revision<100" class="verification" @submit.prevent="submit"><h3>追加业务核验</h3><p>填写允许披露的业务核验依据摘要，不粘贴凭证、完整参数或敏感业务数据。保存后追加保留，不能覆盖旧记录。</p><label>核验结论<select v-model="conclusion" :disabled="busy||uncertain"><option v-for="(label,key) in verificationNames" :key="key" :value="key">{{label}}</option></select></label><label>核验依据（10–1000 字，单行）<input v-model="evidence" minlength="10" maxlength="1000" required :disabled="busy||uncertain" /></label><label><input v-model="ack" type="checkbox" :disabled="busy||uncertain" />我已核对业务依据，理解该记录不会执行工具</label><button class="primary-button" :disabled="busy||uncertain||!ack||evidence.trim().length<10">确认追加核验记录</button></form><p v-else>已达记录上限，请保留现有证据并联系维护者处理。</p>
    </section>
  </template>
</template>
<style scoped>
.notice{margin-bottom:18px}.filters{padding:20px;display:flex;gap:14px;flex-wrap:wrap;align-items:end}.filters label{flex:1;min-width:150px}.filters input,.filters select,.verification input:not([type=checkbox]),.verification select{display:block;width:100%;margin-top:8px}.action-card{padding:18px 24px;margin:12px 0}.action-detail{padding:24px}.action-detail h2,.action-detail h3{margin:22px 0 12px}.action-detail p{line-height:1.7;margin:10px 0}.action-detail code,.action-card code{overflow-wrap:anywhere;white-space:normal}.event{border-left:2px solid var(--border);padding:8px 18px;margin:12px 0}.event p{white-space:pre-wrap;overflow-wrap:anywhere}.verification{margin-top:24px;padding-top:12px;border-top:1px solid var(--border);display:grid;gap:16px}.action-detail a{text-decoration:underline}.action-detail ol{line-height:2;padding-left:24px}@media(max-width:600px){.filters{display:grid}.action-detail{padding:16px}.table-footer{gap:8px;flex-wrap:wrap}}
</style>
