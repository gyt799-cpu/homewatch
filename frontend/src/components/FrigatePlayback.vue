<script setup>
// 仿 Frigate 原生回放模块：桌面端左视频+右竖向时间轴，手机端全屏上视频+下大面积竖向时间轴
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Hls from 'hls.js'
import Icon from './Icon.vue'
import VerticalTimeline from './VerticalTimeline.vue'
import { api } from '../api'
import { LABEL_ZH } from '../utils'

const props = defineProps({
  deviceId: [Number, String],
  camera: String,
  cameras: { type: Array, default: () => [] },
})
const emit = defineEmits(['switch-live', 'select-camera', 'close'])

const stageEl = ref(null)
const videoEl = ref(null)

const loading = ref(false)
const buffering = ref(false)
const errorMsg = ref('')
const summary = ref([]) // [{ day, hours }]
const curDay = ref('')
const dayStart = ref(0)
const dayEnd = ref(0)
const cursorTs = ref(0)
const dragging = ref(false)
const showEvents = ref(false)
const showDayMenu = ref(false)

const segments = ref([])
const events = ref([])
const previews = ref([]) // [{ start, end, url }]
const frames = ref([])   // [{ ts, file }]
const motion = ref([])   // [{ t, m }]
const reviews = ref([])  // [{ s, e, sev }]

const hasSource = ref(false)
const clipStart = ref(0)
const clipEnd = ref(0)
const playing = ref(false)
const muted = ref(true)
const rate = ref(1)
const RATES = [1, 2, 4]

// 3 槽位预览 MP4 预加载池（上一小时 + 当前小时 + 下一小时）+ 14ms WebP 实时帧
const targetPreviewUrl = ref('')
const shownPreviewUrl = ref('')
const previewMode = ref('none') // 'none' | 'video' | 'image'
const scrubImageUrl = ref('')

const activePreviewPool = computed(() => {
  const list = previews.value
  if (!list.length) return []
  let idx = list.findIndex((p) => p.url === targetPreviewUrl.value)
  if (idx < 0) idx = list.length - 1
  const out = []
  const seen = new Set()
  for (const i of [idx - 1, idx, idx + 1]) {
    if (i >= 0 && i < list.length && !seen.has(list[i].url)) {
      seen.add(list[i].url)
      out.push(list[i])
    }
  }
  if (shownPreviewUrl.value && !seen.has(shownPreviewUrl.value)) {
    const prev = list.find((p) => p.url === shownPreviewUrl.value)
    if (prev) out.push(prev)
  }
  return out
})

const previewEls = new Map()
const pendingSeeks = new Map()
let mediaToken = ''
let hls = null
let hlsVodKey = ''
let hlsRecoverCount = 0
let bufTimer = null
let frameBusy = false
let frameQueuedUrl = null
let frameActive = false

function withMt(url) {
  if (!mediaToken || !url) return url
  return `${url}${url.includes('?') ? '&' : '?'}mt=${encodeURIComponent(mediaToken)}`
}

