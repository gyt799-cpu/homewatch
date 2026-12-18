<script setup>
import { onMounted, ref, watch } from 'vue'
import LineChart from './LineChart.vue'
import { api } from '../api'

const props = defineProps({
  deviceId: [Number, String],
  charts: { type: Array, required: true }, // [{title, unit, max, lines:[{key, name, color}]}]
})

const RANGES = [
  { label: '1小时', sec: 3600 },
  { label: '6小时', sec: 21600 },
  { label: '24小时', sec: 86400 },
  { label: '7天', sec: 604800 },
]
const range = ref(3600)
const hist = ref({})
const loading = ref(false)

async function load() {
  const keys = [...new Set(props.charts.flatMap((c) => c.lines.map((l) => l.key)))]
  if (!keys.length) return
  loading.value = true
  try {
    hist.value = await api(`/devices/${props.deviceId}/history?keys=${encodeURIComponent(keys.join(','))}&range=${range.value}`, { silent: true })
  } finally {
    loading.value = false
  }
}

onMounted(load)
watch(() => [props.deviceId, range.value], load)
defineExpose({ reload: load })
</script>

<template>
  <div>
    <div class="section-title">
      <span>历史趋势</span>
      <div class="spacer"></div>
      <div class="row">
        <button v-for="r in RANGES" :key="r.sec" class="btn btn-sm"
          :class="{ 'btn-primary': range === r.sec }" @click="range = r.sec">{{ r.label }}</button>
      </div>
    </div>
    <div class="grid grid-2">
      <div v-for="c in charts" :key="c.title" class="card">
        <div class="card-title">{{ c.title }}</div>
        <LineChart :unit="c.unit" :max="c.max"
          :series="c.lines.map((l) => ({ name: l.name, color: l.color, data: hist[l.key] || [] }))" />
      </div>
    </div>
  </div>
</template>
