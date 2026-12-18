<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import Icon from '../components/Icon.vue'
import Modal from '../components/Modal.vue'
import HaEntity from '../components/HaEntity.vue'
import { api, toast } from '../api'

const router = useRouter()
const haDev = ref(null)
const loading = ref(true)
const subTab = ref('overview') // overview | env | all
const kw = ref('')
const showEdit = ref(false)
const editTab = ref('lights')
const editKw = ref('')
const editLights = ref([])
const editDevices = ref([])
const ctrlEntity = ref(null)
const optimistic = ref({}) // entity_id -> state
const busyId = ref(null)
const now = ref(new Date())
let pollTimer
let clockTimer

const NOISE_RE = /(指示灯|防闪烁|水印|弹出|SD卡|静音|睡眠模式|移动侦测|移动追踪|宽动态|微光全彩|遥控器|预约|速冻|ADB)/i
const STATE_ZH = {
  on: '开启', off: '关闭', home: '在家', not_home: '离家', open: '打开', closed: '关闭',
  opening: '打开中', closing: '关闭中', locked: '已锁', unlocked: '未锁', playing: '播放中',
  paused: '暂停', idle: '待机', heat: '制热', cool: '制冷', auto: '自动', dry: '除湿',
  fan_only: '送风', docked: '已回充', cleaning: '清扫中', returning: '回充中', standby: '待机',
  unavailable: '离线', unknown: '未知',
}
const WEATHER_ZH = {
  sunny: '晴', 'clear-night': '晴夜', partlycloudy: '多云间晴', cloudy: '多云', rainy: '小雨',
  pouring: '大雨', snowy: '雪', fog: '雾', windy: '大风', lightning: '雷电',
}

async function load() {
  try {
    const ov = await api('/overview', { silent: true })
    const dev = (ov.devices || []).find((d) => d.type === 'homeassistant' && d.enabled)
    if (!dev) { haDev.value = null; return }
    haDev.value = await api(`/devices/${dev.id}/state`, { silent: true })
  } finally {
    loading.value = false
  }
}

const entities = computed(() => haDev.value?.data?.entities || [])
const entityMap = computed(() => {
  const m = {}
  for (const e of entities.value) m[e.entity_id] = e
  return m
})

function stateOf(e) {
  return optimistic.value[e.entity_id] ?? e.state
}

function isOn(e) {
  const s = stateOf(e)
  return ['on', 'open', 'playing', 'home', 'unlocked', 'cleaning', 'heat', 'cool', 'auto', '自定义'].includes(s)
}

function shortName(name) {
  return String(name || '')
    .replace(/^(情景Mesh三键开关Ultra|znsn蓝牙Mesh开关单键（单火）|Ai 智能二键Mesh开关（单火版）|卡瑞琪ProS1智能晾衣架|云米互联网燃气热水器\w+\s*\d*L?|小米智能摄像机3\s*云台版|小爱音箱Pro|米家空气净化器\s*5)\s*\*?\s*/i, '')
    .replace(/\s+(开关\s*开关|开关|灯光|晾衣架|空气净化器|热水器|音箱|功能)$/g, '')
    .replace(/\s+/g, ' ')
    .trim() || name
}

// 顶部时钟与天气/室内温湿度
const clockText = computed(() => {
  const d = now.value
  const p = (n) => String(n).padStart(2, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}`
})
const dateText = computed(() => {
  const d = now.value
  const p = (n) => String(n).padStart(2, '0')
  const w = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][d.getDay()]
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${w}`
})
const weatherInfo = computed(() => {
  const w = entities.value.find((e) => e.domain === 'weather' && e.state !== 'unavailable')
  if (w) {
    return {
      temp: w.attrs?.temperature != null ? `${w.attrs.temperature}°` : '',
      desc: WEATHER_ZH[w.state] || w.state,
    }
  }
  const t = entities.value.find(
    (e) => e.domain === 'sensor' && (e.device_class === 'temperature' || e.unit === '°C')
      && !/冰箱|冷冻|冷藏|CPU/i.test(e.name) && e.state !== 'unavailable' && e.state !== 'unknown',
  )
  const h = entities.value.find(
    (e) => e.domain === 'sensor' && (e.device_class === 'humidity' || /湿度/.test(e.name))
      && e.state !== 'unavailable' && e.state !== 'unknown',
  )
  if (t || h) {
    return {
      temp: t ? `${t.state}°` : '',
      desc: h ? `室内湿度 ${h.state}%` : '室内温度',
    }
  }
  return null
})

