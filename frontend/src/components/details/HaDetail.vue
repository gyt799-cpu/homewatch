<script setup>
import { computed, ref } from 'vue'
import HaEntity from '../HaEntity.vue'
import HistoryCharts from '../HistoryCharts.vue'
import { api, toast } from '../../api'

const props = defineProps({ dev: Object })
const emit = defineEmits(['refresh'])

const DOMAIN_ZH = {
  all: '全部', pinned: '已置顶', light: '灯光', switch: '开关', climate: '空调', cover: '窗帘',
  fan: '风扇', sensor: '传感器', binary_sensor: '二元传感', person: '人员', scene: '场景',
  script: '脚本', button: '按钮', lock: '门锁', media_player: '媒体', vacuum: '扫地机',
  automation: '自动化', input_boolean: '虚拟开关', humidifier: '加湿器', water_heater: '热水器',
}

const domain = ref('all')
const kw = ref('')
const onlyOn = ref(false)

const d = computed(() => props.dev.data || {})
const m = computed(() => props.dev.metrics || {})
const entities = computed(() => d.value.entities || [])
const pinnedSet = computed(() => new Set(d.value.pinned || []))

const domainTabs = computed(() => {
  const counts = {}
  for (const e of entities.value) counts[e.domain] = (counts[e.domain] || 0) + 1
  const arr = [{ key: 'all', count: entities.value.length }]
  if (pinnedSet.value.size) arr.push({ key: 'pinned', count: pinnedSet.value.size })
  for (const [k, v] of Object.entries(counts)) arr.push({ key: k, count: v })
  return arr
})

const filtered = computed(() => {
  const q = kw.value.trim().toLowerCase()
  return entities.value.filter((e) => {
    if (domain.value === 'pinned' && !pinnedSet.value.has(e.entity_id)) return false
    if (domain.value !== 'all' && domain.value !== 'pinned' && e.domain !== domain.value) return false
    if (onlyOn.value && !['on', 'open', 'playing', 'home', 'heat', 'cool'].includes(e.state)) return false
    if (q && !`${e.name} ${e.entity_id}`.toLowerCase().includes(q)) return false
    return true
  })
})

async function togglePin(eid) {
  const set = new Set(pinnedSet.value)
  if (set.has(eid)) set.delete(eid)
  else set.add(eid)
  await api(`/devices/${props.dev.id}/options`, { method: 'PATCH', body: { pinned: [...set].join(',') } })
  toast(set.has(eid) ? '已置顶到监控大屏' : '已取消置顶', 'success')
  setTimeout(() => emit('refresh'), 600)
}

const charts = [
  {
    title: '开启设备与在家人数', unit: '',
    lines: [
      { key: 'lights_on', name: '开着的灯', color: '#fbbf24' },
      { key: 'switches_on', name: '开着的开关', color: '#38bdf8' },
      { key: 'persons_home', name: '在家人数', color: '#34d399' },
    ],
  },
  {
    title: '不可用实体数', unit: '个',
    lines: [{ key: 'unavailable', name: '不可用', color: '#f87171' }],
  },
]
</script>

<template>
  <div>
    <div class="grid grid-4 mb">
      <div class="card stat"><span class="label">位置 / 版本</span><span class="value" style="font-size:16px">{{ d.location_name || '-' }} <small>v{{ d.version || '-' }}</small></span></div>
      <div class="card stat"><span class="label">开着的灯 / 开关</span><span class="value">{{ m.lights_on ?? '-' }} / {{ m.switches_on ?? '-' }}</span></div>
      <div class="card stat"><span class="label">在家人数</span><span class="value c-ok">{{ m.persons_home ?? '-' }}<small>人</small></span></div>
      <div class="card stat"><span class="label">总实体 / 不可用</span><span class="value">{{ m.entities ?? '-' }} / <span :class="m.unavailable ? 'c-warn' : ''">{{ m.unavailable ?? '-' }}</span></span></div>
    </div>

    <div class="card">
      <div class="row wrap mb">
        <input v-model="kw" class="input" style="max-width: 260px; height: 32px" placeholder="搜索设备名或 entity_id" />
        <label class="row small" style="cursor: pointer">
          <label class="switch"><input type="checkbox" v-model="onlyOn" /><span></span></label>
          <span>只看开启/在家</span>
        </label>
        <div class="spacer"></div>
        <span class="small muted">点击 ☆ 可将常用开关置顶到监控大屏</span>
      </div>

      <div class="tabs">
        <button v-for="t in domainTabs" :key="t.key" :class="{ active: domain === t.key }" @click="domain = t.key">
          {{ DOMAIN_ZH[t.key] || t.key }} ({{ t.count }})
        </button>
      </div>

      <div v-if="!filtered.length" class="empty">无匹配实体</div>
      <div v-else class="ent-grid">
        <HaEntity v-for="e in filtered" :key="e.entity_id" :entity="e" :device-id="dev.id"
          :pinned="pinnedSet.has(e.entity_id)" @pin="togglePin" @changed="emit('refresh')" />
      </div>
    </div>

    <HistoryCharts :device-id="dev.id" :charts="charts" />
  </div>
</template>

<style scoped>
.ent-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px; }
</style>
