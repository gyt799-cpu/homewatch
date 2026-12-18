<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import Icon from '../components/Icon.vue'
import Modal from '../components/Modal.vue'
import CamImage from '../components/CamImage.vue'
import LivePlayer from '../components/LivePlayer.vue'
import { api, store, toast } from '../api'
import { fmtBits, fmtRate, fmtTime, fmtUptime, LABEL_ZH } from '../utils'

const router = useRouter()
const isAdmin = computed(() => store.role === 'admin')
const overview = ref({ devices: [], active_alerts: 0 })
const cityWeather = ref(null)
const showWeatherModal = ref(false)
const weatherInput = ref('')
const weatherSaving = ref(false)
const haState = ref(null)
const frigateStates = ref([])
const loading = ref(true)
const refreshing = ref(false)
const hideOfflineCam = ref(true)
const now = ref(new Date())
const optimistic = ref({})
const busyId = ref(null)
// 滑块本地跟手草稿值（60fps 实时拖动 + 松手后短暂锁定，彻底避免 5s 轮询回弹卡顿）
const sliderDraft = ref({})
const sliderTimers = {}
const draggingSliders = new Set()

function setSliderDraft(key, val) {
  draggingSliders.add(key)
  clearTimeout(sliderTimers[key])
  sliderDraft.value = { ...sliderDraft.value, [key]: val }
  // 兜底：若拖回原值未触发 change，1.5s 无变动自动释放锁定
  sliderTimers[key] = setTimeout(() => {
    draggingSliders.delete(key)
    const nxt = { ...sliderDraft.value }
    delete nxt[key]
    sliderDraft.value = nxt
  }, 3000)
}

function commitSliderDraft(key, val, sendFn) {
  draggingSliders.delete(key)
  sliderDraft.value = { ...sliderDraft.value, [key]: val }
  clearTimeout(sliderTimers[key])
  sliderTimers[key] = setTimeout(() => {
    if (draggingSliders.has(key)) return
    const nxt = { ...sliderDraft.value }
    delete nxt[key]
    sliderDraft.value = nxt
  }, 2200)
  sendFn(val)
}

function pctFill(val, min, max) {
  const span = Math.max(1, max - min)
  const p = Math.max(0, Math.min(100, ((val - min) / span) * 100))
  return `${p.toFixed(1)}%`
}

// 原地弹窗（无需切网页）
const liveCam = ref(null)
const activeEvent = ref(null)
const editMode = ref(false)
const showEdit = ref(false)
const editTab = ref('lights')
const editKw = ref('')
const editLights = ref([])
const editDevices = ref([])
const editHiddenWidgets = ref([])
const editAliases = ref({})

const BUILTIN_WIDGETS = [
  { key: 'fridge', label: '厨房 · 对开冰箱', desc: '中栏冰箱冷藏/冷冻温度卡片' },
  { key: 'preheat', label: '热水器预热', desc: '中栏热水器一键预热按钮' },
  { key: 'pc', label: '书房电脑', desc: '中栏书房电脑开关及顶部状态胶囊' },
  { key: 'env_card', label: '室内环境实时', desc: '右栏温湿度、PM2.5 与滤芯卡片' },
  { key: 'chips', label: '顶部状态胶囊条', desc: '横幅下方的天气、灯光、环境胶囊条' },
]

let pollTimer
let clockTimer

const NOISE_RE = /(指示灯|防闪烁|水印|弹出|SD卡|静音|睡眠|移动|宽动态|微光|遥控|预约|速冻|童锁|通电|提示音|显示屏|负离子|烟雾|巡航增压|UV灯|ADB)/i
const STATE_ZH = {
  on: '已开启', off: '已关闭', home: '在家', not_home: '离家', open: '已打开', closed: '已关闭',
  opening: '打开中', closing: '关闭中', locked: '已锁', unlocked: '未锁', playing: '播放中',
  paused: '已暂停', idle: '空闲', heat: '制热', cool: '制冷', auto: '自动', docked: '已回充',
  cleaning: '清扫中', standby: '待机', unavailable: '离线', unknown: '待机',
}
const WEATHER_ZH = {
  sunny: '晴', 'clear-night': '晴', partlycloudy: '多云间晴', cloudy: '阴', rainy: '雨',
  pouring: '大雨', snowy: '雪', fog: '雾', windy: '大风',
}

