<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import type { Span, TraceDetail as Run } from '../api/types'
import { displayName, formatDuration, operationLabel, spanOutcome, statusLabel } from '../domain'
import { compare, duration, observation, report, signedTime, slowdown, type Difference } from '../lab/compare'
import { position } from '../trajectory'
import TraceDetail from '../views/TraceDetail.vue'
import CopyValue from './CopyValue.vue'

const props = defineProps<{ base: Run; candidate?: Run }>()
const sides = ['a','b'] as const
type Side = typeof sides[number]
const c = computed(() => props.candidate && compare(props.base, props.candidate))
const runs = computed(() => ({a:props.base,b:props.candidate!}))
const scale = computed(() => {
  const x = c.value!
  return x.before.time > x.after.time ? x.before.time : x.after.time
})
const chips = [
  ['all','全部'], ['slower','变慢'], ['failure','新增异常'], ['policy','治理变化'], ['model','模型变更'], ['structure','增减 / 缺失'],
] as const
const filter = ref<string>('all'), query = ref(''), page = ref(0)
const focus = ref<number>(), side = ref<Side>(), node = ref<string>()
const backButton = ref<HTMLButtonElement>(), list = ref<HTMLElement>()
let opener: HTMLElement | null = null
const pageSize = 30
function match(row: Difference, key: string) {
  if (key === 'slower') return row.delta !== null && row.delta > 0n && row.s.operation !== 'invoke_agent'
  if (key === 'structure') return !row.a || !row.b
  if (key === 'policy' || key === 'model' || key === 'failure') return row[key]
  return true
}
const searched = computed(() => {
  const term = query.value.trim().toLowerCase()
  return (c.value?.rows ?? []).filter(row => !term || [row.a,row.b].some(s => s && [
    s.name,s.service_name,s.span_id,s.attributes['aegis.decision.rule_id'],s.attributes['error.type'],
    s.attributes['gen_ai.response.model'],s.attributes['aegis.tool.permission'],
  ].some(value => typeof value === 'string' && value.toLowerCase().includes(term))))
})
const counts = computed(() => chips.map(([k]) => searched.value.filter(r => match(r,k)).length))
const filtered = computed(() => {
  const rows = searched.value.filter(r => match(r,filter.value))
  if (filter.value === 'slower') rows.sort((a,b) => Number(b.delta! - a.delta!))
  return rows
})
const visible = computed(() => filtered.value.slice(page.value*pageSize, (page.value+1)*pageSize))
const selected = computed(() => visible.value.find(r => r.id === focus.value) ??
  visible.value.find(r => r.id === c.value?.slowest?.id) ?? visible.value[0])
function choose(filterName: string) { filter.value = filterName; page.value = 0; focus.value = undefined }
function jump(row: Difference) {
  query.value = ''
  choose('all')
  page.value = Math.floor(row.id / pageSize)
  focus.value = row.id
  void nextTick(() => list.value?.querySelector<HTMLElement>('[aria-pressed="true"]')?.focus())
}
function open(which: Side, span?: Span) {
  opener = document.activeElement as HTMLElement
  node.value = span?.span_id
  side.value = which
  void nextTick(() => backButton.value?.focus())
}
function close() {
  side.value = undefined
  void nextTick(() => opener?.focus())
}
function bar(s: Span, which: Side) {
  const p = position(s,runs.value[which].trace.start_time_unix_nano,scale.value)
  return p && {left:p.left+'%',width:p.width+'%'}
}
function tokenText(which: Side) {
  const u = (which === 'a' ? c.value!.before : c.value!.after).usage
  return !u.calls ? '无模型' : (u.input.total ?? '?') + ' / ' + (u.output.total ?? '?')
}
function badge(r: Difference) {
  if (r.broken) return '缺失关系'
  if (!r.a) return '新增'
  if (!r.b) return '移除'
  if (r.policy) return '治理变化'
  if (r.failure) return '新增异常'
  if (r.recovered) return '异常消失'
  if (r.model) return '模型变更'
  if (r.result) return '结果变化'
  return ''
}
const evidence = [
  ['错误类型','error.type'],['决策','aegis.decision.effect'],['规则','aegis.decision.rule_id'],
  ['策略','aegis.policy.revision'],['权限','aegis.tool.permission'],['身份','aegis.subject.id'],
  ['原因','aegis.decision.reason'],['阶段','aegis.approval.phase'],['请求模型','gen_ai.request.model'],
  ['响应模型','gen_ai.response.model'],['提供方','gen_ai.provider.name'],['接口','aegis.call.api'],['模式','aegis.call.mode'],
  ['输入 Token','gen_ai.usage.input_tokens'],['输出 Token','gen_ai.usage.output_tokens'],
]
const attributes = computed(() => evidence.filter(([,k]) => selected.value?.a?.attributes[k] != null || selected.value?.b?.attributes[k] != null))
</script>