// 自动/自定义 灯光胶囊列表
const lightItems = computed(() => {
  const saved = haDev.value?.options?.home_lights
  if (Array.isArray(saved) && saved.length) {
    return saved.map((id) => entityMap.value[id]).filter(Boolean)
  }
  const list = []
  for (const e of entities.value) {
    if (e.state === 'unavailable') continue
    if (e.entity_id.startsWith('switch.cam_')) continue
    if (NOISE_RE.test(e.name)) continue
    if (e.domain === 'light') list.push(e)
    else if (e.domain === 'switch' && /(灯|开关|键|电源|插座|电脑|客厅|卧室|厨房|卫生间|玄关|阳台|餐厅|走廊)/.test(e.name) && !/冰箱|热水器|摄像机/.test(e.name)) {
      list.push(e)
    }
  }
  return list.slice(0, 12)
})

// 自动/自定义 设备大卡片列表
const deviceItems = computed(() => {
  const saved = haDev.value?.options?.home_devices
  if (Array.isArray(saved) && saved.length) {
    return saved.map((id) => entityMap.value[id]).filter(Boolean)
  }
  const APPLIANCE_DOMAINS = new Set(['climate', 'water_heater', 'cover', 'fan', 'vacuum', 'media_player', 'humidifier', 'lock'])
  const list = entities.value.filter(
    (e) => APPLIANCE_DOMAINS.has(e.domain) && e.state !== 'unavailable' && !/ADB$/i.test(e.name),
  )
  return list.slice(0, 12)
})

// 环境传感器列表
const envItems = computed(() =>
  entities.value.filter(
    (e) => e.domain === 'sensor'
      && !e.entity_id.startsWith('sensor.cam_')
      && !/backup/i.test(e.entity_id)
      && e.state !== 'unavailable' && e.state !== 'unknown'
      && (e.unit || ['temperature', 'humidity', 'pm25', 'battery', 'power', 'energy', 'illuminance'].includes(e.device_class)),
  ).slice(0, 40),
)

// 全部实体搜索
const allFiltered = computed(() => {
  const q = kw.value.trim().toLowerCase()
  return entities.value.filter((e) => {
    if (!q && e.entity_id.startsWith('switch.cam_')) return false
    if (q && !`${e.name} ${e.entity_id}`.toLowerCase().includes(q)) return false
    return true
  }).slice(0, 80)
})

function deviceIcon(e) {
  if (e.domain === 'light') return 'bulb'
  if (e.domain === 'climate') return 'wind'
  if (e.domain === 'water_heater') return 'drop'
  if (e.domain === 'cover') return 'curtain'
  if (e.domain === 'fan') return 'fan'
  if (e.domain === 'vacuum') return 'vacuum'
  if (e.domain === 'media_player') return /电视|tv/i.test(e.name + e.entity_id) ? 'tv' : 'speaker'
  if (e.domain === 'lock') return 'settings'
  return 'power'
}

function deviceSub(e) {
  const s = stateOf(e)
  const zh = STATE_ZH[s] ?? s
  const a = e.attrs || {}
  if (e.domain === 'climate' || e.domain === 'water_heater') {
    const t = a.temperature ?? a.current_temperature
    const cur = a.current_temperature != null && a.temperature != null ? ` · 当前 ${a.current_temperature}°C` : ''
    return t != null ? `${zh} · ${t}°C${cur}` : zh
  }
  if (e.domain === 'cover') return a.current_position != null ? `${zh} · ${a.current_position}%` : zh
  if (e.domain === 'fan') return a.percentage != null && isOn(e) ? `${zh} · ${a.percentage}%` : zh
  if (e.domain === 'vacuum') return a.battery_level != null ? `• ${zh} | ${a.battery_level}%` : zh
  if (e.domain === 'media_player') return a.media_title ? `${zh} · ${a.media_title}` : zh
  return zh
}

