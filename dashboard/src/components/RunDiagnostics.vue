<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import type { TraceDetail } from '../api/types'
import { diagnose, type Finding } from '../lab/diagnostics'
import { displayName, formatDuration } from '../domain'

const props = defineProps<{ detail: TraceDetail }>()
defineEmits<{ select: [id: string] }>()
const result = computed(() => diagnose(props.detail))
const cursors = reactive<Record<string,number>>({})
watch(result, () => { for (const key of Object.keys(cursors)) delete cursors[key] })
const copy = computed(() => ({
  denied: ['执行被阻止', '查看匹配规则和权限，工具未执行。'],
  failure: ['模型或工具异常', '查看异常类型与相邻步骤，核实业务是否已生效。'],
  request: ['审批请求快照', '先核实是否创建审批单，再按 Action ID 查询。'],
  repeat: ['连续同名工具', '最长连续 ' + result.value.longest + ' 次。核对批处理范围和停止条件。'],
  retry: ['异常后再次调用', result.value.retries + ' 对同名调用。核对重试上限与幂等性。'],
  usage: ['用量不完整', '检查模型响应与流式用量配置。'],
  slow: ['耗时最长', '按已记录的调用时长排序，可能含等待与流式消费。'],
}))
function item(f: Finding) { return f.spans[cursors[f.kind] ?? 0]! }
function move(f: Finding, step: number) {
  cursors[f.kind] = ((cursors[f.kind] ?? 0) + step + f.spans.length) % f.spans.length
}
</script>

<template>
  <section v-if="result.findings.length" aria-label="运行诊断" class="panel insights">
    <header><h2>运行诊断</h2><span>{{ result.incomplete ? '已忽略断链分支的重复计数' : '基于已收节点' }} · 同名调用可能处理不同输入</span></header>
    <div v-for="finding in result.findings" :key="finding.kind" class="finding">
      <strong :class="finding.kind">{{ copy[finding.kind][0] }}</strong>
      <span>{{ copy[finding.kind][1] }}</span>
      <div class="evidence">
        <template v-if="finding.spans.length > 1">
          <button class="page-button" :aria-label="copy[finding.kind][0] + '上一条'" @click="move(finding,-1)">‹</button>
          <small>{{ (cursors[finding.kind] ?? 0)+1 }} / {{ finding.spans.length }}</small>
          <button class="page-button" :aria-label="copy[finding.kind][0] + '下一条'" @click="move(finding,1)">›</button>
        </template>
        <button class="jump" :title="item(finding).name" @click="$emit('select', item(finding).span_id)">
          <span>{{ displayName(item(finding).name) }}</span>
          <small v-if="finding.kind==='slow'">{{ formatDuration(item(finding).end_time_unix_nano - item(finding).start_time_unix_nano) }}</small> ↘
        </button>
      </div>
    </div>
    <details><summary>判断依据</summary><p>只连接父节点完整、同一直属父节点下时间相邻的同服务同名工具。重叠、同起点、拒绝、审批请求会打断连续计数。连续三次起提示。异常后再调用仅提示候选，无法判断参数或副作用。点击节点将重置筛选。</p></details>
  </section>
</template>

<style scoped>
.insights{margin-bottom:16px;font-size:12px;color:var(--muted)}
header,.finding{display:flex;align-items:center;padding:10px 16px;gap:12px;flex-wrap:wrap}
header{justify-content:space-between;font-size:11px}h2{color:var(--text-primary)}
.finding{border-top:1px solid var(--border)}strong{min-width:104px;color:#c8cfdb;font-weight:500}
.denied,.failure{color:var(--coral)}.repeat,.retry,.request{color:var(--warning-text)}
.evidence,.jump{display:flex;align-items:center;gap:7px;min-width:0;max-width:100%}
.evidence{margin-left:auto}.evidence small{white-space:nowrap}.page-button{padding:2px 8px;min-width:28px;font-size:15px}
.jump{border:0;background:transparent;padding:4px;color:#b6cafa;min-height:28px}.jump:hover{text-decoration:underline}
.jump span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:210px}
details{font-size:11px;padding:9px 16px;border-top:1px solid var(--border)}summary{cursor:pointer}details p{margin-top:6px}
@media(max-width:680px){.finding{gap:5px;align-items:start;flex-direction:column}.evidence{margin:0}.jump span{max-width:130px}}
</style>