<template>
  <template v-if="!c">
    <p class="notice warning">仅有一条运行。可同时打开两份文件，或用另一条运行追加到同一文件后重新打开。</p>
    <TraceDetail :detail="base" embedded />
  </template>
  <div v-else>
    <section v-if="side">
      <button ref="backButton" class="secondary-button back" @click="close">← 返回对比 · {{ side === 'a' ? 'A 基线' : 'B 候选' }}</button>
      <TraceDetail :detail="runs[side]" :span-id="node" embedded />
    </section>
    <div v-show="!side">
      <div class="overview">
        <div class="time">
          <span>运行时长变化</span>
          <strong :class="c.delta > 0n ? 'up' : c.delta < 0n ? 'down' : ''">{{ signedTime(c.delta) }}</strong>
          <small>{{ slowdown(c) }} · B 相对 A</small>
        </div>
        <div><span>时长</span><button v-for="key in sides" :key="key" class="link" @click="open(key)"><b :class="key">{{ key.toUpperCase() }}</b> {{ formatDuration(runs[key].trace.duration_ns) }} ↗</button></div>
        <div><span>输入 / 输出 Token</span><p v-for="key in sides" :key="key">{{ tokenText(key) }}</p></div>
        <div><span>异常节点</span><p>{{ c.before.errors }}</p><p>{{ c.after.errors }}</p></div>
        <div><span>阻止 / 申请</span><p>{{ c.before.denies }} / {{ c.before.requests }}</p><p>{{ c.after.denies }} / {{ c.after.requests }}</p></div>
      </div>
      <div class="findings">
        <button v-if="c.slowest" class="link" @click="jump(c.slowest)">耗时增幅最大 · {{ displayName(c.slowest.s.name) }} <strong class="up">{{ signedTime(c.slowest.delta!) }}</strong> ↘</button>
        <span v-else>未发现耗时增长的可配对调用</span>
        <span>新增 {{ c.added }} · 移除 {{ c.removed }} · 治理变化 {{ c.policies }}</span>
        <CopyValue :value="report(c)" label="聚合 Markdown" :show-value="false" button-text="复制汇总 Markdown" />
      </div>
      <p v-if="c.broken || c.repeated || !c.rows.some(r => r.a && r.b)" role="status" class="diagnosis">
        <template v-if="c.broken">{{ c.broken }} 个节点缺失父链或存在循环，已排除配对。</template>
        <template v-if="c.repeated">存在重复调用，按开始顺序配对。重试或并行可能导致错位。</template>
        <template v-if="!c.rows.some(r => r.a && r.b)">找不到同路径节点，请核对 Agent 和工具名称。</template>
      </p>
      <div class="split">
        <section class="panel">
          <div class="finder">
            <h2>节点对比 <span class="count-pill">{{ filtered.length }}</span></h2>
            <input v-model="query" type="search" aria-label="搜索两次运行" placeholder="查名称、规则、异常或 ID" maxlength="128" @input="choose(filter)" />
          </div>
          <div class="chips" role="group" aria-label="差异类型">
            <button v-for="([key,label],i) in chips" :key="key" :aria-pressed="filter === key" @click="choose(key)">{{ label }} <span>{{ counts[i] }}</span></button>
          </div>
          <div class="axis"><span>操作 / 出现次序</span><span>0</span><span>{{ formatDuration(scale) }}</span><span>耗时差</span></div>
          <div ref="list" class="ledger">
            <button v-for="r in visible" :key="r.id" class="row" :aria-pressed="selected?.id === r.id" @click="focus = r.id">
              <span class="name" :style="{paddingLeft:Math.min(r.depth,4)*8+'px'}">
                <strong :title="r.s.name">{{ displayName(r.s.name) }}</strong>
                <small>{{ operationLabel(r.s.operation) }} · #{{ r.number }} <em :class="{ up:r.failure }">{{ badge(r) }}</em></small>
              </span>
              <span class="plot">
                <span v-for="key in sides" :key="key" class="track">
                  <i v-if="r[key]" :class="[key,{marker:observation(r[key]!)}]" :style="bar(r[key]!,key)" />
                  <span class="sr-only">{{ key }} {{ r[key] ? formatDuration(duration(r[key]!)) : '无记录' }}</span>
                </span>
              </span>
              <span class="change mono" :class="r.delta === null ? '' : r.delta > 0n ? 'up' : r.delta < 0n ? 'down' : ''">
                {{ r.delta !== null ? signedTime(r.delta) : r.b && observation(r.b) ? 'B 未执行' : r.a && observation(r.a) ? 'A 未执行' : '—' }}
              </span>
            </button>
          </div>
          <div v-if="!visible.length" class="empty-state"><p>没有匹配的节点</p><button class="link" @click="query=''; choose('all')">重置筛选</button></div>
          <div v-if="filtered.length > pageSize" class="table-footer"><span>第 {{ page+1 }} 页 · {{ filtered.length }} 个节点</span><div>
            <button class="page-button" :disabled="!page" @click="page--">上一页</button>
            <button class="page-button" :disabled="(page+1)*pageSize >= filtered.length" @click="page++">下一页</button>
          </div></div>
          <div class="legend"><b class="a">━ A 基线</b> <b class="b">━ B 候选</b> <span>虚线为阻止或审批请求 · 共用时间轴</span></div>
        </section>
        <section v-if="selected" class="panel inspect" aria-live="polite">
          <h2>差异详情 <span>{{ badge(selected) }}</span></h2>
          <div v-for="key in sides" :key="key" class="record">
            <h3><b :class="key">{{ key.toUpperCase() }}</b> {{ selected[key] ? displayName(selected[key]!.name) : '没有对应节点' }}</h3>
            <template v-if="selected[key]">
              <p>{{ statusLabel(selected[key]!.status,spanOutcome(selected[key]!)) }} · {{ formatDuration(duration(selected[key]!)) }}</p>
              <p v-if="observation(selected[key]!)" class="diagnosis">工具未执行，记录耗时不纳入提速比较。</p>
              <button class="link" @click="open(key, selected[key])">在{{ key === 'a' ? '基线' : '候选' }}轨迹中查看 ↗</button>
            </template>
          </div>
          <dl v-if="attributes.length">
            <template v-for="[label,attr] in attributes" :key="attr">
              <dt>{{ label }}</dt>
              <dd v-for="key in sides" :key="key" :class="{changed:selected.a?.attributes[attr] !== selected.b?.attributes[attr]}">
                <b :class="key">{{ key.toUpperCase() }}</b> {{ selected[key]?.attributes[attr] ?? '—' }}
              </dd>
            </template>
          </dl>
        </section>
      </div>
      <details class="method"><summary>如何读这份对比？</summary>
        <p>按父路径、操作、名称和先后次序配对。模型忽略名称以展示型号切换。异常按 ERROR 节点计，可能含策略拒绝与上层传播。治理变化包括新增、移除或变动的受控节点。仅比较已记录数据，时长可重叠，差值不可累加推断原因。</p>
        <p>问号表示 Token 覆盖不全。打开 A 或 B 轨迹查看覆盖。汇总仅含数量、时间和固定文字，复制前请确认这些指标可以分享。</p>
      </details>
    </div>
  </div>