function deviceProgress(e) {
  const a = e.attrs || {}
  if (e.domain === 'vacuum' && a.battery_level != null) return a.battery_level
  if (e.domain === 'cover' && a.current_position != null) return a.current_position
  if (e.domain === 'fan' && a.percentage != null) return a.percentage
  if (e.domain === 'water_heater' && a.temperature != null && a.min_temp != null && a.max_temp != null) {
    return Math.round(((a.temperature - a.min_temp) / Math.max(1, a.max_temp - a.min_temp)) * 100)
  }
  return null
}

async function callService(e, domain, service, data = {}) {
  if (!haDev.value) return
  busyId.value = e.entity_id
  try {
    const r = await api(`/devices/${haDev.value.id}/action`, {
      method: 'POST',
      body: { name: 'call_service', payload: { domain, service, entity_id: e.entity_id, data } },
    })
    const changed = r.result?.find((x) => x.entity_id === e.entity_id)
    if (changed) optimistic.value = { ...optimistic.value, [e.entity_id]: changed.state }
    setTimeout(async () => {
      await load()
      const next = { ...optimistic.value }
      delete next[e.entity_id]
      optimistic.value = next
    }, 900)
  } catch (err) {
    toast('控制失败：' + err.message, 'error')
  } finally {
    busyId.value = null
  }
}

function onLightClick(e) {
  if (busyId.value === e.entity_id) return
  const next = isOn(e) ? 'off' : 'on'
  optimistic.value = { ...optimistic.value, [e.entity_id]: next }
  callService(e, e.domain, 'toggle')
}

function onDeviceClick(e) {
  if (['fan', 'switch', 'input_boolean', 'humidifier'].includes(e.domain)) {
    const next = isOn(e) ? 'off' : 'on'
    optimistic.value = { ...optimistic.value, [e.entity_id]: next }
    callService(e, e.domain, 'toggle')
    return
  }
  ctrlEntity.value = e
}

function stepTemp(e, delta) {
  const a = e.attrs || {}
  const step = a.target_temp_step || 1
  const cur = Number(a.temperature ?? a.current_temperature ?? 26)
  const val = Math.min(a.max_temp ?? 65, Math.max(a.min_temp ?? 16, cur + delta * step))
  callService(e, e.domain, 'set_temperature', { temperature: val })
}

// 编辑面板
function openEdit() {
  editLights.value = lightItems.value.map((e) => e.entity_id)
  editDevices.value = deviceItems.value.map((e) => e.entity_id)
  editKw.value = ''
  showEdit.value = true
}

const editCandidates = computed(() => {
  const q = editKw.value.trim().toLowerCase()
  const doms = editTab.value === 'lights'
    ? new Set(['light', 'switch', 'input_boolean'])
    : new Set(['climate', 'water_heater', 'cover', 'fan', 'vacuum', 'media_player', 'humidifier', 'lock', 'switch', 'scene', 'script'])
  return entities.value.filter((e) => {
    if (!doms.has(e.domain)) return false
    if (!q && e.entity_id.startsWith('switch.cam_')) return false
    if (q && !`${e.name} ${e.entity_id}`.toLowerCase().includes(q)) return false
    return true
  }).slice(0, 80)
})

function togglePick(id) {
  const arr = editTab.value === 'lights' ? editLights.value : editDevices.value
  const i = arr.indexOf(id)
  if (i >= 0) arr.splice(i, 1)
  else arr.push(id)
}

async function saveEdit() {
  await api(`/devices/${haDev.value.id}/options`, {
    method: 'PATCH',
    body: { home_lights: editLights.value, home_devices: editDevices.value },
  })
  toast('已保存家居面板布局', 'success')
  showEdit.value = false
  await load()
}

