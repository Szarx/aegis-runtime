<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { QueryChannel } from '../api/client'
import { decodeMaintenance, maintenancePath, storageError, storageHelp, storageLabels, type StorageSummary } from '../api/maintenance'
import CopyValue from '../components/CopyValue.vue'

const props = defineProps<{ token: string }>()
const data = shallowRef<StorageSummary>()
const busy = ref(false), error = ref(''), checked = ref<Date | null>(null)
const channel = new QueryChannel()
let active = true
const bytes = computed(() => {
  const value = data.value?.bytes
  if (value == null) return '—'
  if (value < 1024n) return value.toString() + ' B'
  const units = ['KiB', 'MiB', 'GiB', 'TiB', 'PiB', 'EiB']
  let scale = 1024n, index = 0
  while (value >= scale * 1024n && index < units.length - 1) { scale *= 1024n; index++ }
  return `${value / scale}.${value % scale * 10n / scale} ${units[index]}`
})
const date = (value: string) => new Date(value).toLocaleString('zh-CN', {
  timeZone: 'UTC', hour12: false,
}) + ' UTC'

async function refresh() {
  busy.value = true
  error.value = ''
  try {
    await channel.run(maintenancePath, props.token, decodeMaintenance, value => {
      // When a connected database stops responding, retain the last measured capacity with its timestamp.
      if (value.status === 'database_unavailable' && data.value?.bytes != null) {
        error.value = storageHelp.database_unavailable
        return
      }
      data.value = value
      checked.value = new Date()
    })
  } catch (e) {
    if (active) error.value = storageError(e)
  } finally {
    if (active) busy.value = false
  }
}
onMounted(() => { void refresh() })
onBeforeUnmount(() => { active = false; channel.cancel() })
</script>

<template>
  <div class="page-heading">
    <div><h1>数据维护</h1><p class="subtitle">检查 PostgreSQL 存储与迁移，核对清理和恢复结果。</p></div>
    <button class="secondary-button" :disabled="busy" @click="refresh">{{ busy ? '查询中…' : '刷新存储' }}</button>
  </div>
  <p v-if="error" role="alert" class="notice error-notice">{{ error }} <span v-if="data">下方为上次查询结果。</span></p>
  <p v-if="busy || checked" class="muted small maintenance-time" role="status">{{ busy ? '正在检查数据库…' : checked && '查询时间 ' + date(checked.toISOString()) }}</p>
  <section v-if="data" class="panel maintenance-panel" aria-labelledby="storage-heading">
    <div class="storage-title"><h2 id="storage-heading">存储概况</h2><strong role="status">{{ error ? '上次状态 · ' : '' }}{{ storageLabels[data.status] }}</strong></div>
    <p>{{ storageHelp[data.status] }}</p>
    <dl class="storage-metrics">
      <div><dt>已应用迁移</dt><dd>{{ data.applied.join('、') || '尚无可用记录' }}</dd><small>本版本要求 {{ data.expected.join('、') }}</small></div>
      <div><dt>Span 表占用</dt><dd>{{ bytes }}</dd><small>包含索引，删除后空间可供数据库复用。</small></div>
      <div><dt>最早收到的 Span</dt><dd>{{ data.oldest ? date(data.oldest) : data.bytes !== null ? '尚无 Span' : '暂不可查' }}</dd></div>
    </dl>
    <p v-if="data.restoredAt">副本验证时间 {{ date(data.restoredAt) }} · <a href="#/traces">查看恢复的追踪</a></p>
  </section>
  <div class="maintenance-grid">
    <section class="panel maintenance-panel" aria-labelledby="retention-heading">
      <h2 id="retention-heading">最近一次清理</h2>
      <dl v-if="data?.last" class="receipt">
        <div><dt>删除范围</dt><dd>{{ data.last.traces.toString() }} 条 Trace · {{ data.last.spans.toString() }} 个 Span</dd></div>
        <div><dt>接收截止</dt><dd>{{ date(data.last.cutoff) }}</dd></div>
        <div><dt>提交时间</dt><dd>{{ date(data.last.appliedAt) }}</dd></div>
        <div><dt>操作 ID</dt><dd><CopyValue :value="data.last.id" label="清理操作 ID" /></dd></div>
      </dl>
      <p v-else>{{ data?.bytes != null ? '还没有已提交的清理。' : '清理记录暂不可查。' }}</p>
    </section>
    <section class="panel maintenance-panel" aria-labelledby="workflow-heading">
      <h2 id="workflow-heading">在 Collector 主机维护</h2>
      <ol>
        <li>用预检确认数据库、schema 和迁移状态。
          <CopyValue value="python -m aegis_collector maintenance status" label="预检命令" />
        </li>
        <li>创建并检查备份，恢复时准备独立空库。</li>
        <li>按 UTC 接收截止日预览，检查选中及保留数量。确认后提交预览 ID，再刷新本页核对回执。</li>
      </ol>
      <p class="muted small">清理按整条 Trace 执行，保留已关联的审批和治理证据。浏览器只读。</p>
    </section>
  </div>
</template>

<style scoped>
.maintenance-time { margin: 0 0 12px; min-height: 1.2em; }
.maintenance-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 330px), 1fr)); gap: 16px; margin-top: 16px; }
.maintenance-panel { padding: 20px; min-width: 0; }
.maintenance-panel p { margin: 10px 0 0; }
.maintenance-panel a { text-decoration: underline; text-underline-offset: 3px; }
.storage-title { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 8px; }
.storage-title strong { color: var(--accent); font-size: 13px; }
.storage-metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 185px), 1fr)); gap: 16px; margin-top: 20px; }
.storage-metrics div { padding-top: 12px; border-top: 1px solid var(--border); }
.storage-metrics dd { font-size: 16px; margin: 6px 0; }
dt, small { color: var(--muted); font-size: 12px; }
.receipt div { display: grid; grid-template-columns: 5em 1fr; align-items: baseline; gap: 8px; margin-top: 12px; }
dd, li { overflow-wrap: anywhere; min-width: 0; }
.maintenance-panel ol { display: grid; gap: 12px; padding-inline-start: 20px; margin: 14px 0 0; }
.maintenance-panel li .copy-value { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px; }
@media (max-width: 450px) { .maintenance-panel { padding: 14px; } }
</style>