async function load(manual = false) {
  if (manual) refreshing.value = true
  try {
    const [ov, wRes] = await Promise.all([
      api('/overview', { silent: !manual }),
      api(`/weather${manual ? '?force=1' : ''}`, { silent: true }).catch(() => null),
    ])
    overview.value = ov
    if (wRes) cityWeather.value = wRes
    const devs = ov.devices || []
    const ha = devs.find((d) => d.type === 'homeassistant' && d.enabled)
    const frigs = devs.filter((d) => d.type === 'frigate' && d.enabled)
    const [haRes, ...frigRes] = await Promise.all([
      ha ? api(`/devices/${ha.id}/state`, { silent: true }).catch(() => null) : Promise.resolve(null),
      ...frigs.map((f) => api(`/devices/${f.id}/state`, { silent: true }).catch(() => null)),
    ])
    haState.value = haRes
    frigateStates.value = frigRes.filter(Boolean)
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

function openWeatherModal() {
  weatherInput.value = cityWeather.value?.city || ''
  showWeatherModal.value = true
}

async function saveCityWeather(clear = false) {
  weatherSaving.value = true
  try {
    const city = clear ? '' : weatherInput.value.trim()
    const r = await api('/settings/weather', { method: 'PUT', body: { city } })
    cityWeather.value = r
    weatherInput.value = r.city || ''
    toast(r.enabled ? `已获取「${r.name || r.city}」实时天气` : '已清除自定义城市天气', 'success')
  } finally {
    weatherSaving.value = false
  }
}

function dayLabel(dateStr, idx) {
  if (idx === 0) return '今天'
  if (idx === 1) return '明天'
  if (idx === 2) return '后天'
  return String(dateStr || '').slice(5)
}

// ---------- 时间与问候 ----------
const greeting = computed(() => {
  const h = now.value.getHours()
  if (h < 6) return '夜深了'
  if (h < 11) return '早上好'
  if (h < 14) return '中午好'
  if (h < 18) return '下午好'
  return '晚上好'
})
const nowSec = computed(() => Math.floor(now.value.getTime() / 1000))

function shortAgo(ts) {
  if (!ts) return ''
  const s = Math.max(0, nowSec.value - Math.floor(ts))
  if (s < 15) return '刚才'
  if (s < 60) return `${s}秒前`
  if (s < 3600) return `${Math.floor(s / 60)}分钟前`
  if (s < 86400) return `${Math.floor(s / 3600)}小时前`
  return `${Math.floor(s / 86400)}天前`
}

function hostOf(url) {
  try { return new URL(url.includes('://') ? url : 'http://' + url).hostname } catch { return url }
}

// ---------- NAS 与 爱快（仅温度、网络、运行情况） ----------
const enabledDevices = computed(() => (overview.value.devices || []).filter((d) => d.enabled))
const infraDevices = computed(() => enabledDevices.value.filter((d) => d.type === 'fnos' || d.type === 'ikuai'))
const hasEnabledFrigate = computed(() => enabledDevices.value.some((d) => d.type === 'frigate'))
const hasEnabledHa = computed(() => enabledDevices.value.some((d) => d.type === 'homeassistant'))
const hiddenWidgets = computed(() => haState.value?.options?.home_hidden_widgets || [])
const showWidget = (key) => !hiddenWidgets.value.includes(key)
const showFridge = computed(() => showWidget('fridge') && Boolean(env.value.fridgeCool || env.value.fridgeFreeze))
const showPreheat = computed(() => showWidget('preheat') && Boolean(env.value.preheat))
const showPc = computed(() => showWidget('pc') && Boolean(env.value.pc))
const showEnvCard = computed(() => showWidget('env_card') && Boolean(env.value.temp || env.value.pm25))
const showLeftCol = computed(() => infraDevices.value.length > 0 || hasEnabledFrigate.value)
const showMidCol = computed(() => hasEnabledHa.value && (editMode.value || !haState.value || lightList.value.length > 0 || showFridge.value || showPreheat.value || showPc.value))
const showRightCol = computed(() => hasEnabledHa.value && (editMode.value || !haState.value || showEnvCard.value || applianceList.value.length > 0))
const visibleColCount = computed(() => (showLeftCol.value ? 1 : 0) + (showMidCol.value ? 1 : 0) + (showRightCol.value ? 1 : 0))
const hasCityWeather = computed(() => Boolean(cityWeather.value?.enabled && !cityWeather.value?.error && cityWeather.value?.temp != null))
const hasAnyChip = computed(() => {
  const showChips = showWidget('chips')
  const showHaChips = hasEnabledHa.value && showChips
  return Boolean(
    showChips
    && (hasCityWeather.value
      || (showHaChips && (env.value.weather || haState.value || env.value.temp || env.value.pm25 || showPc.value || env.value.heater))
      || (hasEnabledFrigate.value && cameras.value.length)
      || true) // 始终保留天气入口胶囊（除非用户主动隐藏胶囊条）
    || overview.value.active_alerts,
  )
})

// ---------- Frigate 紧凑小屏监控 ----------
const allEvents = computed(() => {
  const arr = []
  for (const f of frigateStates.value) {
    for (const e of f.data?.events || []) arr.push({ ...e, deviceId: f.id })
  }
  arr.sort((a, b) => (b.start_time || 0) - (a.start_time || 0))
  return arr
})

const hotByCam = computed(() => {
  const map = {}
  for (const e of allEvents.value) {
    const key = `${e.deviceId}:${e.camera}`
    if (map[key]) continue
    if (!e.end_time || (e.start_time && nowSec.value - e.start_time <= 90)) map[key] = e
  }
  return map
})

const cameras = computed(() => {
  const arr = []
  for (const f of frigateStates.value) {
    for (const c of f.data?.cameras || []) {
      const key = `${f.id}:${c.name}`
      arr.push({ ...c, key, deviceId: f.id, hot: hotByCam.value[key] || null })
    }
  }
  arr.sort((a, b) => Number(!!b.hot) - Number(!!a.hot) || Number(!!b.online) - Number(!!a.online))
  return arr
})

const visibleCameras = computed(() => (hideOfflineCam.value ? cameras.value.filter((c) => c.online) : cameras.value))
const camOnlineCount = computed(() => cameras.value.filter((c) => c.online).length)

const OBJ_GROUPS = [
  { key: 'person', name: '人', icon: 'walk', labels: ['person'] },
  { key: 'vehicle', name: '车', icon: 'car', labels: ['car', 'truck', 'bus', 'motorcycle', 'bicycle'] },
  { key: 'animal', name: '动物', icon: 'paw', labels: ['dog', 'cat', 'bird', 'horse', 'sheep', 'cow', 'bear'] },
]

// 目标检测分类画廊弹窗
const showObjModal = ref(false)
const objCategory = ref('person')
const objCamera = ref('all')
const objRangeHours = ref(24)
const objLoading = ref(false)
const objEvents = ref([])
const objPlaying = ref(null)

const objSummaries = computed(() =>
  OBJ_GROUPS.map((g) => {
    const set = new Set(g.labels)
    const hits = allEvents.value.filter((e) => set.has(e.label))
    return { ...g, count: hits.length, latest: hits[0] || null }
  }),
)

async function loadObjEvents() {
  if (!frigateStates.value.length) return
  objLoading.value = true
  objPlaying.value = null
  try {
    const grp = OBJ_GROUPS.find((g) => g.key === objCategory.value)
    const after = Math.floor(Date.now() / 1000) - objRangeHours.value * 3600
    const qs = new URLSearchParams({ limit: '100', after: String(after) })
    if (grp) qs.set('labels', grp.labels.join(','))
    if (objCamera.value !== 'all') qs.set('camera', objCamera.value)
    const lists = await Promise.all(
      frigateStates.value.map((f) =>
        api(`/frigate/${f.id}/events?${qs.toString()}`, { silent: true })
          .then((arr) => (Array.isArray(arr) ? arr.map((e) => ({ ...e, deviceId: f.id })) : []))
          .catch(() => []),
      ),
    )
    const merged = lists.flat().sort((a, b) => (b.start_time || 0) - (a.start_time || 0))
    objEvents.value = merged
  } finally {
    objLoading.value = false
  }
}

function openObjGallery(catKey) {
  objCategory.value = catKey
  objCamera.value = 'all'
  objPlaying.value = null
  showObjModal.value = true
  loadObjEvents()
}

function labelIcon(label) {
  if (label === 'person') return 'walk'
  if (['car', 'truck', 'bus', 'motorcycle', 'bicycle'].includes(label)) return 'car'
  if (['cat', 'dog', 'bird', 'horse', 'sheep', 'cow', 'bear'].includes(label)) return 'paw'
  return 'alert'
}

// ---------- Home Assistant 实时数据与控制 ----------
const haEntities = computed(() => haState.value?.data?.entities || [])
const entityMap = computed(() => {
  const m = {}
  for (const e of haEntities.value) m[e.entity_id] = e
  return m
})

function stateOf(e) {
  return optimistic.value[e.entity_id] ?? e.state
}
function isOn(e) {
  return ['on', 'open', 'playing', 'home', 'unlocked', 'cleaning', 'heat', 'cool', 'auto', '自定义'].includes(stateOf(e))
}
function areaOf(e) {
  const a = e?.area
  if (!a || a === '默认家庭' || /\d+\.\d+\.\d+/.test(a)) return ''
  return a
}

function cleanLabel(e) {
  const raw = String(e?.name || '')
  let s = raw
    .replace(/^(情景Mesh三键开关Ultra|znsn蓝牙Mesh开关单键（单火）|Ai 智能二键Mesh开关（单火版）|卡瑞琪ProS1智能晾衣架|云米互联网燃气热水器\w+\s*\d*L?|小米智能摄像机3\s*云台版|小爱音箱Pro|米家空气净化器\s*5)\s*\*?\s*/i, '')
    .replace(/\s+(开关\s*开关|开关左键|开关中键|开关右键|左键|中键|右键|开关|灯光|晾衣架|空气净化器|热水器|音箱|功能)$/g, '')
    .replace(/\s+/g, ' ')
    .trim()
  // 处理原本是纯型号+灯/开关/数字的情况
  if (!s || /^\d+$/.test(s) || s === '开关') {
    if (/晾衣架/.test(raw)) s = /灯/.test(raw) ? '晾衣架灯' : '晾衣架'
    else if (/净化器/.test(raw)) s = '空气净化器'
    else if (/热水器/.test(raw)) s = '热水器'
    else if (/小爱音箱/.test(raw)) s = '小爱音箱'
    else s = e.domain === 'light' ? '主灯' : '照明开关'
  }
  return s
}

function displayName(e) {
  const alias = haState.value?.options?.home_aliases?.[e.entity_id]
  if (alias && alias.trim()) return alias.trim()
  const base = cleanLabel(e)
  const area = areaOf(e)
  if (area && !base.includes(area)) return `${area} · ${base}`
  // 去掉类似 "餐厅 餐厅主灯" 的重复词
  const dedup = base.replace(/^(\S+)\s+\1/, '$1 ')
  return dedup.replace(/^(\S+)\s+/, '$1 · ')
}

function shortName(name) {
  return typeof name === 'object' ? displayName(name) : String(name || '')
}

// 顶部与右栏环境信息
const env = computed(() => {
  const ents = haEntities.value
  const valid = (e) => e && e.state !== 'unavailable' && e.state !== 'unknown'
  const weather = ents.find((e) => e.domain === 'weather' && valid(e))
  const temp = ents.find((e) => e.domain === 'sensor' && valid(e) && (e.device_class === 'temperature' || e.unit === '°C') && !/冰箱|冷冻|冷藏|CPU/i.test(e.name))
  const hum = ents.find((e) => e.domain === 'sensor' && valid(e) && (e.device_class === 'humidity' || /湿度/.test(e.name)))
  const pm25 = ents.find((e) => e.domain === 'sensor' && valid(e) && /pm2.?5/i.test(e.name + e.entity_id))
  const airQ = ents.find((e) => e.domain === 'sensor' && valid(e) && /空气质量/.test(e.name))
  const filter = ents.find((e) => e.domain === 'sensor' && valid(e) && /滤芯剩余寿命/.test(e.name) && !/冰箱/.test(e.name))
  const fridgeCool = ents.find((e) => e.domain === 'sensor' && valid(e) && /冷藏.*温度/.test(e.name))
  const fridgeFreeze = ents.find((e) => e.domain === 'sensor' && valid(e) && /冷冻.*温度/.test(e.name))
  const pc = ents.find((e) => e.domain === 'switch' && valid(e) && /电脑/.test(e.name) && !NOISE_RE.test(e.name))
  const preheat = ents.find((e) => e.domain === 'switch' && valid(e) && /一键预热/.test(e.name))
  const heater = ents.find((e) => e.domain === 'water_heater' && valid(e))
  return { weather, temp, hum, pm25, airQ, filter, fridgeCool, fridgeFreeze, pc, preheat, heater }
})

// 灯光快控列表
const lightList = computed(() => {
  const opts = haState.value?.options || {}
  const saved = opts.home_lights
  if (Array.isArray(saved) && (saved.length > 0 || opts.home_lights_custom)) {
    return saved.map((id) => entityMap.value[id]).filter(Boolean)
  }
  const list = []
  for (const e of haEntities.value) {
    const isTunableLight = e.domain === 'light' && lightHasBrightness(e)
    if (!isTunableLight && (e.state === 'unavailable' || e.state === 'unknown')) continue
    if (e.entity_id.startsWith('switch.cam_') || NOISE_RE.test(e.name)) continue
    if (e.domain === 'light') list.push(e)
    else if (
      e.domain === 'switch'
      && /(灯|主灯|射灯|开关|键|阴卧|餐厅|厨房|卧室|客厅|阳台|玄关|卫生间)/.test(e.name)
      && !/冰箱|热水器|摄像机|电脑|净化器/.test(e.name)
    ) {
      list.push(e)
    }
  }
  return list.slice(0, 10)
})

const lightsOnCount = computed(() => lightList.value.filter(isOn).length)

// 核心家电列表
const applianceList = computed(() => {
  const opts = haState.value?.options || {}
  const saved = opts.home_devices
  if (Array.isArray(saved) && (saved.length > 0 || opts.home_devices_custom)) {
    return saved.map((id) => entityMap.value[id]).filter(Boolean)
  }
  const doms = new Set(['climate', 'water_heater', 'cover', 'fan', 'vacuum', 'media_player', 'humidifier', 'lock'])
  return haEntities.value.filter((e) => doms.has(e.domain) && e.state !== 'unavailable' && !/ADB$/i.test(e.name)).slice(0, 10)
})

async function callHa(e, domain, service, data = {}) {
  if (!haState.value) return
  busyId.value = e.entity_id
  try {
    const r = await api(`/devices/${haState.value.id}/action`, {
      method: 'POST',
      silent: true,
      body: { name: 'call_service', payload: { domain, service, entity_id: e.entity_id, data } },
    })
    const ch = r.result?.find((x) => x.entity_id === e.entity_id)
    if (ch) optimistic.value = { ...optimistic.value, [e.entity_id]: ch.state }
    setTimeout(async () => {
      await load(false)
      const nxt = { ...optimistic.value }
      delete nxt[e.entity_id]
      optimistic.value = nxt
    }, 800)
  } catch (err) {
    // 撤销乐观状态
    const nxt = { ...optimistic.value }
    delete nxt[e.entity_id]
    optimistic.value = nxt
    toast('操作失败：' + err.message, 'error')
  } finally {
    busyId.value = null
  }
}

function mediaSupportsPower(e) {
  const sf = Number(e?.attrs?.supported_features || 0)
  return Boolean(sf & (128 | 256))
}

function mediaSupportsVolume(e) {
  const sf = Number(e?.attrs?.supported_features || 0)
  return e?.attrs?.volume_level != null || Boolean(sf & 4)
}

function volumeVal(e) {
  const k = `${e.entity_id}:vol`
  if (sliderDraft.value[k] != null) return sliderDraft.value[k]
  return Math.round((e.attrs?.volume_level ?? 0) * 100)
}

function fanPctVal(e) {
  const k = `${e.entity_id}:fan`
  if (sliderDraft.value[k] != null) return sliderDraft.value[k]
  return isOn(e) ? (e.attrs?.percentage ?? 50) : 0
}

function lightHasBrightness(e) {
  if (e?.domain !== 'light') return false
  const modes = e.attrs?.supported_color_modes || []
  return modes.some((m) => m && m !== 'onoff')
    || e.attrs?.brightness != null
    || e.attrs?.min_color_temp_kelvin != null
    || /灯带/.test(e.name || '')
}

function lightHasColorTemp(e) {
  if (e?.domain !== 'light') return false
  const modes = e.attrs?.supported_color_modes || []
  return modes.includes('color_temp')
    || e.attrs?.min_color_temp_kelvin != null
    || e.attrs?.color_temp_kelvin != null
    || e.attrs?.color_temp != null
}

function lightMinK(e) {
  return Number(e?.attrs?.min_color_temp_kelvin || 2700)
}

function lightMaxK(e) {
  return Number(e?.attrs?.max_color_temp_kelvin || 6500)
}

function lightBrightnessVal(e) {
  const k = `${e.entity_id}:bri`
  if (sliderDraft.value[k] != null) return sliderDraft.value[k]
  if (e.attrs?.brightness != null) return Math.max(1, Math.round(e.attrs.brightness / 2.55))
  return isOn(e) ? 100 : 0
}

function lightKelvinVal(e) {
  const k = `${e.entity_id}:ct`
  if (sliderDraft.value[k] != null) return sliderDraft.value[k]
  const minK = lightMinK(e)
  const maxK = lightMaxK(e)
  if (e.attrs?.color_temp_kelvin != null) return Math.round(e.attrs.color_temp_kelvin)
  if (e.attrs?.color_temp != null && e.attrs.color_temp > 0) return Math.max(minK, Math.min(maxK, Math.round(1e6 / e.attrs.color_temp)))
  return Math.round((minK + maxK) / 2)
}

function lightStateLabel(e) {
  const st = stateOf(e)
  if (st === 'unavailable') return '离线'
  if (st === 'unknown') return '未知'
  return isOn(e) ? '已开启' : '已关闭'
}

function setLightBrightness(e, pct) {
  const v = Math.max(1, Math.min(100, Number(pct)))
  optimistic.value = { ...optimistic.value, [e.entity_id]: 'on' }
  callHa(e, 'light', 'turn_on', { brightness_pct: v })
}

function setLightKelvin(e, kelvin) {
  const v = Math.max(lightMinK(e), Math.min(lightMaxK(e), Number(kelvin)))
  optimistic.value = { ...optimistic.value, [e.entity_id]: 'on' }
  callHa(e, 'light', 'turn_on', { color_temp_kelvin: v })
}

function callMedia(e, service) {
  if (!e || busyId.value === e.entity_id) return
  if (service === 'media_play') optimistic.value = { ...optimistic.value, [e.entity_id]: 'playing' }
  else if (service === 'media_pause') optimistic.value = { ...optimistic.value, [e.entity_id]: 'paused' }
  callHa(e, 'media_player', service)
}

function onAppIconClick(e) {
  if (editMode.value || e.domain === 'cover') return
  if (e.domain === 'media_player') {
    if (mediaSupportsPower(e)) toggleSwitch(e)
    else callMedia(e, stateOf(e) === 'playing' ? 'media_pause' : 'media_play')
    return
  }
  toggleSwitch(e)
}

function toggleSwitch(e) {
  if (!e || busyId.value === e.entity_id) return
  optimistic.value = { ...optimistic.value, [e.entity_id]: isOn(e) ? 'off' : 'on' }
  callHa(e, e.domain, 'toggle')
}

function stepTemp(e, delta) {
  const a = e.attrs || {}
  const step = a.target_temp_step || 1
  const cur = Number(a.temperature ?? a.current_temperature ?? 42)
  const val = Math.min(a.max_temp ?? 65, Math.max(a.min_temp ?? 16, cur + delta * step))
  callHa(e, e.domain, 'set_temperature', { temperature: val })
}

function appIcon(e) {
  if (e.domain === 'fan') return 'fan'
  if (e.domain === 'cover') return 'curtain'
  if (e.domain === 'water_heater') return 'drop'
  if (e.domain === 'climate') return 'wind'
  if (e.domain === 'vacuum') return 'vacuum'
  if (e.domain === 'media_player') return /电视|tv/i.test(e.name + e.entity_id) ? 'tv' : 'speaker'
  return 'power'
}

// 一键删除/隐藏单个卡片
async function patchHaOptions(patch) {
  if (!haState.value) return
  haState.value = { ...haState.value, options: { ...(haState.value.options || {}), ...patch } }
  try {
    await api(`/devices/${haState.value.id}/options`, { method: 'PATCH', body: patch })
  } catch (err) {
    toast('保存失败：' + err.message, 'error')
    await load(false)
  }
}

function removeLight(entityId) {
  const next = lightList.value.map((e) => e.entity_id).filter((id) => id !== entityId)
  patchHaOptions({ home_lights: next, home_lights_custom: true })
}

function removeAppliance(entityId) {
  const next = applianceList.value.map((e) => e.entity_id).filter((id) => id !== entityId)
  patchHaOptions({ home_devices: next, home_devices_custom: true })
}

function hideWidget(key) {
  const next = [...new Set([...hiddenWidgets.value, key])]
  patchHaOptions({ home_hidden_widgets: next })
}

// 定制智家面板弹窗
function openEdit() {
  editLights.value = lightList.value.map((e) => e.entity_id)
  editDevices.value = applianceList.value.map((e) => e.entity_id)
  editHiddenWidgets.value = [...hiddenWidgets.value]
  editAliases.value = { ...(haState.value?.options?.home_aliases || {}) }
  editKw.value = ''
  showEdit.value = true
}
const editCandidates = computed(() => {
  const q = editKw.value.trim().toLowerCase()
  const doms = editTab.value === 'lights'
    ? new Set(['light', 'switch', 'input_boolean'])
    : new Set(['climate', 'water_heater', 'cover', 'fan', 'vacuum', 'media_player', 'humidifier', 'lock', 'switch', 'scene', 'script'])
  const picked = new Set(editTab.value === 'lights' ? editLights.value : editDevices.value)
  return haEntities.value
    .filter((e) => {
      if (!doms.has(e.domain)) return false
      if (!q && !picked.has(e.entity_id) && e.entity_id.startsWith('switch.cam_')) return false
      if (q && !`${e.name} ${e.area || ''} ${e.entity_id}`.toLowerCase().includes(q)) return false
      return true
    })
    .sort((a, b) => Number(picked.has(b.entity_id)) - Number(picked.has(a.entity_id)))
    .slice(0, 80)
})
function togglePick(id) {
  const arr = editTab.value === 'lights' ? editLights.value : editDevices.value
  const i = arr.indexOf(id)
  if (i >= 0) arr.splice(i, 1)
  else arr.push(id)
}
function toggleWidgetPick(key) {
  const i = editHiddenWidgets.value.indexOf(key)
  if (i >= 0) editHiddenWidgets.value.splice(i, 1)
  else editHiddenWidgets.value.push(key)
}
async function saveEdit() {
  const aliases = {}
  for (const [k, v] of Object.entries(editAliases.value)) {
    if (v && v.trim()) aliases[k] = v.trim()
  }
  await patchHaOptions({
    home_lights: editLights.value,
    home_lights_custom: true,
    home_devices: editDevices.value,
    home_devices_custom: true,
    home_hidden_widgets: editHiddenWidgets.value,
    home_aliases: aliases,
  })
  toast('已保存面板定制', 'success')
  showEdit.value = false
  await load(false)
}
async function resetEdit() {
  await patchHaOptions({
    home_lights: [],
    home_lights_custom: false,
    home_devices: [],
    home_devices_custom: false,
    home_hidden_widgets: [],
    home_aliases: {},
  })
  toast('已恢复默认智能筛选', 'success')
  showEdit.value = false
  editMode.value = false
  await load(false)
}

onMounted(() => {
  load()
  pollTimer = setInterval(() => { if (!document.hidden) load() }, 5000)
  clockTimer = setInterval(() => { now.value = new Date() }, 5000)
})
onBeforeUnmount(() => {
  clearInterval(pollTimer)
  clearInterval(clockTimer)
  Object.values(sliderTimers).forEach(clearTimeout)
})
</script>

<template>
  <div class="page">
    <!-- 1. Apple Home 风格极简页头（无厚重深色条，直接悬浮于液态玻璃背景上） -->
    <div class="home-head">
      <div style="min-width: 0; flex: 1">
        <h1 class="home-title">{{ greeting }}，{{ haState?.data?.location_name || '我的家' }}</h1>
        <div class="home-sub ellipsis">
          <template v-if="env.temp">室内 {{ env.temp.state }}°C<template v-if="env.hum"> · 湿度 {{ env.hum.state }}%</template></template>
          <template v-else>家庭设备与智控</template>
          <template v-if="env.pm25"> · PM2.5 {{ env.pm25.state }}<template v-if="env.airQ"> ({{ env.airQ.state }})</template></template>
          <template v-if="haState"> · {{ lightsOnCount }} 盏灯亮起</template>
          <template v-if="cameras.length"> · {{ camOnlineCount }}/{{ cameras.length }} 路监控</template>
        </div>
      </div>
      <div class="row" style="gap: 7px">
        <button v-if="isAdmin && hasEnabledHa && haState" class="btn btn-sm" :class="{ 'btn-danger': editMode }"
          :title="editMode ? '完成删减' : '快速删除首页卡片'" @click="editMode = !editMode">
          <Icon :name="editMode ? 'check' : 'trash'" :size="14" /> <span class="hide-sm">{{ editMode ? '完成' : '删减' }}</span>
        </button>
        <button v-if="isAdmin && hasEnabledHa && haState" class="btn btn-sm" title="定制显示设备" @click="openEdit">
          <Icon name="sliders" :size="14" /> <span class="hide-sm">定制</span>
        </button>
        <button class="btn btn-sm" :disabled="refreshing" @click="load(true)">
          <Icon name="refresh" :size="14" :class="{ spin: refreshing }" /> <span class="hide-sm">刷新</span>
        </button>
      </div>
    </div>

    <!-- 2. 一排液态玻璃状态胶囊 -->
    <div v-if="hasAnyChip" class="chips-bar">
      <span v-if="showWidget('chips') && hasCityWeather" class="schip clickable" title="点击查看天气预报" @click="openWeatherModal">
        <Icon name="sun" :size="13" class="c-warn" />
        {{ cityWeather.name }} · {{ cityWeather.text }} {{ cityWeather.temp }}°C
      </span>
      <span v-else-if="hasEnabledHa && showWidget('chips') && env.weather" class="schip"
        :class="{ clickable: isAdmin }" :title="isAdmin ? '点击设置自定义城市天气' : ''" @click="isAdmin && openWeatherModal()">
        <Icon name="sun" :size="13" class="c-warn" />
        {{ WEATHER_ZH[env.weather.state] || env.weather.state }} · {{ env.weather.attrs?.temperature }}°C
      </span>
      <span v-else-if="isAdmin && showWidget('chips')" class="schip clickable" title="输入城市即可获取实时天气" @click="openWeatherModal">
        <Icon name="sun" :size="13" class="muted" />
        <span class="muted">设置城市天气</span>
      </span>
      <span v-if="hasEnabledHa && showWidget('chips') && haState" class="schip" :class="{ active: lightsOnCount > 0 }">
        <Icon name="bulb" :size="13" :class="lightsOnCount ? 'c-warn' : 'muted'" />
        {{ lightsOnCount }} 盏灯开启
      </span>
      <span v-if="hasEnabledHa && showWidget('chips') && env.temp" class="schip">
        <Icon name="temp" :size="13" class="c-warn" />
        {{ env.temp.state }}°C<template v-if="env.hum"> · {{ env.hum.state }}%</template>
      </span>
      <span v-if="hasEnabledHa && showWidget('chips') && env.pm25" class="schip">
        <Icon name="wind" :size="13" class="c-ok" />
        PM2.5 {{ env.pm25.state }}<template v-if="env.airQ"> · {{ env.airQ.state }}</template>
      </span>
      <span v-if="hasEnabledHa && showWidget('chips') && showPc" class="schip clickable" :class="{ active: isOn(env.pc) }" @click="toggleSwitch(env.pc)">
        <Icon name="devices" :size="13" :class="isOn(env.pc) ? 'c-ok' : 'muted'" />
        电脑 {{ isOn(env.pc) ? '运行中' : '已关机' }}
      </span>
      <span v-if="hasEnabledHa && showWidget('chips') && env.heater" class="schip">
        <Icon name="drop" :size="13" class="c-crit" />
        热水器 {{ env.heater.attrs?.temperature ?? env.heater.attrs?.current_temperature }}°C
      </span>
      <span v-if="showWidget('chips') && hasEnabledFrigate && cameras.length" class="schip">
        <Icon name="camera" :size="13" class="c-ok" />
        {{ camOnlineCount }}/{{ cameras.length }} 路监控
      </span>
      <router-link v-if="overview.active_alerts && isAdmin" to="/alerts" class="schip crit">
        <Icon name="alert" :size="13" /> {{ overview.active_alerts }} 条告警
      </router-link>
      <span v-else-if="overview.active_alerts" class="schip crit">
        <Icon name="alert" :size="13" /> {{ overview.active_alerts }} 条告警
      </span>
    </div>

    <div v-if="loading" class="empty">加载中…</div>

    <div v-else-if="!overview.devices.length" class="card empty" style="padding: 56px 20px">
      <div style="font-size: 16px; margin-bottom: 8px; color: var(--text)">还没有添加任何设备</div>
      <div class="small muted mb">{{ isAdmin ? '支持 飞牛 NAS · 爱快软路由 · Frigate 监控 · Home Assistant' : '请联系管理员添加设备' }}</div>
      <button v-if="isAdmin" class="btn btn-primary" @click="router.push('/devices?add=1')"><Icon name="plus" :size="15" /> 添加设备</button>
    </div>

    <div v-else-if="!enabledDevices.length" class="card empty" style="padding: 56px 20px">
      <div style="font-size: 16px; margin-bottom: 8px; color: var(--text)">当前没有已启用的设备</div>
      <div class="small muted mb">{{ isAdmin ? '可在「设备管理」中开启需要展示的设备' : '请联系管理员开启设备' }}</div>
      <button v-if="isAdmin" class="btn btn-primary" @click="router.push('/devices')"><Icon name="devices" :size="15" /> 前往设备管理</button>
    </div>

    <!-- 3. 主体动态分栏布局（仅渲染已启用设备对应的板块） -->
    <div v-else class="tri-grid" :class="'cols-' + visibleColCount">
      <!-- ==================== 左栏：NAS / 爱快 + 监控小预览 ==================== -->
      <section v-if="showLeftCol" class="col-pane">
        <!-- NAS 与 爱快 -->
        <template v-if="infraDevices.length">
          <div class="sec-head">
            <Icon name="server" :size="15" />
            <span>NAS 与软路由</span>
          </div>

          <div class="infra-wrap" :class="{ wide: visibleColCount === 1 && !hasEnabledFrigate }">
            <div v-for="d in infraDevices" :key="d.id" class="card infra-card" @click="router.push(`/device/${d.id}`)">
              <div class="row" style="margin-bottom: 10px">
                <div class="mini-ico" :class="d.type"><Icon :name="d.type === 'fnos' ? 'server' : 'router'" :size="16" /></div>
                <div style="min-width: 0; flex: 1">
                  <div class="row" style="gap: 6px">
                    <b class="ellipsis">{{ d.name }}</b>
                    <span class="pill" style="height: 20px; font-size: 11px"
                      :class="d.online === true ? 'ok' : d.online === false ? 'crit' : ''">
                      {{ d.online === true ? '在线' : d.online === false ? '离线' : '探测中' }}
                    </span>
                  </div>
                  <div class="small muted mono">{{ hostOf(d.url) }}<template v-if="d.summary?.uptime"> · 运行 {{ fmtUptime(d.summary.uptime) }}</template></div>
                </div>
                <Icon name="external" :size="14" class="muted" />
              </div>

              <div v-if="d.online === false" class="small c-crit">{{ d.error || '设备离线' }}</div>
              <div v-else class="infra-3">
                <div class="i-box">
                  <span class="i-lbl">运行情况</span>
                  <span class="i-val mono">CPU {{ d.metrics.cpu != null ? Math.round(d.metrics.cpu) + '%' : '-' }}</span>
                  <span class="i-sub mono">
                    内存 {{ d.metrics.mem != null ? Math.round(d.metrics.mem) + '%' : '-' }}
                    <template v-if="d.type === 'ikuai' && d.metrics.online_users != null"> · {{ Math.round(d.metrics.online_users) }}台</template>
                  </span>
                </div>
                <div class="i-box">
                  <span class="i-lbl">温度</span>
                  <span class="i-val mono" :class="(d.metrics.temp_cpu ?? 0) >= 75 ? 'c-warn' : ''">
                    {{ d.metrics.temp_cpu != null ? d.metrics.temp_cpu + '°C' : '-' }}
                  </span>
                  <span class="i-sub mono">
                    <template v-if="d.type === 'fnos'">硬盘 {{ d.metrics.temp_disk_max != null ? d.metrics.temp_disk_max + '°C' : '-' }}</template>
                    <template v-else>连接 {{ d.metrics.conn != null ? Math.round(d.metrics.conn) : '-' }}</template>
                  </span>
                </div>
                <div class="i-box">
                  <span class="i-lbl">网络情况</span>
                  <span class="i-val mono c-ok">
                    ↓ {{ d.type === 'ikuai' ? fmtBits(d.metrics.net_rx) : fmtRate(d.metrics.net_rx) }}
                  </span>
                  <span class="i-sub mono">
                    ↑ {{ d.type === 'ikuai' ? fmtBits(d.metrics.net_tx) : fmtRate(d.metrics.net_tx) }}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </template>

        <!-- 监控小预览墙（仅在 Frigate 启用时显示） -->
        <template v-if="hasEnabledFrigate">
          <div class="sec-head" :style="{ marginTop: infraDevices.length ? '6px' : '0' }">
            <Icon name="camera" :size="15" />
            <span>监控实时预览</span>
            <span v-if="cameras.length" class="small muted">{{ camOnlineCount }}/{{ cameras.length }}</span>
            <div class="spacer"></div>
            <label v-if="cameras.length" class="row small muted" style="cursor: pointer; gap: 5px">
              <input type="checkbox" v-model="hideOfflineCam" /> 仅在线
            </label>
          </div>

          <div class="card" style="padding: 12px">
            <div v-if="!cameras.length" class="small muted center" style="padding: 16px">正在连接 Frigate 监控…</div>
            <div v-else class="mini-cam-grid" :class="{ wide: visibleColCount === 1 }">
              <div v-for="c in visibleCameras" :key="c.key" class="mini-cam" :class="{ hot: !!c.hot, off: !c.online }"
                @click="liveCam = c">
                <CamImage :device-id="c.deviceId" :camera="c.name" :online="c.online" :interval="3000" :h="200" />
                <span v-if="c.hot" class="m-badge" :title="`${LABEL_ZH[c.hot.label] || c.hot.label} (${shortAgo(c.hot.start_time)})`">
                  <Icon :name="labelIcon(c.hot.label)" :size="11" />
                </span>
                <span v-if="c.hot" class="m-dot"></span>
              </div>
            </div>

            <!-- 按检测目标分类（参考 Frigate：人 / 车 / 动物，点进去看对应目标画面与录像） -->
            <div v-if="cameras.length" class="obj-cat-grid">
              <button v-for="g in objSummaries" :key="g.key" class="obj-cat" @click="openObjGallery(g.key)">
                <img v-if="g.latest" class="obj-thumb"
                  :src="`/api/frigate/${g.latest.deviceId}/event/${g.latest.id}/thumbnail.jpg`" loading="lazy" alt="" />
                <span v-else class="obj-thumb-ico"><Icon :name="g.icon" :size="15" /></span>
                <span class="obj-meta">
                  <b>{{ g.name }}</b>
                  <small>{{ g.latest ? shortAgo(g.latest.start_time) : '查看记录' }}</small>
                </span>
                <span v-if="g.count" class="obj-cnt mono">{{ g.count }}</span>
              </button>
            </div>
          </div>
        </template>
      </section>

      <!-- ==================== 中栏：全屋灯光快控（仅在 HA 启用且有内容时显示） ==================== -->
      <section v-if="showMidCol" class="col-pane">
        <div class="sec-head">
          <Icon name="bulb" :size="15" />
          <span>全屋灯光快控</span>
        </div>

        <div v-if="!haState" class="card small muted center" style="padding: 20px">正在连接 Home Assistant…</div>

        <template v-else>
          <div v-if="lightList.length" class="light-grid">
            <div v-for="e in lightList" :key="e.entity_id" class="edit-wrap"
              :class="{ editing: editMode, 'span-2': lightHasBrightness(e) }">
              <!-- 支持亮度 / 色温调节的灯具（如客厅灯带）：跨两栏展开，提供独立亮度与色温丝滑滑块 -->
              <div v-if="lightHasBrightness(e)" class="card l-strip-card"
                :class="{ on: isOn(e), off: stateOf(e) === 'unavailable', busy: busyId === e.entity_id }">
                <div class="row" style="gap: 10px">
                  <button class="l-ico app-btn" :class="{ on: isOn(e) }" @click="!editMode && toggleSwitch(e)">
                    <Icon name="bulb" :size="17" />
                  </button>
                  <div style="min-width: 0; flex: 1; cursor: pointer" @click="!editMode && toggleSwitch(e)">
                    <div class="ellipsis" style="font-weight: 600; font-size: 13.5px" :title="e.name">{{ displayName(e) }}</div>
                    <div class="small text2">
                      {{ lightStateLabel(e) }}
                      <template v-if="stateOf(e) !== 'unavailable' && (isOn(e) || sliderDraft[`${e.entity_id}:bri`] != null)">
                        · 亮度 {{ lightBrightnessVal(e) }}%
                      </template>
                      <template v-if="lightHasColorTemp(e) && stateOf(e) !== 'unavailable' && (isOn(e) || sliderDraft[`${e.entity_id}:ct`] != null)">
                        · {{ lightKelvinVal(e) }}K
                      </template>
                    </div>
                  </div>
                  <label class="switch" @click.stop>
                    <input type="checkbox" :checked="isOn(e)" :disabled="busyId === e.entity_id || stateOf(e) === 'unavailable'"
                      @change="toggleSwitch(e)" />
                    <span></span>
                  </label>
                </div>

                <!-- 亮度滑块 -->
                <div class="l-ctrl-row">
                  <span class="l-ctrl-lbl">亮度</span>
                  <input type="range" class="rng-fill rng-warm" min="1" max="100" step="1"
                    :disabled="stateOf(e) === 'unavailable'"
                    :value="lightBrightnessVal(e)"
                    :style="{ '--p': pctFill(lightBrightnessVal(e), 1, 100) }"
                    @input="(ev) => setSliderDraft(`${e.entity_id}:bri`, Number(ev.target.value))"
                    @change="(ev) => commitSliderDraft(`${e.entity_id}:bri`, Number(ev.target.value), (v) => setLightBrightness(e, v))" />
                  <span class="l-ctrl-val mono">{{ lightBrightnessVal(e) }}%</span>
                </div>

                <!-- 色温滑块（暖黄 → 自然白 → 冷白连续光谱） -->
                <div v-if="lightHasColorTemp(e)" class="l-ctrl-row">
                  <span class="l-ctrl-lbl">色温</span>
                  <input type="range" class="rng-kelvin" :min="lightMinK(e)" :max="lightMaxK(e)" step="50"
                    :disabled="stateOf(e) === 'unavailable'"
                    :value="lightKelvinVal(e)"
                    @input="(ev) => setSliderDraft(`${e.entity_id}:ct`, Number(ev.target.value))"
                    @change="(ev) => commitSliderDraft(`${e.entity_id}:ct`, Number(ev.target.value), (v) => setLightKelvin(e, v))" />
                  <span class="l-ctrl-val mono">{{ lightKelvinVal(e) }}K</span>
                </div>
              </div>

              <!-- 普通开关灯磁贴 -->
              <button v-else class="l-card" style="width: 100%"
                :class="{ on: isOn(e), off: stateOf(e) === 'unavailable', busy: busyId === e.entity_id }"
                @click="!editMode && toggleSwitch(e)">
                <span class="l-ico"><Icon :name="e.domain === 'light' ? 'bulb' : 'power'" :size="16" /></span>
                <span class="l-txt">
                  <b class="ellipsis" :title="e.name">{{ displayName(e) }}</b>
                  <small>{{ lightStateLabel(e) }}</small>
                </span>
              </button>
              <button v-if="editMode" class="del-x" title="从首页移除" @click.stop="removeLight(e.entity_id)">×</button>
            </div>
          </div>

          <div v-if="showFridge" class="edit-wrap" :class="{ editing: editMode }">
            <div class="card row" style="padding: 12px 14px">
              <div class="mini-ico info"><Icon name="temp" :size="16" /></div>
              <div style="min-width: 0; flex: 1">
                <div style="font-weight: 600; font-size: 13.5px">厨房 · 对开冰箱</div>
                <div class="small text2 mono">
                  <template v-if="env.fridgeCool">冷藏 {{ env.fridgeCool.state }}°C</template>
                  <template v-if="env.fridgeCool && env.fridgeFreeze"> · </template>
                  <template v-if="env.fridgeFreeze">冷冻 {{ env.fridgeFreeze.state }}°C</template>
                </div>
              </div>
            </div>
            <button v-if="editMode" class="del-x" title="隐藏冰箱卡片" @click.stop="hideWidget('fridge')">×</button>
          </div>

          <div v-if="showPreheat || showPc" class="grid" :class="showPreheat && showPc ? 'grid-2' : ''" style="gap: 10px">
            <div v-if="showPreheat" class="edit-wrap" :class="{ editing: editMode }">
              <button class="l-card" style="width: 100%" :class="{ on: isOn(env.preheat) }" @click="!editMode && toggleSwitch(env.preheat)">
                <span class="l-ico"><Icon name="drop" :size="16" /></span>
                <span class="l-txt"><b>热水器预热</b><small>{{ isOn(env.preheat) ? '预热中' : '点击预热' }}</small></span>
              </button>
              <button v-if="editMode" class="del-x" title="隐藏热水器预热" @click.stop="hideWidget('preheat')">×</button>
            </div>
            <div v-if="showPc" class="edit-wrap" :class="{ editing: editMode }">
              <button class="l-card" style="width: 100%" :class="{ on: isOn(env.pc) }" @click="!editMode && toggleSwitch(env.pc)">
                <span class="l-ico"><Icon name="devices" :size="16" /></span>
                <span class="l-txt"><b>书房电脑</b><small>{{ isOn(env.pc) ? '运行中' : '已关机' }}</small></span>
              </button>
              <button v-if="editMode" class="del-x" title="隐藏书房电脑" @click.stop="hideWidget('pc')">×</button>
            </div>
          </div>

          <div v-if="editMode && !lightList.length && !showFridge && !showPreheat && !showPc"
            class="card small muted center" style="padding: 18px">
            本栏已全部隐藏，可点「定制」重新添加
          </div>
        </template>
      </section>

      <!-- ==================== 右栏：室内环境与核心家电（仅在 HA 启用且有内容时显示） ==================== -->
      <section v-if="showRightCol" class="col-pane">
        <div class="sec-head">
          <Icon name="sliders" :size="15" />
          <span>室内环境与核心家电</span>
          <div class="spacer"></div>
          <router-link v-if="haState" :to="`/device/${haState.id}`" class="small">全部实体 ›</router-link>
        </div>

        <!-- 室内环境卡片 -->
        <div v-if="showEnvCard" class="edit-wrap" :class="{ editing: editMode }">
          <div class="card env-hero">
            <div class="row" style="align-items: baseline; justify-content: space-between">
              <div>
                <div class="small text2">室内环境实时</div>
                <div class="env-big mono">{{ env.temp ? env.temp.state + ' °C' : '-' }}</div>
              </div>
              <div class="env-pills">
                <span v-if="env.hum" class="pill info">湿度 {{ env.hum.state }}%</span>
                <span v-if="env.pm25" class="pill ok">PM2.5 {{ env.pm25.state }} {{ env.airQ?.state || '' }}</span>
                <span v-if="env.filter" class="pill">滤芯 {{ env.filter.state }}%</span>
              </div>
            </div>
          </div>
          <button v-if="editMode" class="del-x" title="隐藏室内环境卡片" @click.stop="hideWidget('env_card')">×</button>
        </div>

        <!-- 核心家电直控卡片 -->
        <div v-for="e in applianceList" :key="e.entity_id" class="edit-wrap" :class="{ editing: editMode }">
          <div class="card app-card" :class="{ on: isOn(e) }">
            <div class="row" style="gap: 10px">
              <button class="l-ico app-btn" :class="{ on: isOn(e) }" @click="onAppIconClick(e)">
                <Icon :name="appIcon(e)" :size="17" />
              </button>
              <div style="min-width: 0; flex: 1">
                <div class="ellipsis" style="font-weight: 600; font-size: 13.5px" :title="e.name">{{ displayName(e) }}</div>
                <div class="small text2">
                  {{ STATE_ZH[stateOf(e)] ?? stateOf(e) }}
                  <template v-if="e.attrs?.temperature != null"> · 设定 {{ e.attrs.temperature }}°C</template>
                  <template v-if="e.attrs?.current_temperature != null"> · 当前 {{ e.attrs.current_temperature }}°C</template>
                  <template v-if="e.domain === 'fan' && (e.attrs?.percentage != null || sliderDraft[`${e.entity_id}:fan`] != null) && (isOn(e) || sliderDraft[`${e.entity_id}:fan`] != null)"> · {{ fanPctVal(e) }}%</template>
                  <template v-if="e.domain === 'media_player' && mediaSupportsVolume(e)"> · 音量 {{ volumeVal(e) }}%</template>
                </div>
              </div>

              <!-- 调温按钮（热水器 / 空调） -->
              <div v-if="e.domain === 'climate' || e.domain === 'water_heater'" class="row" style="gap: 4px">
                <button class="btn btn-sm btn-icon" @click="stepTemp(e, -1)">−</button>
                <button class="btn btn-sm btn-icon" @click="stepTemp(e, 1)">+</button>
              </div>
              <!-- 媒体播放控制：明确的播放 / 暂停按钮，仅支持电源时显示电源键 -->
              <div v-else-if="e.domain === 'media_player'" class="row" style="gap: 5px; flex-shrink: 0">
                <button class="btn btn-sm" :class="{ 'btn-primary': stateOf(e) === 'playing' }" title="播放"
                  @click="callMedia(e, 'media_play')">
                  <Icon name="play" :size="12" /> 播放
                </button>
                <button class="btn btn-sm" :class="{ 'btn-primary': stateOf(e) === 'paused' }" title="暂停"
                  @click="callMedia(e, 'media_pause')">
                  <Icon name="pause" :size="12" /> 暂停
                </button>
                <button v-if="mediaSupportsPower(e)" class="btn btn-sm btn-icon" title="电源" @click="toggleSwitch(e)">
                  <Icon name="power" :size="13" />
                </button>
              </div>
              <!-- 普通开关切换 -->
              <label v-else-if="e.domain !== 'cover'" class="switch">
                <input type="checkbox" :checked="isOn(e)" :disabled="busyId === e.entity_id" @change="toggleSwitch(e)" />
                <span></span>
              </label>
            </div>

            <!-- 晾衣架 / 窗帘 三键直控条（仿三室一厅智家） -->
            <div v-if="e.domain === 'cover'" class="cover-bar">
              <button @click="callHa(e, 'cover', 'open_cover')"><Icon name="up" :size="15" /></button>
              <button @click="callHa(e, 'cover', 'stop_cover')">■</button>
              <button @click="callHa(e, 'cover', 'close_cover')"><Icon name="down" :size="15" /></button>
            </div>

            <!-- 风扇 / 净化器 / 油烟机风速滑块条 -->
            <div v-else-if="e.domain === 'fan'" class="slider-row">
              <input type="range" class="rng-fill" min="0" max="100" step="1"
                :value="fanPctVal(e)"
                :style="{ '--p': pctFill(fanPctVal(e), 0, 100) }"
                @input="(ev) => setSliderDraft(`${e.entity_id}:fan`, Number(ev.target.value))"
                @change="(ev) => commitSliderDraft(`${e.entity_id}:fan`, Number(ev.target.value), (v) => callHa(e, 'fan', 'set_percentage', { percentage: v }))" />
            </div>

            <!-- 音箱 / 电视 音量滑块条（step=1 连续拖动 + 实时音量回显 + 进度填充条，绝不回弹卡顿） -->
            <div v-else-if="e.domain === 'media_player' && mediaSupportsVolume(e)" class="slider-row">
              <input type="range" class="rng-fill" min="0" max="100" step="1"
                :value="volumeVal(e)"
                :style="{ '--p': pctFill(volumeVal(e), 0, 100) }"
                @input="(ev) => setSliderDraft(`${e.entity_id}:vol`, Number(ev.target.value))"
                @change="(ev) => commitSliderDraft(`${e.entity_id}:vol`, Number(ev.target.value), (v) => callHa(e, 'media_player', 'volume_set', { volume_level: v / 100 }))" />
            </div>
          </div>
          <button v-if="editMode" class="del-x" title="从首页移除" @click.stop="removeAppliance(e.entity_id)">×</button>
        </div>

        <div v-if="editMode && !showEnvCard && !applianceList.length"
          class="card small muted center" style="padding: 18px">
          本栏已全部隐藏，可点「定制」重新添加
        </div>
      </section>
    </div>

    <!-- 原地弹窗 1：摄像头实时直播、语音对讲与历史回放 -->
    <Modal v-if="liveCam" :title="`${liveCam.name} · 实时监控与历史回放`" width="920px" @close="liveCam = null">
      <LivePlayer :device-id="liveCam.deviceId" :camera="liveCam.name" :stream="liveCam.stream || liveCam.name"
        :streams="liveCam.streams || []" :cameras="cameras.filter((c) => c.deviceId === liveCam.deviceId)"
        :online="liveCam.online" :https-port="overview.https_port || 8443"
        @select-camera="(name) => { const c = cameras.find((x) => x.deviceId === liveCam.deviceId && x.name === name); if (c) liveCam = c }"
        @close="liveCam = null" />
    </Modal>

    <!-- 原地弹窗 2：按目标分类检测画面（人 / 车 / 动物 / 全部） -->
    <Modal v-if="showObjModal" :title="`目标检测画面 · ${OBJ_GROUPS.find(g => g.key === objCategory)?.name || '全部'}`"
      width="920px" @close="showObjModal = false">
      <div class="row wrap mb" style="gap: 8px; justify-content: space-between">
        <div class="tabs" style="margin-bottom: 0">
          <button v-for="g in OBJ_GROUPS" :key="g.key" :class="{ active: objCategory === g.key }"
            @click="objCategory = g.key; loadObjEvents()">
            {{ g.name }}
          </button>
          <button :class="{ active: objCategory === 'all' }" @click="objCategory = 'all'; loadObjEvents()">全部</button>
        </div>

        <div class="row" style="gap: 8px">
          <select v-model="objCamera" class="select" style="width: 145px; height: 32px; font-size: 12.5px" @change="loadObjEvents">
            <option value="all">全部摄像头</option>
            <option v-for="c in cameras" :key="c.key" :value="c.name">{{ c.name }}</option>
          </select>
          <select v-model="objRangeHours" class="select" style="width: 112px; height: 32px; font-size: 12.5px" @change="loadObjEvents">
            <option :value="6">近 6 小时</option>
            <option :value="24">近 24 小时</option>
            <option :value="72">近 3 天</option>
            <option :value="168">近 7 天</option>
          </select>
        </div>
      </div>

      <!-- 选中某条检测记录后原地播放录像/高清抓拍 -->
      <div v-if="objPlaying" class="obj-player mb">
        <div class="row mb" style="gap: 8px">
          <button class="btn btn-sm" @click="objPlaying = null"><Icon name="back" :size="13" /> 返回列表</button>
          <b>{{ objPlaying.camera }} · {{ LABEL_ZH[objPlaying.label] || objPlaying.label }}</b>
          <span class="small text2 mono">{{ fmtTime(objPlaying.start_time) }}</span>
          <span v-if="objPlaying.score" class="tag info">{{ Math.round(objPlaying.score * 100) }}%</span>
        </div>
        <video v-if="objPlaying.has_clip" :key="objPlaying.id" controls autoplay playsinline
          style="width: 100%; max-height: 460px; border-radius: 14px; background: #000"
          :src="`/api/frigate/${objPlaying.deviceId}/event/${objPlaying.id}/clip.mp4`" />
        <img v-else style="width: 100%; max-height: 460px; object-fit: contain; border-radius: 14px; background: #000"
          :src="`/api/frigate/${objPlaying.deviceId}/event/${objPlaying.id}/${objPlaying.has_snapshot ? 'snapshot.jpg' : 'thumbnail.jpg'}`" alt="" />
      </div>

      <div v-if="objLoading" class="empty">正在加载目标检测画面…</div>
      <div v-else-if="!objEvents.length" class="empty">该时间段内暂无匹配的检测画面</div>
      <div v-else class="obj-gal-grid">
        <div v-for="ev in objEvents" :key="ev.id" class="obj-gal-card"
          :class="{ active: objPlaying?.id === ev.id }" @click="objPlaying = ev">
          <div class="obj-gal-img">
            <img :src="`/api/frigate/${ev.deviceId}/event/${ev.id}/${ev.has_snapshot ? 'snapshot.jpg' : 'thumbnail.jpg'}`" loading="lazy" alt="" />
            <span class="obj-gal-badge">
              {{ LABEL_ZH[ev.label] || ev.label }}<template v-if="ev.score"> {{ Math.round(ev.score * 100) }}%</template>
            </span>
            <span v-if="ev.has_clip" class="obj-gal-play"><Icon name="play" :size="12" /></span>
          </div>
          <div class="obj-gal-foot">
            <b class="ellipsis">{{ ev.camera }}</b>
            <span class="mono muted">{{ fmtTime(ev.start_time) }}</span>
          </div>
        </div>
      </div>
    </Modal>

    <!-- 原地弹窗 3：定制灯光、家电与快捷卡片 -->
    <Modal v-if="showEdit" title="定制首页显示内容" width="560px" @close="showEdit = false">
      <div class="tabs" style="margin-top: -6px">
        <button :class="{ active: editTab === 'lights' }" @click="editTab = 'lights'">灯光快控 ({{ editLights.length }})</button>
        <button :class="{ active: editTab === 'devices' }" @click="editTab = 'devices'">核心家电 ({{ editDevices.length }})</button>
        <button :class="{ active: editTab === 'widgets' }" @click="editTab = 'widgets'">
          快捷卡片 ({{ BUILTIN_WIDGETS.length - editHiddenWidgets.length }}/{{ BUILTIN_WIDGETS.length }})
        </button>
      </div>
      <template v-if="editTab === 'widgets'">
        <div class="small muted mb">取消勾选即可从首页隐藏对应的内置快捷卡片：</div>
        <div class="pick-list">
          <label v-for="w in BUILTIN_WIDGETS" :key="w.key" class="pick-row">
            <input type="checkbox" :checked="!editHiddenWidgets.includes(w.key)" @change="toggleWidgetPick(w.key)" />
            <div style="min-width: 0; flex: 1">
              <div style="font-weight: 500">{{ w.label }}</div>
              <div class="small muted">{{ w.desc }}</div>
            </div>
          </label>
        </div>
      </template>
      <template v-else>
        <input v-model="editKw" class="input mb" placeholder="搜索房间、设备名或 entity_id…（已选设备排在最前）" />
        <div class="pick-list">
          <div v-for="e in editCandidates" :key="e.entity_id" class="pick-row">
            <input type="checkbox" :checked="(editTab === 'lights' ? editLights : editDevices).includes(e.entity_id)"
              @change="togglePick(e.entity_id)" />
            <div style="min-width: 0; flex: 1">
              <div class="row" style="gap: 6px">
                <span v-if="areaOf(e)" class="tag info" style="height: 18px; font-size: 11px">{{ areaOf(e) }}</span>
                <span class="ellipsis" style="font-weight: 500">{{ e.name }}</span>
              </div>
              <div class="small muted mono ellipsis">{{ e.entity_id }}</div>
            </div>
            <input v-if="(editTab === 'lights' ? editLights : editDevices).includes(e.entity_id)"
              v-model="editAliases[e.entity_id]" class="input" style="width: 120px; height: 28px; font-size: 12px"
              placeholder="自定义名称" />
          </div>
        </div>
      </template>
      <template #foot>
        <button class="btn btn-ghost btn-sm" @click="resetEdit">恢复默认</button>
        <div class="spacer"></div>
        <button class="btn btn-ghost" @click="showEdit = false">取消</button>
        <button class="btn btn-primary" @click="saveEdit">保存</button>
      </template>
    </Modal>
    <!-- 原地弹窗 4：城市天气设置与 4 日预报 -->
    <Modal v-if="showWeatherModal" title="城市天气" width="480px" @close="showWeatherModal = false">
      <form v-if="isAdmin" class="row mb" style="gap: 8px" @submit.prevent="saveCityWeather(false)">
        <input v-model="weatherInput" class="input" placeholder="输入城市名称（如：北京、上海、杭州）" />
        <button class="btn btn-primary" type="submit" :disabled="weatherSaving" style="flex-shrink: 0">
          {{ weatherSaving ? '获取中…' : '获取' }}
        </button>
        <button v-if="cityWeather?.city" class="btn btn-ghost" type="button" :disabled="weatherSaving"
          style="flex-shrink: 0" @click="saveCityWeather(true)">清除</button>
      </form>

      <div v-if="cityWeather?.error" class="small c-crit mb">{{ cityWeather.error }}</div>

      <template v-if="hasCityWeather">
        <div class="w-now">
          <div>
            <div class="small text2">{{ cityWeather.name }}<template v-if="cityWeather.region"> · {{ cityWeather.region }}</template></div>
            <div class="w-temp mono">{{ cityWeather.temp }}°C <span class="w-txt">{{ cityWeather.text }}</span></div>
          </div>
          <div class="small text2 mono" style="text-align: right; line-height: 1.7">
            <div>体感 {{ cityWeather.feels_like }}°C · 湿度 {{ cityWeather.humidity }}%</div>
            <div>风速 {{ cityWeather.wind_kmh }} km/h</div>
          </div>
        </div>

        <div v-if="cityWeather.daily?.length" class="w-days">
          <div v-for="(d, idx) in cityWeather.daily" :key="d.date" class="w-day">
            <div class="small text2">{{ dayLabel(d.date, idx) }}</div>
            <div style="font-weight: 600; margin: 4px 0">{{ d.text }}</div>
            <div class="small mono text2">{{ d.min }}° ~ {{ d.max }}°</div>
          </div>
        </div>
      </template>

      <div v-else class="small muted" style="padding: 8px 2px">
        输入任意中文或英文城市名（支持县、区、旗）点击「获取」，即可在首页顶部常驻显示实时天气（不依赖 Home Assistant）。
      </div>
    </Modal>
  </div>
</template>

<style scoped>
/* Apple Home 风格极简透明页头（去除厚重深蓝横幅，直接融于液态玻璃画布） */
.home-head {
  display: flex; align-items: flex-end; justify-content: space-between; gap: 14px;
  padding: 6px 2px 14px;
}
.home-title {
  font-size: 26px; font-weight: 700; letter-spacing: -0.025em; line-height: 1.2;
  color: var(--text);
}
.home-sub {
  font-size: 13px; color: var(--text2); margin-top: 4px;
}

/* 一键删减卡片角标 */
.edit-wrap { position: relative; min-width: 0; }
.edit-wrap.editing > .l-card,
.edit-wrap.editing > .card { border-style: dashed; border-color: rgba(229, 72, 77, 0.5); }
.del-x {
  position: absolute; top: -7px; right: -7px; z-index: 6;
  width: 22px; height: 22px; border-radius: 50%; border: 2px solid var(--bg);
  background: var(--crit); color: #fff; font-size: 14px; font-weight: 700; line-height: 1;
  display: flex; align-items: center; justify-content: center; cursor: pointer;
  box-shadow: 0 3px 8px rgba(229, 72, 77, 0.36); transition: transform var(--lg-duration-fast) var(--lg-spring-fast);
}
.del-x:hover { transform: scale(1.14); }

/* 液态玻璃状态胶囊条 */
.chips-bar { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 18px; }
.schip {
  position: relative; isolation: isolate;
  display: inline-flex; align-items: center; gap: 6px; padding: 6px 13px; border-radius: 999px;
  background: var(--panel);
  -webkit-backdrop-filter: blur(18px) saturate(180%) brightness(1.03);
  backdrop-filter: blur(18px) saturate(180%) brightness(1.03);
  border: 1px solid var(--border);
  box-shadow: var(--shadow);
  font-size: 12.5px; font-weight: 500; color: var(--text); white-space: nowrap;
  transition: transform var(--lg-duration-fast) var(--lg-spring-fast), background 0.18s;
}
.schip::before {
  content: ''; position: absolute; inset: 0; border-radius: inherit; pointer-events: none;
  background: radial-gradient(120px circle at var(--lg-light-x, 30%) var(--lg-light-y, 0%), rgba(255, 255, 255, var(--lg-specular-strength)), transparent 70%);
}
.schip.clickable { cursor: pointer; }
.schip.clickable:hover { background: var(--panel-solid); transform: translateY(-1px); }
.schip.clickable:active { transform: scale(0.96); }
.schip.active {
  border-color: rgba(245, 165, 36, 0.45);
  background: rgba(255, 196, 66, 0.18);
}
.schip.crit { border-color: rgba(229, 72, 77, 0.38); color: var(--crit); }

/* 动态分栏主网格 */
.tri-grid {
  display: grid; gap: 18px; align-items: start;
  grid-template-columns: minmax(0, 1.12fr) minmax(0, 1fr) minmax(0, 1fr);
}
.tri-grid.cols-2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.tri-grid.cols-1 { grid-template-columns: 1fr; }
.infra-wrap { display: flex; flex-direction: column; gap: 11px; }
.infra-wrap.wide { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
@media (max-width: 1120px) { .tri-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } .tri-grid.cols-1 { grid-template-columns: 1fr; } }
@media (max-width: 760px) {
  .tri-grid, .tri-grid.cols-2, .infra-wrap.wide { grid-template-columns: 1fr; }
  .hide-sm { display: none; }
  .home-title { font-size: 22px; }
}

.col-pane { display: flex; flex-direction: column; gap: 11px; min-width: 0; }
.sec-head {
  display: flex; align-items: center; gap: 7px; font-size: 13px; font-weight: 600;
  color: var(--text2); padding: 2px 4px; letter-spacing: 0.01em;
}

/* NAS & 爱快精简三格玻璃卡片 */
.infra-card { padding: 14px 15px; cursor: pointer; }
.infra-card:hover { transform: translateY(-2px); }
.infra-card:active { transform: scale(0.985); }
.mini-ico {
  width: 36px; height: 36px; border-radius: 12px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  background: rgba(0, 122, 255, 0.12); color: var(--primary2);
}
.mini-ico.fnos { background: rgba(124, 92, 255, 0.13); color: #7c5cff; }
.mini-ico.ikuai { background: rgba(48, 185, 88, 0.13); color: var(--ok-text); }
.infra-3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.i-box {
  background: var(--lg-field-fill); border-radius: 12px; padding: 9px 10px;
  display: flex; flex-direction: column; gap: 2px; min-width: 0;
}
.i-lbl { font-size: 11px; color: var(--muted); }
.i-val { font-size: 13.5px; font-weight: 600; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.i-sub { font-size: 11px; color: var(--text2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

/* 监控紧凑小预览网格 */
.mini-cam-grid {
  display: grid; gap: 7px;
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
.mini-cam-grid.wide { grid-template-columns: repeat(4, minmax(0, 1fr)); }
@media (max-width: 520px) { .mini-cam-grid, .mini-cam-grid.wide { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.mini-cam {
  position: relative; border-radius: 12px; overflow: hidden; cursor: pointer;
  border: 1px solid rgba(255, 255, 255, 0.16); background: #070b12;
  transition: transform var(--lg-duration-fast) var(--lg-spring-fast), box-shadow 0.2s;
}
.mini-cam:hover { transform: scale(1.025); box-shadow: 0 8px 20px -8px rgba(0, 0, 0, 0.45); }
.mini-cam:active { transform: scale(0.98); }
.mini-cam.hot { border: 2px solid #ef4444; box-shadow: 0 0 0 2px rgba(239, 68, 68, 0.22); }
.mini-cam.off { opacity: 0.52; }
.mini-cam :deep(.cam) { border-radius: 0; }
.mini-cam :deep(.cam-label) {
  left: 5px; bottom: 5px; font-size: 10px; padding: 2px 6px; border-radius: 999px;
  background: rgba(12, 16, 26, 0.58); backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px);
}
.m-badge {
  position: absolute; top: 5px; left: 5px; z-index: 3;
  width: 21px; height: 21px; border-radius: 50%;
  background: rgba(12, 16, 26, 0.65); backdrop-filter: blur(6px); color: #fff;
  display: flex; align-items: center; justify-content: center;
}
.m-dot {
  position: absolute; top: 6px; right: 6px; z-index: 3;
  width: 7px; height: 7px; border-radius: 50%; background: #ef4444;
  box-shadow: 0 0 0 3px rgba(239, 68, 68, 0.32);
}
.obj-cat-grid {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px;
  margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border-subtle);
}
.obj-cat {
  display: flex; align-items: center; gap: 7px; padding: 5px 8px 5px 5px;
  border-radius: 12px; border: 1px solid var(--border-subtle);
  background: var(--lg-field-fill); color: var(--text); cursor: pointer;
  font-family: inherit; text-align: left; min-width: 0;
  transition: transform var(--lg-duration-fast) var(--lg-spring-fast), background 0.15s;
}
.obj-cat:hover { background: var(--panel-solid); transform: translateY(-1px); }
.obj-cat:active { transform: scale(0.96); }
.obj-thumb, .obj-thumb-ico {
  width: 30px; height: 30px; border-radius: 9px; flex-shrink: 0; object-fit: cover;
}
.obj-thumb-ico {
  background: var(--panel); color: var(--text2);
  display: flex; align-items: center; justify-content: center;
}
.obj-meta { display: flex; flex-direction: column; min-width: 0; flex: 1; line-height: 1.25; }
.obj-meta b { font-size: 12.5px; font-weight: 600; }
.obj-meta small { font-size: 10.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.obj-cnt {
  font-size: 11px; font-weight: 600; color: var(--primary2);
  background: rgba(0, 122, 255, 0.12); padding: 1px 6px; border-radius: 999px; flex-shrink: 0;
}

.obj-gal-grid {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px;
  max-height: 520px; overflow: auto; padding-right: 2px;
}
@media (max-width: 640px) { .obj-gal-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.obj-gal-card {
  border-radius: 13px; overflow: hidden; cursor: pointer;
  background: var(--lg-field-fill); border: 1px solid var(--border-subtle);
  transition: transform var(--lg-duration-fast) var(--lg-spring-fast), border-color 0.15s;
}
.obj-gal-card:hover { transform: translateY(-2px); border-color: var(--primary); }
.obj-gal-card.active { border-color: var(--primary); box-shadow: 0 0 0 2px rgba(0, 122, 255, 0.2); }
.obj-gal-img { position: relative; aspect-ratio: 16 / 10; background: #070b12; }
.obj-gal-img img { width: 100%; height: 100%; object-fit: cover; display: block; }
.obj-gal-badge {
  position: absolute; top: 6px; left: 6px; padding: 2px 7px; border-radius: 999px;
  background: rgba(12, 16, 26, 0.68); backdrop-filter: blur(6px);
  color: #fff; font-size: 11px; font-weight: 500;
}
.obj-gal-play {
  position: absolute; right: 6px; bottom: 6px; width: 24px; height: 24px; border-radius: 50%;
  background: rgba(0, 122, 255, 0.88); color: #fff;
  display: flex; align-items: center; justify-content: center;
}
.obj-gal-foot {
  display: flex; align-items: center; justify-content: space-between; gap: 6px;
  padding: 7px 9px; font-size: 11.5px;
}
.obj-player {
  padding: 12px; border-radius: 16px; background: var(--lg-field-fill); border: 1px solid var(--border-subtle);
}

/* 中栏：Apple Home 液态玻璃灯光磁贴 */
.light-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.l-card {
  position: relative; isolation: isolate;
  display: flex; align-items: center; gap: 10px; padding: 12px 13px; border-radius: 18px;
  background: linear-gradient(
    135deg,
    rgba(255, 255, 255, calc(var(--lg-glass-tint) * 1.45)) 0%,
    rgba(255, 255, 255, var(--lg-glass-tint)) 55%,
    rgba(255, 255, 255, calc(var(--lg-glass-tint) * 0.72)) 100%
  );
  -webkit-backdrop-filter: blur(var(--lg-glass-blur)) saturate(var(--lg-glass-saturate)) brightness(var(--lg-glass-brightness));
  backdrop-filter: blur(var(--lg-glass-blur)) saturate(var(--lg-glass-saturate)) brightness(var(--lg-glass-brightness));
  border: 1px solid var(--border); box-shadow: var(--shadow);
  cursor: pointer; text-align: left; color: var(--text); font-family: inherit; min-width: 0;
  transition: transform var(--lg-duration-fast) var(--lg-spring-fast), background 0.22s var(--lg-ease-out), border-color 0.2s;
}
:root[data-theme='dark'] .l-card {
  background: linear-gradient(135deg, rgba(36, 44, 62, 0.56) 0%, rgba(22, 28, 42, 0.44) 100%);
}
.l-card::before {
  content: ''; position: absolute; inset: 0; z-index: 1; border-radius: inherit; pointer-events: none;
  background: radial-gradient(220px circle at var(--lg-light-x, 28%) var(--lg-light-y, -10%), rgba(255, 255, 255, var(--lg-specular-strength)), transparent 65%);
}
.l-card:hover { transform: translateY(-1.5px); }
.l-card:active { transform: scale(0.965); }
.l-card.on {
  border-color: rgba(245, 165, 36, 0.5);
  background: linear-gradient(135deg, rgba(255, 204, 77, 0.28) 0%, rgba(255, 255, 255, calc(var(--lg-glass-tint) * 1.15)) 100%);
}
:root[data-theme='dark'] .l-card.on {
  background: linear-gradient(135deg, rgba(245, 165, 36, 0.24) 0%, rgba(36, 40, 54, 0.56) 100%);
}
.l-card.busy { opacity: 0.65; }
.l-card.off { opacity: 0.58; }
.edit-wrap.span-2 { grid-column: 1 / -1; }
.l-strip-card { padding: 13px 15px; display: flex; flex-direction: column; gap: 10px; }
.l-strip-card.on {
  border-color: rgba(245, 165, 36, 0.5);
  background: linear-gradient(135deg, rgba(255, 204, 77, 0.22) 0%, rgba(255, 255, 255, calc(var(--lg-glass-tint) * 1.15)) 100%);
}
:root[data-theme='dark'] .l-strip-card.on {
  background: linear-gradient(135deg, rgba(245, 165, 36, 0.2) 0%, rgba(36, 40, 54, 0.56) 100%);
}
.l-strip-card.off { opacity: 0.64; }
.l-ctrl-row { display: flex; align-items: center; gap: 10px; }
.l-ctrl-lbl { font-size: 11.5px; color: var(--text2); width: 28px; flex-shrink: 0; }
.l-ctrl-val { font-size: 11.5px; color: var(--text2); width: 44px; text-align: right; flex-shrink: 0; }
input[type='range'].rng-fill {
  background: linear-gradient(90deg, var(--primary) var(--p, 0%), var(--lg-field-fill) var(--p, 0%));
  height: 8px;
}
input[type='range'].rng-warm {
  background: linear-gradient(90deg, #f59e0b var(--p, 0%), var(--lg-field-fill) var(--p, 0%));
}
input[type='range'].rng-kelvin {
  background: linear-gradient(90deg, #ff9d3b 0%, #ffd584 32%, #fff8eb 56%, #cbe5ff 80%, #8bc4ff 100%);
  height: 8px;
}
input[type='range']:disabled { opacity: 0.45; cursor: not-allowed; }
.l-ico {
  width: 36px; height: 36px; border-radius: 50%; flex-shrink: 0; border: none;
  background: var(--lg-field-fill); color: var(--muted);
  display: flex; align-items: center; justify-content: center;
  transition: background 0.2s, color 0.2s, transform var(--lg-duration-fast) var(--lg-spring-fast);
}
.l-card.on .l-ico, .l-ico.on {
  background: rgba(245, 165, 36, 0.22); color: var(--warn);
  box-shadow: 0 0 12px rgba(245, 165, 36, 0.25);
}
.l-txt { display: flex; flex-direction: column; min-width: 0; flex: 1; }
.l-txt b { font-size: 13px; font-weight: 600; letter-spacing: -0.01em; }
.l-txt small { font-size: 11.5px; color: var(--muted); }
.l-card.on .l-txt small { color: var(--warn); font-weight: 500; }

/* 右栏：环境与核心家电 */
.env-hero { padding: 15px 17px; }
.env-big { font-size: 32px; font-weight: 700; color: var(--text); line-height: 1.15; margin-top: 3px; white-space: nowrap; letter-spacing: -0.03em; }
.env-pills { display: flex; flex-wrap: wrap; gap: 6px; justify-content: flex-end; }
.app-card { padding: 13px 15px; display: flex; flex-direction: column; gap: 11px; }
.app-card.on { border-color: rgba(48, 185, 88, 0.36); }
.app-btn { cursor: pointer; }
.app-btn:active { transform: scale(0.92); }
.cover-bar { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.cover-bar button {
  height: 36px; border-radius: 12px; border: 1px solid var(--border-subtle); background: var(--lg-field-fill);
  color: var(--text); cursor: pointer; display: flex; align-items: center; justify-content: center; font-size: 13px;
  transition: transform var(--lg-duration-fast) var(--lg-spring-fast), background 0.15s;
}
.cover-bar button:hover { background: var(--panel-solid); }
.cover-bar button:active { transform: scale(0.94); }
.slider-row { display: flex; align-items: center; padding: 2px 0; }

.pick-list { max-height: 340px; overflow: auto; display: flex; flex-direction: column; gap: 6px; }
.pick-row {
  display: flex; align-items: center; gap: 10px; padding: 9px 11px; border-radius: 13px;
  background: var(--lg-field-fill); cursor: pointer;
}
.w-now {
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  padding: 15px 16px; border-radius: 16px; background: var(--lg-field-fill); margin-bottom: 12px;
}
.w-temp { font-size: 32px; font-weight: 700; color: var(--text); margin-top: 2px; letter-spacing: -0.025em; }
.w-txt { font-size: 15px; font-weight: 500; color: var(--text2); margin-left: 6px; }
.w-days { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.w-day {
  padding: 10px 8px; border-radius: 14px; background: var(--lg-field-fill);
  border: 1px solid var(--border-subtle); text-align: center;
}
</style>