async function resetEdit() {
  await api(`/devices/${haDev.value.id}/options`, {
    method: 'PATCH',
    body: { home_lights: [], home_devices: [] },
  })
  toast('已恢复自动筛选', 'success')
  showEdit.value = false
  await load()
}

onMounted(() => {
  load()
  pollTimer = setInterval(() => { if (!document.hidden) load() }, 5000)
  clockTimer = setInterval(() => { now.value = new Date() }, 1000)
})
onBeforeUnmount(() => {
  clearInterval(pollTimer)
  clearInterval(clockTimer)
})
</script>

<template>
  <div class="ha-wrap">
    <div v-if="loading" class="empty">连接 Home Assistant 中…</div>

    <div v-else-if="!haDev" class="card empty" style="max-width: 540px; margin: 40px auto; padding: 52px 20px">
      <Icon name="home" :size="36" class="muted" />
      <div style="font-size: 16px; color: var(--text); margin: 12px 0 6px">尚未添加 Home Assistant</div>
      <div class="small muted mb">接入 Home Assistant 后，可在此一键控制全屋灯光、空调、窗帘与家电</div>
      <button class="btn btn-primary" @click="router.push('/devices?add=1')"><Icon name="plus" :size="15" /> 添加 Home Assistant</button>
    </div>

    <div v-else class="ha-stage">
      <!-- 顶部时钟与天气状态胶囊（仿图2顶部条） -->
      <div class="clock-bar">
        <div class="row" style="gap: 12px">
          <span class="clock-time mono">{{ clockText }}</span>
          <span class="clock-date">{{ dateText }}</span>
        </div>
        <div class="spacer"></div>
        <div v-if="weatherInfo" class="row weather">
          <Icon name="sun" :size="15" class="w-ico" />
          <b v-if="weatherInfo.temp">{{ weatherInfo.temp }}</b>
          <span class="small">{{ weatherInfo.desc }}</span>
        </div>
        <button class="icon-btn" title="自定义面板设备" @click="openEdit"><Icon name="sliders" :size="15" /></button>
      </div>

      <!-- 概览主控（灯光胶囊 + 设备磨砂卡） -->
      <template v-if="subTab === 'overview'">
        <div class="grp-label">
          <span>灯光与开关</span>
          <span class="muted small">{{ lightItems.filter(isOn).length }}/{{ lightItems.length }} 开启</span>
        </div>
        <div v-if="!lightItems.length" class="glass-empty">暂无灯光设备，点击右上角调谐图标挑选常用开关</div>
        <div v-else class="light-grid">
          <button v-for="e in lightItems" :key="e.entity_id" class="light-pill"
            :class="{ on: isOn(e), busy: busyId === e.entity_id }" @click="onLightClick(e)">
            <span class="pill-medallion"><Icon :name="e.domain === 'light' ? 'bulb' : 'power'" :size="17" /></span>
            <span class="pill-name ellipsis" :title="e.name">{{ shortName(e.name) }}</span>
          </button>
        </div>

        <div class="grp-label" style="margin-top: 22px">
          <span>设备</span>
          <span class="muted small">点击控制 / 调温</span>
        </div>
        <div v-if="!deviceItems.length" class="glass-empty">暂无家电设备，点击右上角图标自定义添加</div>
        <div v-else class="dev-grid">
          <div v-for="e in deviceItems" :key="e.entity_id" class="dev-tile"
            :class="{ on: isOn(e), busy: busyId === e.entity_id }" @click="onDeviceClick(e)">
            <div class="row" style="gap: 12px; align-items: center">
              <div class="dev-ico"><Icon :name="deviceIcon(e)" :size="22" /></div>
              <div style="min-width: 0; flex: 1">
                <div class="dev-name ellipsis" :title="e.name">{{ shortName(e.name) }}</div>
                <div class="dev-sub ellipsis">{{ deviceSub(e) }}</div>
              </div>
              <button class="ctrl-dot" title="更多调节" @click.stop="ctrlEntity = e">
                <Icon name="sliders" :size="13" />
              </button>
            </div>
            <div v-if="deviceProgress(e) != null" class="dev-bar">
              <i :style="{ width: Math.max(4, Math.min(100, deviceProgress(e))) + '%' }"></i>
            </div>
          </div>
        </div>
      </template>

      <!-- 环境传感器视图 -->
      <template v-else-if="subTab === 'env'">
        <div class="grp-label"><span>环境与设备状态</span><span class="muted small">{{ envItems.length }} 项</span></div>
        <div class="env-grid">
          <div v-for="e in envItems" :key="e.entity_id" class="env-card">
            <div class="small text2 ellipsis" :title="e.name">{{ shortName(e.name) }}</div>
            <div class="env-val mono">{{ e.state }} <small>{{ e.unit || '' }}</small></div>
          </div>
        </div>
      </template>

      <!-- 全部实体搜索 -->
      <template v-else>
        <div class="row mb">
          <input v-model="kw" class="input" placeholder="搜索全部实体（名称或 entity_id）" />
          <button class="btn btn-sm" @click="openEdit">自定义概览</button>
        </div>
        <div class="all-grid">
          <HaEntity v-for="e in allFiltered" :key="e.entity_id" :entity="e" :device-id="haDev.id" compact
            @changed="load" />
        </div>
      </template>

      <!-- 底部悬浮子页签（仿图2底部圆角浮岛） -->
      <div class="ha-dock">
        <button :class="{ active: subTab === 'overview' }" @click="subTab = 'overview'">
          <Icon name="home" :size="15" /> 概览
        </button>
        <button :class="{ active: subTab === 'env' }" @click="subTab = 'env'">
          <Icon name="temp" :size="15" /> 环境
        </button>
        <button :class="{ active: subTab === 'all' }" @click="subTab = 'all'">
          <Icon name="devices" :size="15" /> 全部
        </button>
        <button @click="openEdit">
          <Icon name="sliders" :size="15" /> 定制
        </button>
      </div>
    </div>

    <!-- 设备精细控制弹窗（空调/热水器调温、窗帘、扫地机、风扇、媒体） -->
    <Modal v-if="ctrlEntity" :title="shortName(ctrlEntity.name)" width="420px" @close="ctrlEntity = null">
      <div class="small muted mb mono">{{ ctrlEntity.entity_id }} · 当前：{{ deviceSub(entityMap[ctrlEntity.entity_id] || ctrlEntity) }}</div>
      <template v-for="cur in [entityMap[ctrlEntity.entity_id] || ctrlEntity]" :key="cur.entity_id">
        <div v-if="cur.domain === 'climate' || cur.domain === 'water_heater'" class="col" style="gap: 14px">
          <div class="row" style="justify-content: center; gap: 18px; padding: 12px 0">
            <button class="btn" style="width: 48px; height: 48px; font-size: 20px" @click="stepTemp(cur, -1)">−</button>
            <div style="text-align: center">
              <div class="mono" style="font-size: 32px; font-weight: 700">{{ cur.attrs?.temperature ?? '-' }}°C</div>
              <div v-if="cur.attrs?.current_temperature != null" class="small muted">当前 {{ cur.attrs.current_temperature }}°C</div>
            </div>
            <button class="btn" style="width: 48px; height: 48px; font-size: 20px" @click="stepTemp(cur, 1)">+</button>
          </div>
          <div class="row" style="justify-content: center">
            <button class="btn btn-primary" @click="callService(cur, cur.domain, 'turn_on')">开启</button>
            <button class="btn btn-danger" @click="callService(cur, cur.domain, 'turn_off')">关闭</button>
          </div>
        </div>

        <div v-else-if="cur.domain === 'cover'" class="row" style="justify-content: center; gap: 10px; padding: 12px 0">
          <button class="btn btn-primary" @click="callService(cur, 'cover', 'open_cover')"><Icon name="up" :size="15" /> 打开</button>
          <button class="btn" @click="callService(cur, 'cover', 'stop_cover')">暂停</button>
          <button class="btn" @click="callService(cur, 'cover', 'close_cover')"><Icon name="down" :size="15" /> 关闭</button>
        </div>

        <div v-else-if="cur.domain === 'fan'" class="col" style="gap: 14px">
          <div class="row" style="justify-content: center">
            <button class="btn btn-primary" @click="callService(cur, 'fan', 'turn_on')">开启</button>
            <button class="btn btn-danger" @click="callService(cur, 'fan', 'turn_off')">关闭</button>
          </div>
          <div class="field">
            <label>风速档位 ({{ cur.attrs?.percentage ?? 0 }}%)</label>
            <input type="range" min="0" max="100" step="10" :value="cur.attrs?.percentage ?? 0"
              @change="(ev) => callService(cur, 'fan', 'set_percentage', { percentage: Number(ev.target.value) })" />
          </div>
        </div>

        <div v-else-if="cur.domain === 'vacuum'" class="row" style="justify-content: center; gap: 10px; padding: 12px 0">
          <button class="btn btn-primary" @click="callService(cur, 'vacuum', 'start')">开始清扫</button>
          <button class="btn" @click="callService(cur, 'vacuum', 'pause')">暂停</button>
          <button class="btn" @click="callService(cur, 'vacuum', 'return_to_base')">回充</button>
        </div>

        <div v-else-if="cur.domain === 'media_player'" class="col" style="gap: 14px">
          <div class="row" style="justify-content: center; gap: 8px">
            <button class="btn btn-primary" @click="callService(cur, 'media_player', 'media_play_pause')">播放 / 暂停</button>
            <button class="btn" @click="callService(cur, 'media_player', 'turn_on')">开机</button>
            <button class="btn btn-danger" @click="callService(cur, 'media_player', 'turn_off')">关机</button>
          </div>
          <div v-if="cur.attrs?.volume_level != null" class="field">
            <label>音量 ({{ Math.round(cur.attrs.volume_level * 100) }}%)</label>
            <input type="range" min="0" max="100" :value="Math.round(cur.attrs.volume_level * 100)"
              @change="(ev) => callService(cur, 'media_player', 'volume_set', { volume_level: Number(ev.target.value) / 100 })" />
          </div>
        </div>

        <div v-else class="row" style="justify-content: center; padding: 12px 0">
          <button class="btn btn-primary" @click="callService(cur, cur.domain, 'toggle')">切换开关</button>
        </div>
      </template>
    </Modal>

    <!-- 定制概览面板弹窗 -->
    <Modal v-if="showEdit" title="定制智能家居概览面板" width="560px" @close="showEdit = false">
      <div class="tabs" style="margin-top: -6px">
        <button :class="{ active: editTab === 'lights' }" @click="editTab = 'lights'">灯光与开关 ({{ editLights.length }})</button>
        <button :class="{ active: editTab === 'devices' }" @click="editTab = 'devices'">家电设备 ({{ editDevices.length }})</button>
      </div>
      <input v-model="editKw" class="input mb" placeholder="搜索实体名或 entity_id…" />
      <div class="pick-list">
        <label v-for="e in editCandidates" :key="e.entity_id" class="pick-row">
          <input type="checkbox" :checked="(editTab === 'lights' ? editLights : editDevices).includes(e.entity_id)"
            @change="togglePick(e.entity_id)" />
          <div style="min-width: 0; flex: 1">
            <div class="ellipsis">{{ e.name }}</div>
            <div class="small muted mono ellipsis">{{ e.entity_id }} · {{ STATE_ZH[e.state] ?? e.state }}</div>
          </div>
        </label>
      </div>
      <template #foot>
        <button class="btn btn-ghost btn-sm" @click="resetEdit">恢复自动筛选</button>
        <div class="spacer"></div>
        <button class="btn btn-ghost" @click="showEdit = false">取消</button>
        <button class="btn btn-primary" @click="saveEdit">保存布局</button>
      </template>
    </Modal>
  </div>