</template>

<style scoped>
.back{margin-bottom:20px}
.overview{display:grid;grid-template-columns:1.55fr 1.3fr 1.5fr 1fr 1fr;gap:14px;border-block:1px solid var(--border);padding:18px 0;font-variant-numeric:tabular-nums}
.overview>div{display:grid;align-content:start;min-width:0;overflow-wrap:anywhere}
.overview span,.overview small,.findings,.method,.legend,.axis,.record p,dt{font-size:12px;color:var(--muted)}
.overview span{margin-bottom:5px}.overview p,.overview button{line-height:27px}
.time strong{font-weight:500;font-size:clamp(23px,2.1vw,31px);letter-spacing:-.7px;line-height:1.25}
.up{color:#f7ab96}.down,.b{color:#7bdbbb}.a{color:#9bb7fc}
.link{min-height:27px;display:block;text-align:left;font-size:12px;color:#c2d2fa;border:none;padding:0;background:none;overflow-wrap:anywhere}
.link:hover{text-decoration:underline;text-underline-offset:4px}
.findings,.chips,.finder,.legend{display:flex;align-items:center;gap:10px 18px;flex-wrap:wrap}
.findings{margin:12px 0}.findings .copy-value{margin-left:auto;white-space:pre-wrap;overflow-wrap:anywhere}
.diagnosis,.record p.diagnosis{color:#d9c395;font-size:12px;margin:6px 0 12px}
.split{display:grid;grid-template-columns:minmax(0,1fr) 304px;gap:16px;align-items:start}
.finder{padding:16px 16px 12px;justify-content:space-between}.finder input{width:min(240px,100%);font-size:12px}
.chips{padding:0 14px 14px;gap:6px}.chips button{background:none;border:1px solid transparent;color:#afafb9;border-radius:5px;padding:6px 8px;font-size:12px}
.chips span{color:var(--muted);margin-left:3px}.chips button:hover,.row:hover{background:#222227}
.chips button[aria-pressed=true]{background:#292e3d;border-color:#3d475e;color:#d6e3ff}
.row,.axis{display:grid;grid-template-columns:32% minmax(0,1fr) 100px;align-items:center;gap:14px;padding:13px 16px}
.row{background:none;text-align:left;width:100%;border:0;border-top:1px solid var(--border);border-left:3px solid transparent;padding-left:13px}
.row:focus-visible{outline-offset:-3px}.row[aria-pressed=true]{background:#202535;border-left-color:var(--accent)}
.axis{grid-template-columns:32% 1fr 1fr 100px;background:var(--surface-subtle);padding-block:8px;font-size:11px}
.axis span:nth-last-child(-n+2),.change{text-align:right}.change{font-size:12px;overflow-wrap:anywhere}.empty-state .link{margin:auto}
.name{min-width:0}.name strong,.name small{display:block;text-overflow:ellipsis;white-space:nowrap;overflow:hidden}
.name strong{font-size:13px;font-weight:500}.name small{color:var(--muted);margin-top:3px}.name em{margin-left:4px;font-style:normal;color:#d4bf94}.name em.up{color:#f7ab96}
.plot{display:grid;gap:5px;padding:6px 0;background:repeating-linear-gradient(to right,#33343c 0 1px,transparent 1px 25%);border-right:1px solid #33343c}
.track{position:relative;height:7px}.track i{position:absolute;min-width:3px;height:7px;background:currentColor;border-radius:2px}
.track .marker{background:none;border:1px dashed #edb071;min-width:6px}
.legend{border-top:1px solid var(--border);padding:12px 16px;font-size:11px}
.inspect{position:sticky;top:14px;overflow-wrap:anywhere}.inspect h2,.record,.inspect dl{padding:14px 16px;margin:0}
.inspect h2 span{float:right;color:#ddc48b;font-weight:400;font-size:12px}.record,.inspect dl{border-top:1px solid var(--border)}
.record b,.link b,dd b{margin-right:6px;font:12px monospace}.record p{margin:6px 0}
.inspect dl{display:grid;grid-template-columns:auto minmax(0,1fr);gap:4px 14px;font-size:12px}
dt{grid-row:span 2}dd{margin:0;color:var(--muted)}dd:nth-of-type(even){margin-bottom:7px}.changed{color:var(--text-primary)}
.method{margin-top:16px;max-width:840px}.method summary{cursor:pointer}.method p{margin-top:8px}
@media(max-width:1120px){.split{grid-template-columns:minmax(0,1fr)}.inspect{position:static}.overview{grid-template-columns:repeat(4,1fr)}.time{grid-column:1/-1}.overview .time{display:flex;align-items:baseline;flex-wrap:wrap;gap:8px}}
@media(max-width:650px){.overview{grid-template-columns:1fr 1fr}.row,.axis{grid-template-columns:40% minmax(0,1fr) 68px;gap:6px;padding-right:10px}.axis span:nth-child(2){display:none}.axis span:nth-child(3){font-size:10px}.name strong,.change{font-size:11px}.chips{gap:2px;padding:0 8px 10px}.chips button{font-size:11px}.findings .copy-value{margin-left:0}.finder input{width:100%}.legend{gap:6px}}
</style>
