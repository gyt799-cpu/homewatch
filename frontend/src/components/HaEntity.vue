<script setup>
import { computed, ref } from 'vue'
import Icon from './Icon.vue'
import { api, toast } from '../api'
import { fmtAgo } from '../utils'

const props = defineProps({ entity: Object, deviceId: [Number, String], pinned: Boolean, compact: Boolean })
const emit = defineEmits(['pin', 'changed'])
const busy = ref(false)
const localState = ref(null)

const TOGGLE = ['light', 'switch', 'fan', 'input_boolean', 'automation', 'humidifier']
const STATE_ZH = {
  on: '开', off: '关', home: '在家', not_home: '离家', open: '打开', closed: '关闭', opening: '打开中', closing: '关闭中',
  locked: '已锁', unlocked: '未锁', unavailable: '不可用', unknown: '未知', playing: '播放中', paused: '暂停', idle: '空闲',
  heat: '制热', cool: '制冷', auto: '自动', dry: '除湿', fan_only: '送风', docked: '已回充', cleaning: '清扫中', returning: '回充中',
  standby: '待机',
}
const DOMAIN_ICON = { light: 'bulb', switch: 'power', fan: 'refresh', cover: 'up', climate: 'temp', camera: 'camera', person: 'home', lock: 'settings' }

const e = computed(() => props.entity)
const state = computed(() => localState.value ?? e.value.state)
const isOn = computed(() => ['on', 'open', 'playing', 'home', 'unlocked', 'cleaning', 'heat', 'cool', 'auto'].includes(state.value))
const unavailable = computed(() => ['unavailable', 'unknown'].includes(state.value) && !['scene', 'script', 'button'].includes(e.value.domain))
const display = computed(() => {
  const s = state.value
  if (e.value.domain === 'sensor' && e.value.unit) return `${s} ${e.value.unit}`
  if (e.value.domain === 'binary_sensor') {
    const dc = e.value.device_class
    if (dc === 'door' || dc === 'window' || dc === 'opening') return s === 'on' ? '打开' : '关闭'
    if (dc === 'motion' || dc === 'occupancy' || dc === 'presence') return s === 'on' ? '有人' : '无人'
    if (dc === 'moisture') return s === 'on' ? '漏水' : '正常'
  }
  if (['scene', 'script', 'button'].includes(e.value.domain)) return ''
  return STATE_ZH[s] ?? s
})

async function call(domain, service, data = {}) {
  busy.value = true
  try {
    const r = await api(`/devices/${props.deviceId}/action`, {
      method: 'POST', body: { name: 'call_service', payload: { domain, service, entity_id: e.value.entity_id, data } },
    })
    const changed = r.result?.find((x) => x.entity_id === e.value.entity_id)
    if (changed) localState.value = changed.state
    setTimeout(() => { localState.value = null; emit('changed') }, 1500)
  } catch (err) {
    toast('操作失败：' + err.message, 'error')
  } finally {
    busy.value = false
  }
}

function toggle() {
  if (!TOGGLE.includes(e.value.domain) || unavailable.value) return
  call(e.value.domain, 'toggle')
}

function setBrightness(ev) {
  call('light', 'turn_on', { brightness_pct: Number(ev.target.value) })
}

function setKelvin(ev) {
  call('light', 'turn_on', { color_temp_kelvin: Number(ev.target.value) })
}

function setTemp(delta) {
  const a = e.value.attrs
  const step = a.target_temp_step || 0.5
  const t = Math.min(a.max_temp ?? 35, Math.max(a.min_temp ?? 7, (a.temperature ?? 24) + delta * step))
  call('climate', 'set_temperature', { temperature: t })
}
</script>