</template>

<style scoped>
.ha-wrap { max-width: 780px; margin: 0 auto; padding: 14px 14px 96px; }

/* 氛围渐变磨砂主舞台（仿图2蓝金渐变背景） */
.ha-stage {
  position: relative;
  border-radius: 26px;
  padding: 20px 18px 22px;
  background:
    radial-gradient(520px 380px at 12% 18%, rgba(14, 116, 179, 0.42), transparent 68%),
    radial-gradient(460px 340px at 88% 78%, rgba(217, 119, 6, 0.44), transparent 68%),
    radial-gradient(360px 280px at 22% 86%, rgba(180, 83, 9, 0.34), transparent 70%),
    linear-gradient(165deg, #102033 0%, #192b3d 48%, #2e251c 100%);
  border: 1px solid rgba(255, 255, 255, 0.12);
  box-shadow: 0 22px 60px rgba(0, 0, 0, 0.48);
}

/* 顶部时钟/天气玻璃条 */
.clock-bar {
  display: flex; align-items: center; gap: 10px;
  padding: 12px 16px; border-radius: 18px; margin-bottom: 18px;
  background: rgba(15, 23, 42, 0.36); backdrop-filter: blur(18px);
  border: 1px solid rgba(255, 255, 255, 0.08);
}
.clock-time { font-size: 20px; font-weight: 700; color: #f8fafc; letter-spacing: 0.5px; }
.clock-date { font-size: 13px; color: rgba(226, 232, 240, 0.72); }
.weather { color: rgba(248, 250, 252, 0.9); gap: 5px; }
.w-ico { color: #fbbf24; }
.icon-btn {
  width: 30px; height: 30px; border-radius: 50%; border: none; cursor: pointer;
  background: rgba(255, 255, 255, 0.1); color: #e2e8f0;
  display: flex; align-items: center; justify-content: center; transition: 0.15s;
}
.icon-btn:hover { background: rgba(255, 255, 255, 0.2); }

.grp-label {
  display: flex; align-items: center; justify-content: space-between;
  font-size: 13px; color: rgba(226, 232, 240, 0.78); font-weight: 500;
  margin-bottom: 10px; padding: 0 4px;
}

/* 灯光大胶囊双列按钮（Bubble Card 风格） */
.light-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
@media (min-width: 680px) { .light-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }

.light-pill {
  height: 54px; padding: 6px 14px 6px 8px; border-radius: 999px; cursor: pointer;
  display: flex; align-items: center; gap: 11px; min-width: 0; font-family: inherit;
  color: #e2e8f0; text-align: left;
  background: rgba(15, 30, 52, 0.44); backdrop-filter: blur(18px);
  border: 1px solid rgba(255, 255, 255, 0.09);
  transition: all 0.2s ease;
}
.light-pill:hover { background: rgba(25, 48, 80, 0.56); transform: translateY(-1px); }
.light-pill:active { transform: scale(0.98); }
.light-pill.on {
  background: linear-gradient(135deg, rgba(251, 191, 36, 0.34), rgba(245, 158, 11, 0.2));
  border-color: rgba(251, 191, 36, 0.52);
  color: #fff;
  box-shadow: 0 4px 18px rgba(245, 158, 11, 0.22);
}
.light-pill.busy { opacity: 0.7; }

.pill-medallion {
  width: 38px; height: 38px; border-radius: 50%; flex-shrink: 0;
  background: rgba(255, 255, 255, 0.12); color: rgba(226, 232, 240, 0.85);
  display: flex; align-items: center; justify-content: center; transition: 0.2s;
}
.light-pill.on .pill-medallion {
  background: rgba(251, 191, 36, 0.92); color: #1e1404;
  box-shadow: 0 0 14px rgba(251, 191, 36, 0.55);
}
.pill-name { font-size: 13.5px; font-weight: 500; flex: 1; }

/* 设备大圆角磨砂卡片 */
.dev-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
@media (min-width: 680px) { .dev-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }

.dev-tile {
  border-radius: 18px; padding: 15px 14px 13px; cursor: pointer;
  background: rgba(20, 26, 36, 0.42); backdrop-filter: blur(20px);
  border: 1px solid rgba(255, 255, 255, 0.1);
  display: flex; flex-direction: column; justify-content: space-between; min-height: 88px;
  transition: all 0.2s ease;
}
.dev-tile:hover { background: rgba(30, 40, 56, 0.52); transform: translateY(-1px); }
.dev-tile.on {
  background: linear-gradient(145deg, rgba(217, 119, 6, 0.32), rgba(146, 64, 14, 0.22));
  border-color: rgba(251, 191, 36, 0.42);
}
.dev-ico {
  width: 38px; height: 38px; border-radius: 12px; flex-shrink: 0;
  background: rgba(255, 255, 255, 0.1); color: rgba(226, 232, 240, 0.85);
  display: flex; align-items: center; justify-content: center;
}
.dev-tile.on .dev-ico { background: rgba(56, 189, 248, 0.22); color: #7dd3fc; }
.dev-name { font-size: 14px; font-weight: 600; color: #f8fafc; }
.dev-sub { font-size: 12px; color: rgba(226, 232, 240, 0.72); margin-top: 2px; }
.ctrl-dot {
  width: 26px; height: 26px; border-radius: 50%; border: none; cursor: pointer; flex-shrink: 0;
  background: rgba(255, 255, 255, 0.08); color: rgba(226, 232, 240, 0.7);
  display: flex; align-items: center; justify-content: center;
}
.ctrl-dot:hover { background: rgba(255, 255, 255, 0.2); color: #fff; }
.dev-bar { height: 4px; border-radius: 4px; background: rgba(255, 255, 255, 0.12); margin-top: 12px; overflow: hidden; }
.dev-bar > i { display: block; height: 100%; border-radius: 4px; background: linear-gradient(90deg, #fbbf24, #f59e0b); }

/* 环境与全部视图 */
.env-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; }
.env-card {
  padding: 13px 14px; border-radius: 16px;
  background: rgba(15, 23, 42, 0.42); backdrop-filter: blur(16px);
  border: 1px solid rgba(255, 255, 255, 0.09);
}
.env-val { font-size: 20px; font-weight: 600; color: #f8fafc; margin-top: 6px; }
.env-val small { font-size: 12px; color: rgba(226, 232, 240, 0.7); }
.all-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 10px; }
.glass-empty { padding: 24px; text-align: center; color: rgba(226, 232, 240, 0.6); font-size: 13px; border-radius: 16px; background: rgba(15, 23, 42, 0.28); }

/* 底部圆角悬浮子导航（仿图2底部浮岛） */
.ha-dock {
  margin-top: 24px; padding: 6px; border-radius: 999px;
  background: rgba(18, 16, 14, 0.56); backdrop-filter: blur(20px);
  border: 1px solid rgba(255, 255, 255, 0.1);
  display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px;
}
.ha-dock button {
  height: 40px; border: none; border-radius: 999px; background: transparent;
  color: rgba(226, 232, 240, 0.72); font-size: 13px; font-weight: 500; cursor: pointer;
  display: inline-flex; align-items: center; justify-content: center; gap: 6px; font-family: inherit;
  transition: 0.18s;
}
.ha-dock button.active {
  background: rgba(255, 255, 255, 0.14); color: #fbbf24;
}

.pick-list { max-height: 340px; overflow: auto; display: flex; flex-direction: column; gap: 6px; }
.pick-row {
  display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-radius: 10px;
  background: rgba(2, 6, 23, 0.35); cursor: pointer;
}
.pick-row:hover { background: rgba(148, 163, 184, 0.1); }
input[type='range'] { width: 100%; accent-color: #fbbf24; }

@media (max-width: 560px) {
  .ha-wrap { padding: 8px 8px 92px; }
  .ha-stage { padding: 14px 12px 16px; border-radius: 20px; }
  .light-pill { height: 50px; padding: 5px 10px 5px 6px; gap: 8px; }
  .pill-medallion { width: 34px; height: 34px; }
  .pill-name { font-size: 12.5px; }
}
</style>
