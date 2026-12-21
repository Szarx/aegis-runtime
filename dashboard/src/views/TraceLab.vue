<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import type { TraceDetail } from '../api/types'
import { formatDate, formatDuration } from '../domain'
import { importRuns, ImportError, maxBytes } from '../lab/import'
import { sampleRuns, titles } from '../lab/sample'
import RunComparison from '../components/RunComparison.vue'
import Icon from '../components/Icon.vue'

const props = defineProps<{ online?: TraceDetail[]; integrated?: boolean }>()
const files = shallowRef<TraceDetail[]>([])
const samples = sampleRuns()
const runs = computed(() => props.online ?? (files.value.length ? files.value : samples))
const demo = computed(() => !props.online && !files.value.length)
const revision = ref(0)
const a = ref(0), b = ref(1), busy = ref(false), error = ref('')
const input = ref<HTMLInputElement>()
let generation = 0
function reset() {
  generation++
  busy.value = false
  error.value = ''
  files.value = []
  a.value = 0
  b.value = 1
}
function swap() { [a.value,b.value] = [b.value,a.value] }
function select(side: 'a'|'b', event: Event) {
  const index = Number((event.target as HTMLSelectElement).value)
  if (index === (side === 'a' ? b : a).value) swap()
  else (side === 'a' ? a : b).value = index
}
function label(run: TraceDetail, index: number) {
  const t = run.trace
  if (demo.value) return titles[index]
  return [index + 1, t.agent_names[0] || 'Trace', formatDate(t.start_time_unix_nano),
    formatDuration(t.duration_ns), t.trace_id.slice(0,8)].join(' · ')
}
async function open(event: Event) {
  const el = event.target as HTMLInputElement
  const selected = Array.from(el.files ?? [])
  el.value = ''
  if (!selected.length) return
  const current = ++generation
  busy.value = true
  error.value = ''
  try {
    if (selected.length > 2) throw new ImportError('一次可打开一或两份 JSONL。')
    const groups: TraceDetail[][] = []
    for (const file of selected) {
      if (file.size > maxBytes) throw new ImportError('单份文件最多 4 MiB。')
      const bytes = new Uint8Array(await file.arrayBuffer())
      if (current !== generation) return
      try { groups.push(importRuns(bytes)) }
      catch (e) { if (e instanceof ImportError) throw new ImportError('文件 ' + (groups.length + 1) + ' · ' + e.message); throw e }
    }
    const all = groups.flat()
    if (new Set(all.map(r => r.trace.trace_id)).size !== all.length)
      throw new ImportError('两份文件包含相同的 Trace ID，请选取独立的完整运行。')
    revision.value++
    files.value = all
    a.value = 0
    b.value = groups.length === 2 ? groups[0].length : all.length - 1
  } catch(e) {
    if (current === generation) error.value = (e instanceof ImportError ? e.message : '读取失败，请重选文件。') + ' 原视图已保留。'
  } finally { if (current === generation) busy.value = false }
}
onBeforeUnmount(() => { generation++ })
</script>

<template>
  <section class="lab">
    <header class="lab-head">
      <div>
        <p v-if="!integrated" class="wordmark"><Icon name="shield" :size="20" /> Aegis <span>/</span> Trace Lab</p>
        <h1>{{ online ? '对比两次运行' : '轨迹实验室' }}</h1>
        <p class="subtitle">{{ online ? '当前 Collector 快照 · 只读' : '本地分析 · 文件仅在当前页面读取，刷新或离开即清除。' }}</p>
      </div>
      <div v-if="!online" class="tools">
        <button v-if="!demo || busy" class="secondary-button" @click="reset">清除并返回示例</button>
        <input ref="input" type="file" hidden multiple accept=".jsonl,.ndjson" @change="open" />
        <button class="primary-button" :disabled="busy" @click="input?.click()"><Icon name="folder" :size="16" />{{ busy ? '读取中…' : '打开 JSONL' }}</button>
      </div>
    </header>
    <p v-if="error" class="notice error-notice" role="alert">{{ error }}</p>
    <details v-if="!online" class="guide">
      <summary>{{ demo ? '合成示例 · 退款助手' : '本地文件 · ' + files.length + ' 条运行' }}　如何分析自己的 Agent？</summary>
      <p>安装 Python SDK、Policy 和 Runtime 后，在仓库根目录运行下方示例。打开生成的 artifacts/trace-lab/orders.jsonl，分别选择基线和候选。一次可打开 1–2 份，每份最多 4 MiB、200 条运行、2,000 个节点，每条运行最多 500 个节点。文件依次排列，各文件内按开始时间升序。</p>
      <code>python examples/trace-lab/agent.py</code>
      <p>已有应用可使用 aegis.init(service_name="orders", output_path="artifacts/orders.jsonl")，退出前调用 aegis.shutdown()。只打开可信的 SDK 导出。审批与阻止均为历史快照。</p>
    </details>
    <div v-if="runs.length > 1" class="picker">
      <template v-for="side in (['a','b'] as const)" :key="side">
        <button v-if="side === 'b'" class="swap secondary-button" aria-label="交换基线和候选" title="交换基线和候选" @click="swap">⇄</button>
        <label><strong :class="side">{{ side === 'a' ? 'A 基线' : 'B 候选' }}</strong>
          <select :value="side === 'a' ? a : b" @change="select(side,$event)">
            <option v-for="(run,i) in runs" :key="run.trace.trace_id" :value="i">{{ label(run,i) }}</option>
          </select>
        </label>
      </template>
    </div>
    <RunComparison :key="(demo ? 'demo' : 'runs' + revision + '-') + a + '-' + b" :base="runs[a]" :candidate="runs.length > 1 ? runs[b] : undefined" />
  </section>
</template>

<style scoped>
.lab{max-width:1380px;margin:auto}
.lab-head,.tools,.wordmark,.picker label{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.lab-head{justify-content:space-between;margin-bottom:18px}
.wordmark{font-size:15px;font-weight:600;margin-bottom:28px;color:#c9d4ef}
.wordmark span{color:#64646c}
.tools button{min-height:36px}
.guide{font-size:12px;color:var(--muted);margin-bottom:18px}
.guide summary{cursor:pointer;width:fit-content;color:#bbc6e4}
.guide p,.guide code{display:block;max-width:860px;overflow-wrap:anywhere;margin-top:9px}
.guide code{color:#c5daca}
.picker{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);gap:12px;align-items:center;margin-bottom:18px}
.picker label{flex-wrap:nowrap;font-size:12px;min-width:0}
.picker strong{white-space:nowrap}
.picker select{flex:1;height:38px;background:var(--surface)}
.a{color:#9ab3f2}.b{color:#78d3b5}
.swap{font-size:19px;line-height:1;padding:6px 10px}
@media(max-width:800px){.picker{grid-template-columns:minmax(0,1fr) auto;gap:8px}.swap{grid-column:2;grid-row:1 / 3}}
</style>