<template>
  <div class="ent" :class="{ on: isOn, off: unavailable, clickable: TOGGLE.includes(e.domain) }" @click="toggle">
    <div class="row">
      <div class="ico"><Icon :name="DOMAIN_ICON[e.domain] || 'devices'" :size="16" /></div>
      <div class="ellipsis name" :title="e.entity_id">{{ e.name }}</div>
      <button class="btn btn-ghost btn-icon btn-sm star" :class="{ pinned }" title="置顶到首页" @click.stop="emit('pin', e.entity_id)">
        <Icon name="star" :size="14" />
      </button>
    </div>
    <div class="row" style="margin-top: 8px; min-height: 28px">
      <div class="state ellipsis" :class="{ 'c-ok': isOn }">{{ display }}</div>
      <div class="spacer"></div>
      <template v-if="!unavailable">
        <label v-if="TOGGLE.includes(e.domain)" class="switch" @click.stop>
          <input type="checkbox" :checked="isOn" :disabled="busy" @change="toggle" /><span></span>
        </label>
        <div v-else-if="e.domain === 'cover'" class="row" @click.stop>
          <button class="btn btn-sm btn-icon" :disabled="busy" @click="call('cover', 'open_cover')"><Icon name="up" :size="14" /></button>
          <button class="btn btn-sm" :disabled="busy" @click="call('cover', 'stop_cover')">停</button>
          <button class="btn btn-sm btn-icon" :disabled="busy" @click="call('cover', 'close_cover')"><Icon name="down" :size="14" /></button>
        </div>
        <button v-else-if="e.domain === 'scene' || e.domain === 'script'" class="btn btn-sm" :disabled="busy" @click.stop="call(e.domain, 'turn_on')">执行</button>
        <button v-else-if="e.domain === 'button'" class="btn btn-sm" :disabled="busy" @click.stop="call('button', 'press')">按下</button>
        <button v-else-if="e.domain === 'lock'" class="btn btn-sm" :disabled="busy" @click.stop="call('lock', state === 'locked' ? 'unlock' : 'lock')">{{ state === 'locked' ? '开锁' : '上锁' }}</button>
        <button v-else-if="e.domain === 'media_player'" class="btn btn-sm" :disabled="busy" @click.stop="call('media_player', 'media_play_pause')">播放/暂停</button>
        <div v-else-if="e.domain === 'vacuum'" class="row" @click.stop>
          <button class="btn btn-sm" :disabled="busy" @click="call('vacuum', 'start')">清扫</button>
          <button class="btn btn-sm" :disabled="busy" @click="call('vacuum', 'return_to_base')">回充</button>
        </div>
        <div v-else-if="e.domain === 'climate'" class="row" @click.stop>
          <button class="btn btn-sm btn-icon" :disabled="busy" @click="setTemp(-1)">−</button>
          <span class="mono small">{{ e.attrs.temperature ?? '-' }}°</span>
          <button class="btn btn-sm btn-icon" :disabled="busy" @click="setTemp(1)">+</button>
        </div>
      </template>
    </div>
    <div v-if="e.domain === 'light' && isOn && (e.attrs.brightness != null || e.attrs.min_color_temp_kelvin != null) && !compact" style="margin-top: 8px; display: flex; flex-direction: column; gap: 6px" @click.stop>
      <input type="range" min="1" max="100" step="1" :value="e.attrs.brightness != null ? Math.round(e.attrs.brightness / 2.55) : 100" style="width: 100%" @change="setBrightness" />
      <input v-if="e.attrs.min_color_temp_kelvin != null" type="range" :min="e.attrs.min_color_temp_kelvin" :max="e.attrs.max_color_temp_kelvin || 6500" step="50"
        :value="e.attrs.color_temp_kelvin || Math.round((e.attrs.min_color_temp_kelvin + (e.attrs.max_color_temp_kelvin || 6500)) / 2)"
        style="width: 100%; background: linear-gradient(90deg, #ff9d3b, #fff8eb, #8bc4ff)" @change="setKelvin" />
    </div>
    <div v-if="e.domain === 'climate' && e.attrs.current_temperature != null" class="small muted">室温 {{ e.attrs.current_temperature }}°</div>
    <div v-if="!compact" class="small muted ellipsis" style="margin-top: 4px">{{ fmtAgo(Date.parse(e.last_changed) / 1000) }}更新</div>
  </div>
</template>

<style scoped>
.ent { padding: 12px; border-radius: 12px; background: rgba(2, 6, 23, 0.35); border: 1px solid var(--border); transition: 0.15s; min-width: 0; }
.ent.clickable { cursor: pointer; }
.ent.clickable:hover { border-color: var(--border-strong); }
.ent.on { background: linear-gradient(135deg, rgba(52, 211, 153, 0.1), rgba(56, 189, 248, 0.05)); border-color: rgba(52, 211, 153, 0.25); }
.ent.off { opacity: 0.5; }
.ico { width: 28px; height: 28px; border-radius: 8px; display: flex; align-items: center; justify-content: center; background: rgba(148, 163, 184, 0.12); color: var(--text2); flex-shrink: 0; }
.ent.on .ico { background: rgba(52, 211, 153, 0.2); color: var(--ok); }
.name { flex: 1; font-size: 13px; }
.state { font-size: 15px; font-weight: 600; }
.star { opacity: 0.35; }
.star:hover, .star.pinned { opacity: 1; color: var(--warn); }
input[type='range'] { accent-color: var(--primary); }
</style>
