<script setup>
import { computed } from 'vue'
import HaEntity from '../HaEntity.vue'
import { api } from '../../api'

const props = defineProps({ dev: Object })
const emit = defineEmits(['refresh'])
const m = computed(() => props.dev.metrics)
const s = computed(() => props.dev.summary || {})

async function unpin(id) {
  const list = String(props.dev.options.pinned || '').split(',').map((x) => x.trim()).filter((x) => x && x !== id)
  await api(`/devices/${props.dev.id}/options`, { method: 'PATCH', body: { pinned: list.join(',') } })
  setTimeout(() => emit('refresh'), 800)
}
</script>

<template>
  <div>
    <div class="grid grid-4" style="gap: 8px">
      <div class="stat"><span class="label">开着的灯</span><span class="value">{{ m.lights_on ?? '-' }}</span></div>
      <div class="stat"><span class="label">开着的开关</span><span class="value">{{ m.switches_on ?? '-' }}</span></div>
      <div class="stat"><span class="label">在家</span><span class="value">{{ m.persons_home ?? '-' }}<small>人</small></span></div>
      <div class="stat"><span class="label">不可用</span><span class="value" :class="m.unavailable ? 'c-warn' : ''">{{ m.unavailable ?? '-' }}</span></div>
    </div>
    <div v-if="s.pinned?.length" class="ents mt">
      <HaEntity v-for="e in s.pinned" :key="e.entity_id" :entity="e" :device-id="dev.id" pinned compact
        @pin="unpin" @changed="emit('refresh')" />
    </div>
    <div v-else class="muted small mt">进入详情页点击实体的 ☆ 可将常用设备置顶到这里，直接开关控制。</div>
  </div>
</template>

<style scoped>
.ents { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; }
</style>