const pad2 = (n) => String(n).padStart(2, '0')
function fmtHms(ts) {
  if (!ts) return '--:--:--'
  const d = new Date(ts * 1000)
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`
}
function dayLabel(dayStr) {
  if (!dayStr) return '选择日期'
  const now = new Date()
  const fmt = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
  if (dayStr === fmt(now)) return '今天'
  if (dayStr === fmt(new Date(now.getTime() - 86400000))) return '昨天'
  return dayStr.slice(5)
}

function setPreviewRef(url, el) {
  if (el) previewEls.set(url, el)
  else {
    previewEls.delete(url)
    pendingSeeks.delete(url)
  }
}

function findPreviewMp4(ts) {
  const list = previews.value
  for (let i = list.length - 1; i >= 0; i--) {
    const p = list[i]
    if (ts >= p.start && ts <= p.end) return p
  }
  return null
}

function findNearestFrame(ts) {
  const list = frames.value
  if (!list.length) return null
  let lo = 0
  let hi = list.length - 1
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (list[mid].ts < ts) lo = mid + 1
    else hi = mid
  }
  let best = list[lo]
  if (lo > 0 && Math.abs(list[lo - 1].ts - ts) < Math.abs(best.ts - ts)) best = list[lo - 1]
  return Math.abs(best.ts - ts) <= 25 ? best : null
}

function requestScrubImage(url) {
  if (url === scrubImageUrl.value && previewMode.value === 'image') return
  frameQueuedUrl = url
  if (frameBusy) return
  frameBusy = true
  const run = () => {
    const targetUrl = frameQueuedUrl
    frameQueuedUrl = null
    if (!targetUrl || !frameActive) {
      frameBusy = false
      return
    }
    const img = new Image()
    img.onload = () => {
      if (frameActive) {
        scrubImageUrl.value = targetUrl
        previewMode.value = 'image'
      }
      if (frameQueuedUrl && frameActive) run()
      else frameBusy = false
    }
    img.onerror = () => {
      if (frameQueuedUrl && frameActive) run()
      else frameBusy = false
    }
    img.src = targetUrl
  }
  run()
}

function applyPreviewSeek(url, offset, maxDur = 3600) {
  const pv = previewEls.get(url)
  if (!pv || pv.readyState < 1) {
    pendingSeeks.set(url, offset)
    return
  }
  const dur = Number.isFinite(pv.duration) && pv.duration > 0 ? pv.duration : maxDur
  const clamped = Math.max(0, Math.min(dur - 0.1, offset))
  if (pv.seeking) {
    pendingSeeks.set(url, clamped)
    return
  }
  if (Math.abs(pv.currentTime - clamped) < 0.08) {
    if (url === targetPreviewUrl.value && pv.readyState >= 2) shownPreviewUrl.value = url
    return
  }
  pendingSeeks.delete(url)
  pv.currentTime = clamped
}

function onPreviewReady(url) {
  const pv = previewEls.get(url)
  if (!pv) return
  if (pendingSeeks.has(url)) {
    const off = pendingSeeks.get(url)
    pendingSeeks.delete(url)
    applyPreviewSeek(url, off)
  } else if (url === targetPreviewUrl.value && pv.readyState >= 2) {
    shownPreviewUrl.value = url
  }
}

function onPreviewSeeked(url) {
  const pv = previewEls.get(url)
  if (!pv) return
  if (url === targetPreviewUrl.value) shownPreviewUrl.value = url
  if (pendingSeeks.has(url)) {
    const off = pendingSeeks.get(url)
    pendingSeeks.delete(url)
    if (Math.abs(pv.currentTime - off) >= 0.08) pv.currentTime = off
  }
}

function clearPreview() {
  clearTimeout(bufTimer)
  buffering.value = false
  frameActive = false
  frameQueuedUrl = null
  pendingSeeks.clear()
  previewMode.value = 'none'
  scrubImageUrl.value = ''
}

function onScrub(ts) {
  if (!ts) return
  const target = Math.max(dayStart.value, Math.min(dayEnd.value, Math.floor(ts)))
  clearTimeout(bufTimer)
  buffering.value = false
  if (videoEl.value && !videoEl.value.paused) videoEl.value.pause()

  // 1) 已归档整点：3 槽位预加载预览 MP4 60fps 丝滑跟手
  const mp4 = findPreviewMp4(target)
  if (mp4) {
    frameActive = false
    frameQueuedUrl = null
    const offset = Math.max(0, target - mp4.start)
    previewMode.value = 'video'
    targetPreviewUrl.value = mp4.url
    const pv = previewEls.get(mp4.url)
    if (pv && pv.readyState >= 2 && !shownPreviewUrl.value) shownPreviewUrl.value = mp4.url
    applyPreviewSeek(mp4.url, offset, Math.max(1, mp4.end - mp4.start))
    return
  }

  // 2) 当前未归档小时：Frigate 预缓存 1 秒 WebP 帧（~14ms）
  const fr = findNearestFrame(target)
  if (fr) {
    frameActive = true
    requestScrubImage(`/api/frigate/${props.deviceId}/preview/frame/${encodeURIComponent(fr.file)}`)
    return
  }

  // 3) 兜底单帧
  frameActive = true
  requestScrubImage(`/api/frigate/${props.deviceId}/camera/${encodeURIComponent(props.camera)}/frame/${target}.jpg?h=480`)
}

function onDragging(v) {
  dragging.value = v
  if (!v) frameQueuedUrl = null
}

// ---------- 主高清播放引擎（Frigate 原生 HLS VOD：自动适配手机端原生 HEVC HLS 与桌面 MSE hls.js） ----------
function destroyHls() {
  if (hls) {
    try { hls.destroy() } catch {}
    hls = null
  }
  hlsVodKey = ''
  hlsRecoverCount = 0
  if (videoEl.value) {
    try {
      videoEl.value.pause()
      videoEl.value.removeAttribute('src')
      videoEl.value.load()
    } catch {}
  }
}

async function safePlay(el) {
  if (!el) return
  try {
    el.playbackRate = rate.value
    await el.play()
  } catch (err) {
    if (err?.name === 'NotAllowedError' && !el.muted) {
      muted.value = true
      el.muted = true
      el.play().catch(() => {})
    }
  }
}

function attachNativeHls(el, vodUrl, startPos, vodKey) {
  destroyHls()
  hlsVodKey = vodKey
  hasSource.value = true
  el.muted = muted.value
  el.src = vodUrl
  const onMeta = () => {
    el.removeEventListener('loadedmetadata', onMeta)
    try { el.currentTime = startPos } catch {}
    safePlay(el)
  }
  el.addEventListener('loadedmetadata', onMeta)
}

async function loadVod(st, ed, targetTs) {
  await nextTick()
  const el = videoEl.value
  if (!el) return
  const cam = encodeURIComponent(props.camera)
  const vodUrl = mediaToken
    ? `/api/frigate/${props.deviceId}/vod/t/${encodeURIComponent(mediaToken)}/${cam}/start/${st}/end/${ed}/master.m3u8`
    : `/api/frigate/${props.deviceId}/vod/${cam}/start/${st}/end/${ed}/master.m3u8`
  const startPos = Math.max(0, targetTs - st)
  const vodKey = `${props.deviceId}:${props.camera}:${st}:${ed}`

  // 同小时内秒跳，不重建流
  if (hlsVodKey === vodKey && hasSource.value) {
    try { el.currentTime = startPos } catch {}
    safePlay(el)
    return
  }

  const canNativeHls = Boolean(
    el.canPlayType('application/vnd.apple.mpegurl') || el.canPlayType('application/x-mpegURL'),
  )
  const canMseHevc = typeof MediaSource !== 'undefined' && (
    MediaSource.isTypeSupported('video/mp4; codecs="hev1.1.6.L153.a0"')
    || MediaSource.isTypeSupported('video/mp4; codecs="hvc1.1.6.L153.a0"')
  )
  const isMobileUa = /Android|iPhone|iPad|iPod|Mobile|Vivo|OPPO|HUAWEI/i.test(navigator.userAgent || '')

  // 关键兼容策略：手机浏览器若支持原生 HLS 且 MSE 不支持 H.265/HEVC，直接走原生 HLS（硬件解码不黑屏不报错）
  if (canNativeHls && (isMobileUa && !canMseHevc || !Hls.isSupported())) {
    attachNativeHls(el, vodUrl, startPos, vodKey)
    return
  }

  if (Hls.isSupported()) {
    destroyHls()
    hasSource.value = true
    hlsVodKey = vodKey
    hlsRecoverCount = 0
    el.muted = muted.value
    const inst = new Hls({
      startPosition: startPos,
      enableWorker: true,
      lowLatencyMode: false,
      maxBufferHole: 0.5,
      backBufferLength: 25,
      maxBufferLength: 25,
      maxMaxBufferLength: 45,
      xhrSetup: (xhr) => { xhr.withCredentials = true },
    })
    hls = inst
    inst.loadSource(vodUrl)
    inst.attachMedia(el)
    inst.on(Hls.Events.MANIFEST_PARSED, () => {
      if (hls === inst) safePlay(el)
    })
    inst.on(Hls.Events.ERROR, (_, data) => {
      if (hls !== inst || !data?.fatal) return
      if (data.type === Hls.ErrorTypes.NETWORK_ERROR && hlsRecoverCount < 1) {
        hlsRecoverCount++
        inst.startLoad()
        return
      }
      if (data.type === Hls.ErrorTypes.MEDIA_ERROR && hlsRecoverCount < 2 && data.details !== 'bufferAddCodecError') {
        hlsRecoverCount++
        inst.recoverMediaError()
        return
      }
      // MSE 解码失败（如手机浏览器 MSE 不支持 HEVC）→ 优先切原生 HLS，不再退回容易被劫持的大 MP4
      if (canNativeHls) {
        attachNativeHls(el, vodUrl, startPos, vodKey)
        return
      }
      // 最终兜底：60 秒短片段 MP4
      destroyHls()
      hasSource.value = true
      const mp4End = Math.min(targetTs + 60, dayEnd.value)
      clipStart.value = targetTs
      clipEnd.value = mp4End
      el.src = withMt(`/api/frigate/${props.deviceId}/camera/${cam}/recording.mp4?start=${targetTs}&end=${mp4End}`)
      safePlay(el)
    })
    return
  }

  if (canNativeHls) {
    attachNativeHls(el, vodUrl, startPos, vodKey)
    return
  }

  destroyHls()
  hasSource.value = true
  const mp4End = Math.min(targetTs + 60, dayEnd.value)
  clipStart.value = targetTs
  clipEnd.value = mp4End
  el.src = withMt(`/api/frigate/${props.deviceId}/camera/${cam}/recording.mp4?start=${targetTs}&end=${mp4End}`)
  safePlay(el)
}

function seekTo(ts, forceReload = false) {
  if (!ts) return
  errorMsg.value = ''
  const target = Math.max(dayStart.value, Math.min(dayEnd.value, Math.floor(ts)))
  cursorTs.value = target

  // 1 小时 HLS VOD 窗口
  const maxEnd = dayEnd.value
  let st = Math.max(dayStart.value, Math.floor(target / 3600) * 3600)
  const ed = Math.min(st + 3600, maxEnd)
  if (ed - st < 30) st = Math.max(dayStart.value, ed - 600)
  if (ed <= st) {
    errorMsg.value = '该时刻暂无录像'
    return
  }

  if (forceReload) hlsVodKey = ''
  clipStart.value = st
  clipEnd.value = ed
  clearTimeout(bufTimer)
  bufTimer = setTimeout(() => { buffering.value = true }, 260)
  loadVod(st, ed, target)
}

function onVideoReady() {
  if (videoEl.value) videoEl.value.playbackRate = rate.value
  if (!dragging.value) clearPreview()
}
function onVideoPlaying() {
  playing.value = true
  if (!dragging.value) clearPreview()
}
function onVideoSeeked() {
  if (!dragging.value && videoEl.value && videoEl.value.readyState >= 2) clearPreview()
}
function onVideoTimeUpdate() {
  if (dragging.value || !videoEl.value || !clipStart.value) return
  const t = Math.floor(clipStart.value + videoEl.value.currentTime)
  if (t >= dayStart.value && t <= dayEnd.value) cursorTs.value = t
}
function onVideoEnded() {
  if (clipEnd.value && clipEnd.value < dayEnd.value - 5) seekTo(clipEnd.value, true)
}
function onVideoError() {
  if (hls) return
  buffering.value = false
  errorMsg.value = '该时段暂无可播放录像，请上下滑动时间轴切换'
}

function togglePlay() {
  const el = videoEl.value
  if (!el) return
  if (el.paused) safePlay(el)
  else el.pause()
}
function stepSec(delta) {
  seekTo((cursorTs.value || clipStart.value) + delta)
}
function cycleRate() {
  const next = RATES[(RATES.indexOf(rate.value) + 1) % RATES.length]
  rate.value = next
  if (videoEl.value) videoEl.value.playbackRate = next
}
function toggleMute() {
  muted.value = !muted.value
  if (videoEl.value) {
    videoEl.value.muted = muted.value
    if (!muted.value && videoEl.value.paused) safePlay(videoEl.value)
  }
}
function toggleFullscreen() {
  const el = stageEl.value || videoEl.value
  if (!el) return
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {})
  else if (el.requestFullscreen) el.requestFullscreen().catch(() => {})
  else if (videoEl.value?.webkitEnterFullscreen) videoEl.value.webkitEnterFullscreen()
}

function jumpEvent(ev) {
  if (!ev?.start_time) return
  showEvents.value = false
  const t = Math.max(dayStart.value, Math.floor(ev.start_time) - 3)
  seekTo(t)
}

async function selectDay(dayStr) {
  curDay.value = dayStr
  showDayMenu.value = false
  loading.value = true
  errorMsg.value = ''
  clearPreview()
  destroyHls()
  hasSource.value = false
  targetPreviewUrl.value = ''
  shownPreviewUrl.value = ''

  const [y, m, d] = dayStr.split('-').map(Number)
  const st = Math.floor(new Date(y, m - 1, d, 0, 0, 0).getTime() / 1000)
  const nowTs = Math.floor(Date.now() / 1000)
  const maxTs = Math.min(st + 86399, nowTs)
  dayStart.value = st
  dayEnd.value = maxTs

  try {
    const cam = encodeURIComponent(props.camera)
    const [segs, evs, prevBundle] = await Promise.all([
      api(`/frigate/${props.deviceId}/camera/${cam}/recordings?after=${st}&before=${maxTs}`, { silent: true }).catch(() => []),
      api(`/frigate/${props.deviceId}/events?camera=${cam}&after=${st}&before=${maxTs}&limit=100`, { silent: true }).catch(() => []),
      api(`/frigate/${props.deviceId}/camera/${cam}/previews?after=${st}&before=${maxTs}`, { silent: true }).catch(() => null),
    ])
    segments.value = Array.isArray(segs) ? segs : []
    events.value = Array.isArray(evs) ? evs : []
    previews.value = Array.isArray(prevBundle?.previews)
      ? prevBundle.previews.map((p) => ({ ...p, url: withMt(p.url) }))
      : []
    frames.value = Array.isArray(prevBundle?.frames) ? prevBundle.frames : []
    motion.value = Array.isArray(prevBundle?.motion) ? prevBundle.motion : []
    reviews.value = Array.isArray(prevBundle?.reviews) ? prevBundle.reviews : []
    if (previews.value.length) targetPreviewUrl.value = previews.value[previews.value.length - 1].url

    if (segments.value.length) {
      const last = segments.value[segments.value.length - 1]
      const initTs = Math.max(st, Math.floor((last.end_time || maxTs) - 90))
      seekTo(initTs, true)
    } else if (events.value.length) {
      jumpEvent(events.value[0])
    } else {
      cursorTs.value = maxTs
      errorMsg.value = '该日期暂无录像记录'
    }
  } finally {
    loading.value = false
  }
}

async function init() {
  loading.value = true
  errorMsg.value = ''
  try {
    const cam = encodeURIComponent(props.camera)
    const [mtRes, sum] = await Promise.all([
      api('/auth/media-token', { silent: true }).catch(() => null),
      api(`/frigate/${props.deviceId}/camera/${cam}/recordings/summary`, { silent: true }).catch(() => []),
    ])
    if (mtRes?.token) mediaToken = mtRes.token
    const days = (Array.isArray(sum) ? sum : []).filter((d) => d.day && (d.hours || []).some((h) => (h.duration || 0) > 0))
    days.sort((a, b) => String(b.day).localeCompare(String(a.day)))
    summary.value = days
    if (days.length) await selectDay(days[0].day)
    else {
      const n = new Date()
      await selectDay(`${n.getFullYear()}-${pad2(n.getMonth() + 1)}-${pad2(n.getDate())}`)
    }
  } finally {
    loading.value = false
  }
}

onMounted(init)
onBeforeUnmount(() => {
  clearTimeout(bufTimer)
  destroyHls()
})
watch(() => [props.deviceId, props.camera], init)
</script>

<template>
  <div class="fp-shell">
    <!-- 顶部栏（仿 Frigate 回放页顶栏：返回 / 实时切换 / 摄像头 / 日期 / 事件） -->
    <div class="fp-top">
      <button class="btn btn-sm btn-icon" title="关闭" @click="emit('close')">
        <Icon name="back" :size="16" />
      </button>
      <div class="tabs" style="margin-bottom: 0">
        <button @click="emit('switch-live')">实时</button>
        <button class="active">回放</button>
      </div>
      <select v-if="cameras.length > 1" :value="camera" class="select fp-cam-sel"
        @change="(e) => emit('select-camera', e.target.value)">
        <option v-for="c in cameras" :key="c.name" :value="c.name">{{ c.name }}</option>
      </select>
      <span v-else class="fp-cam-name ellipsis">{{ camera }}</span>

      <div class="spacer"></div>

      <!-- 日期选择下拉（桌面和手机都极省空间） -->
      <div class="fp-day-wrap">
        <button class="btn btn-sm" @click="showDayMenu = !showDayMenu">
          {{ dayLabel(curDay) }} ▾
        </button>
        <div v-if="showDayMenu" class="fp-day-menu">
          <button v-for="d in summary.slice(0, 14)" :key="d.day"
            :class="{ active: curDay === d.day }" @click="selectDay(d.day)">
            <span>{{ dayLabel(d.day) }}</span>
            <small class="mono">{{ d.day.slice(5) }}</small>
          </button>
        </div>
      </div>

      <button v-if="events.length" class="btn btn-sm" :class="{ 'btn-primary': showEvents }"
        @click="showEvents = !showEvents">
        事件 {{ events.length }}
      </button>
    </div>

    <!-- 主体：桌面左视频+右竖向时间轴；手机上视频+下全屏竖向时间轴 -->
    <div class="fp-body">
      <!-- 左侧/上方：视频舞台 -->
      <div class="fp-main">
        <div ref="stageEl" class="fp-stage">
          <video v-show="hasSource" ref="videoEl" class="fp-video" autoplay playsinline
            webkit-playsinline="true" x5-playsinline="true" x5-video-player-type="h5"
            x5-video-player-fullscreen="false" disableremoteplayback disablepictureinpicture
            :muted="muted"
            @click="togglePlay"
            @loadeddata="onVideoReady"
            @loadedmetadata="videoEl && (videoEl.playbackRate = rate)"
            @playing="onVideoPlaying" @play="playing = true" @pause="playing = false"
            @seeked="onVideoSeeked"
            @timeupdate="onVideoTimeUpdate" @ended="onVideoEnded"
            @error="onVideoError" />

          <div v-if="!hasSource" class="fp-empty">
            <div v-if="loading" class="fp-spin"></div>
            <span>{{ loading ? '正在加载录像时间轴…' : (errorMsg || '上下划动时间轴即可回放') }}</span>
          </div>

          <!-- 3 槽位预览 MP4 覆盖层（跨整点 0 闪切、非打断追帧） -->
          <video v-for="p in activePreviewPool" :key="p.url"
            :ref="(el) => setPreviewRef(p.url, el)"
            v-show="previewMode === 'video' && (shownPreviewUrl === p.url || (!shownPreviewUrl && targetPreviewUrl === p.url))"
            class="fp-overlay-media" :src="p.url" muted playsinline webkit-playsinline="true"
            x5-playsinline="true" x5-video-player-type="h5" disableremoteplayback disablepictureinpicture
            preload="auto"
            @loadedmetadata="onPreviewReady(p.url)"
            @loadeddata="onPreviewReady(p.url)"
            @seeked="onPreviewSeeked(p.url)" />

          <!-- 当前小时预缓存 WebP 单帧覆盖层 -->
          <img v-show="previewMode === 'image' && scrubImageUrl" :src="scrubImageUrl" class="fp-overlay-media" alt="" />

          <!-- 缓冲圈（与 Frigate 同款居中轻盈加载圈） -->
          <div v-if="buffering && !dragging" class="fp-buf"><div class="fp-spin"></div></div>

          <!-- 拖动中悬浮精确时间胶囊 -->
          <div v-if="dragging && cursorTs" class="fp-scrub-pill mono">{{ curDay }} {{ fmtHms(cursorTs) }}</div>

          <!-- 仿 Frigate 底部悬浮毛玻璃播控胶囊（直接叠在画面下方，省空间且手机不溢出） -->
          <div class="fp-hud" @click.stop>
            <button type="button" :title="muted ? '开启声音' : '静音'" @click="toggleMute">
              <Icon :name="muted ? 'volumeOff' : 'volume'" :size="16" />
            </button>
            <button type="button" title="后退 10 秒" @click="stepSec(-10)">−10s</button>
            <button type="button" class="fp-play-btn" :title="playing ? '暂停' : '播放'" @click="togglePlay">
              <Icon :name="playing ? 'pause' : 'play'" :size="16" />
            </button>
            <button type="button" title="前进 10 秒" @click="stepSec(10)">+10s</button>
            <button type="button" class="mono" title="切换倍速" @click="cycleRate">{{ rate }}x</button>
            <button type="button" title="全屏" @click="toggleFullscreen">
              <Icon name="expand" :size="15" />
            </button>
          </div>
        </div>

        <div v-if="errorMsg && hasSource" class="small c-warn" style="padding: 4px 8px">{{ errorMsg }}</div>

        <!-- 桌面端底部当天事件快捷条（手机端通过顶部「事件」按钮展开，不抢时间轴高度） -->
        <div v-if="events.length" class="fp-ev-bar" :class="{ open: showEvents }">
          <button v-for="ev in events.slice(0, 24)" :key="ev.id" class="fp-ev" @click="jumpEvent(ev)">
            <img :src="`/api/frigate/${deviceId}/event/${ev.id}/thumbnail.jpg`" loading="lazy" alt="" />
            <div class="fp-ev-txt">
              <b>{{ LABEL_ZH[ev.label] || ev.label }}</b>
              <small class="mono">{{ fmtHms(ev.start_time) }}</small>
            </div>
          </button>
        </div>
      </div>

      <!-- 右侧/下方：仿 Frigate 大面积竖向可划时间轴 -->
      <div class="fp-side">
        <VerticalTimeline
          v-if="dayStart && dayEnd"
          v-model="cursorTs"
          :day-start="dayStart"
          :day-end="dayEnd"
          :segments="segments"
          :motion="motion"
          :reviews="reviews"
          :events="events"
          @dragging="onDragging"
          @scrub="onScrub"
          @seek="(ts) => seekTo(ts)"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.fp-shell {
  display: flex; flex-direction: column; gap: 10px;
  height: 100%; min-height: 0;
}
.fp-top {
  display: flex; align-items: center; gap: 8px; flex-wrap: nowrap;
  position: relative; z-index: 10; flex-shrink: 0;
}
.fp-cam-sel { height: 30px; width: auto; max-width: 150px; font-size: 12.5px; padding: 0 8px; }
.fp-cam-name { font-size: 13.5px; font-weight: 600; max-width: 150px; }

.fp-day-wrap { position: relative; }
.fp-day-menu {
  position: absolute; right: 0; top: calc(100% + 6px); z-index: 30;
  min-width: 132px; max-height: 260px; overflow: auto; padding: 5px;
  border-radius: 14px; background: var(--panel-solid); border: 1px solid var(--border);
  box-shadow: var(--shadow-lg); display: flex; flex-direction: column; gap: 3px;
}
.fp-day-menu button {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  padding: 6px 10px; border-radius: 9px; border: none; background: transparent;
  color: var(--text); font-size: 12.5px; cursor: pointer; font-family: inherit;
}
.fp-day-menu button:hover { background: var(--lg-field-fill); }
.fp-day-menu button.active { background: var(--primary); color: #fff; }
.fp-day-menu button.active small { color: rgba(255, 255, 255, 0.85); }
.fp-day-menu small { font-size: 11px; color: var(--muted); }

/* 桌面端：左宽视频 + 右竖向时间轴 */
.fp-body {
  flex: 1; min-height: 0;
  display: grid; grid-template-columns: minmax(0, 1fr) 210px; gap: 12px;
}
.fp-main { display: flex; flex-direction: column; gap: 10px; min-width: 0; min-height: 0; }
.fp-side { min-height: 360px; height: 100%; }

.fp-stage {
  position: relative; width: 100%; aspect-ratio: 16 / 9;
  background: #020617; border-radius: 16px; overflow: hidden; flex-shrink: 0;
}
.fp-video { width: 100%; height: 100%; object-fit: contain; display: block; background: #000; cursor: pointer; }
.fp-overlay-media {
  position: absolute; inset: 0; width: 100%; height: 100%;
  object-fit: contain; background: #000; z-index: 2; pointer-events: none;
}
.fp-empty {
  position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 10px; color: #e2e8f0; font-size: 13px; background: rgba(2, 6, 23, 0.72);
}
.fp-buf {
  position: absolute; inset: 0; z-index: 4; display: flex; align-items: center; justify-content: center; pointer-events: none;
}
.fp-spin {
  width: 28px; height: 28px; border-radius: 50%;
  border: 2.5px solid rgba(255, 255, 255, 0.25); border-top-color: #fff;
  animation: fp-rot 0.8s linear infinite;
}
@keyframes fp-rot { to { transform: rotate(360deg); } }

.fp-scrub-pill {
  position: absolute; top: 10px; left: 50%; transform: translateX(-50%); z-index: 5;
  padding: 4px 12px; border-radius: 999px; background: rgba(239, 68, 68, 0.92); color: #fff;
  font-size: 12.5px; font-weight: 600; pointer-events: none; white-space: nowrap;
}

/* 仿 Frigate 悬浮毛玻璃播控条 */
.fp-hud {
  position: absolute; left: 50%; bottom: 10px; transform: translateX(-50%); z-index: 6;
  display: inline-flex; align-items: center; gap: 4px; padding: 4px 8px;
  border-radius: 999px; background: rgba(15, 23, 42, 0.62);
  backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px);
  border: 1px solid rgba(255, 255, 255, 0.18);
  max-width: calc(100% - 16px);
}
.fp-hud button {
  height: 30px; min-width: 30px; padding: 0 7px; border-radius: 999px; border: none;
  background: transparent; color: #fff; font-size: 12px; font-weight: 600;
  cursor: pointer; display: inline-flex; align-items: center; justify-content: center;
  font-family: inherit; transition: background 0.15s;
}
.fp-hud button:hover { background: rgba(255, 255, 255, 0.16); }
.fp-hud .fp-play-btn { background: rgba(255, 255, 255, 0.22); width: 34px; padding: 0; }

.fp-ev-bar {
  display: flex; gap: 8px; overflow-x: auto; padding-bottom: 2px; scrollbar-width: none;
}
.fp-ev-bar::-webkit-scrollbar { display: none; }
.fp-ev {
  display: flex; align-items: center; gap: 7px; flex-shrink: 0;
  padding: 4px 10px 4px 4px; border-radius: 12px; border: 1px solid var(--border-subtle);
  background: var(--panel); color: var(--text); cursor: pointer; font-family: inherit; text-align: left;
}
.fp-ev img { width: 42px; height: 30px; border-radius: 8px; object-fit: cover; }
.fp-ev-txt { display: flex; flex-direction: column; line-height: 1.25; }
.fp-ev-txt b { font-size: 12px; font-weight: 600; }
.fp-ev-txt small { font-size: 10.5px; color: var(--muted); }

/* 手机端（< 860px）：完全对齐 Frigate 手机端上视频 + 下大面积竖向时间轴 */
@media (max-width: 860px) {
  .fp-shell { gap: 8px; }
  .fp-body {
    display: flex; flex-direction: column; gap: 8px;
  }
  .fp-main { flex-shrink: 0; gap: 6px; }
  .fp-stage { border-radius: 12px; }
  .fp-side { flex: 1; min-height: 240px; }
  .fp-ev-bar { display: none; }
  .fp-ev-bar.open { display: flex; }
}
</style>
