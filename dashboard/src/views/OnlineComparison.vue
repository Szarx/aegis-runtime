<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { ComparisonReader } from '../lab/online'
import { ApiError } from '../api/client'
import type { TraceDetail } from '../api/types'
import { maxSpans } from '../lab/import'
import TraceLab from './TraceLab.vue'

const props = defineProps<{ ids: string[]; token: string; returnTo: string }>()
const reader = new ComparisonReader()
const data = shallowRef<TraceDetail[]>()
const error = ref(''), busy = ref(false)
let version = 0
async function load() {
  const current = ++version
  error.value = ''
  busy.value = true
  data.value = undefined
  try {
    const results = await reader.load(props.ids, props.token)
    if (!results || version !== current) return
    if (results.some(run => run.spans.length > maxSpans)) error.value = '每条最多比较 500 个节点。请返回列表查看单条轨迹。'
    else data.value = results
  } catch (e) {
    if (version !== current) return
    error.value = e instanceof ApiError ? e.message : '无法读取运行，请重试。'
  } finally { if (version === current) busy.value = false }
}
onMounted(load)
onBeforeUnmount(() => { version++; reader.cancel() })
</script>
<template>
  <div class="controls">
    <a class="back-link" :href="returnTo">← 返回执行追踪</a>
    <button class="secondary-button" :disabled="busy" @click="load">重新读取两条运行</button>
  </div>
  <p v-if="busy" class="panel detail-state" role="status">正在读取两条运行…</p>
  <p v-else-if="error" class="notice error-notice" role="alert">{{ error }}</p>
  <TraceLab v-else-if="data" :online="data" integrated />
</template>
<style scoped>.controls{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:14px}.controls a{margin:0}</style>
