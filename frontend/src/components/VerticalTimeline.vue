<script setup>
// 仿 Frigate 回放竖向时间轴：直接拖动红线回放（上下拖动红线跟手移动，靠近上下边缘自动滚屏，滚轮翻页）
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  dayStart: { type: Number, required: true },
  dayEnd: { type: Number, required: true },
  modelValue: { type: Number, required: true },
  segments: { type: Array, default: () => [] },
  motion: { type: Array, default: () => [] },
  reviews: { type: Array, default: () => [] },
  events: { type: Array, default: () => [] },
})
const emit = defineEmits(['update:modelValue', 'scrub', 'seek', 'dragging'])

const ZOOMS = [
  { label: '6h', secPerPx: 42, major: 3600, minor: 900 },
  { label: '2h', secPerPx: 14, major: 1800, minor: 300 },
  { label: '1h', secPerPx: 6, major: 600, minor: 60 },
  { label: '15m', secPerPx: 1.8, major: 120, minor: 30 },
  { label: '4m', secPerPx: 0.45, major: 30, minor: 5 },
]
const zoomIdx = ref(2)
const zoom = computed(() => ZOOMS[zoomIdx.value])

const wrapEl = ref(null)
const canvasEl = ref(null)
const dragging = ref(false)
const viewTopTs = ref(0) // 当前可视区域顶部对应的时间（上新下旧）

let W = 200
let H = 400
let ro = null
let edgeRaf = 0
let lastPointerY = 0

const pad = (n) => String(n).padStart(2, '0')
const clampTs = (t) => Math.max(props.dayStart, Math.min(props.dayEnd, Math.round(t)))

function hms(ts) {
  if (!ts) return '--:--:--'
  const d = new Date(ts * 1000)
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}
function hm(ts) {
  const d = new Date(ts * 1000)
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function clampViewTop(top) {
  const span = H * zoom.value.secPerPx
  const maxTop = props.dayEnd + span * 0.12
  const minTop = Math.min(maxTop, props.dayStart + span * 0.88)
  return Math.max(minTop, Math.min(maxTop, top))
}

function ensureVisible(ts, ratio = 0.25) {
  if (!H) return
  const spp = zoom.value.secPerPx
  if (!viewTopTs.value) {
    viewTopTs.value = clampViewTop(ts + H * ratio * spp)
    return
  }
  const y = (viewTopTs.value - ts) / spp
  if (y < 24 || y > H - 24) {
    viewTopTs.value = clampViewTop(ts + H * ratio * spp)
  }
}

// 红线在当前视口中的 Y 坐标（直接随拖动上下移动）
const needlePx = computed(() => {
  const spp = zoom.value.secPerPx
  const y = (viewTopTs.value - props.modelValue) / spp
  return Math.max(14, Math.min(Math.max(14, H - 14), y))
})

function draw() {
  const cv = canvasEl.value
  if (!cv || !W || !H) return
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) {
    cv.width = Math.round(W * dpr)
    cv.height = Math.round(H * dpr)
  }
  const ctx = cv.getContext('2d')
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, W, H)

  const dark = document.documentElement.getAttribute('data-theme') === 'dark'
  const spp = zoom.value.secPerPx
  const topTs = viewTopTs.value || props.dayEnd
  const tToY = (t) => (topTs - t) / spp
  const tTop = topTs
  const tBot = topTs - H * spp

  const labelW = 44
  const bandX = labelW + 6
  const bandW = Math.max(30, W - bandX - 18)
  const midX = bandX + bandW / 2

  // 超出当天可回放范围的区域加灰
  ctx.fillStyle = dark ? 'rgba(255,255,255,0.04)' : 'rgba(15,23,42,0.045)'
  const yEnd = tToY(props.dayEnd)
  if (yEnd > 0) ctx.fillRect(0, 0, W, Math.min(H, yEnd))
  const yStart = tToY(props.dayStart)
  if (yStart < H) ctx.fillRect(0, Math.max(0, yStart), W, H - Math.max(0, yStart))

  // 警报 / 检测区段底色
  for (const rv of props.reviews) {
    if (rv.e < tBot || rv.s > tTop) continue
    const y1 = tToY(rv.e)
    const y2 = tToY(rv.s)
    ctx.fillStyle = rv.sev === 'alert'
      ? (dark ? 'rgba(239,68,68,0.26)' : 'rgba(239,68,68,0.15)')
      : (dark ? 'rgba(245,158,11,0.22)' : 'rgba(245,158,11,0.14)')
    ctx.fillRect(bandX, y1, bandW, Math.max(2, y2 - y1))
  }

  // 录像覆盖淡蓝底带
  ctx.fillStyle = dark ? 'rgba(64,156,255,0.16)' : 'rgba(0,122,255,0.1)'
  for (const s of props.segments) {
    const st = Number(s.start_time || 0)
    const ed = Number(s.end_time || st + 10)
    if (ed < tBot || st > tTop) continue
    const y1 = tToY(ed)
    const y2 = tToY(st)
    ctx.fillRect(midX - 9, y1, 18, Math.max(1, y2 - y1 + 0.6))
  }

  // Frigate 风格橙黄对称动态脉冲
  ctx.fillStyle = dark ? 'rgba(255,186,48,0.95)' : 'rgba(245,158,11,0.95)'
  const slotH = Math.max(1.5, Math.min(4, (15 / spp) * 0.7))
  for (const it of props.motion) {
    if (it.t + 15 < tBot || it.t > tTop) continue
    const m = Number(it.m || 0)
    if (m <= 0.5) continue
    const y = tToY(it.t + 7.5)
    const half = Math.max(2, Math.min(1, m / 100) * (bandW / 2 - 4))
    ctx.fillRect(midX - half, y - slotH / 2, half * 2, slotH)
  }

  // 识别事件圆点（右侧）
  for (const ev of props.events) {
    const t = Number(ev.start_time || 0)
    if (t < tBot || t > tTop) continue
    const lbl = ev.label || ''
    ctx.fillStyle = lbl === 'person' ? '#ef4444'
      : ['car', 'truck', 'bus', 'motorcycle', 'bicycle'].includes(lbl) ? '#0a84ff' : '#30b958'
    ctx.beginPath()
    ctx.arc(W - 9, tToY(t), 3.2, 0, Math.PI * 2)
    ctx.fill()
  }

  // 刻度与时间标签（左侧）
  const { major, minor } = zoom.value
  const tzOff = new Date((props.modelValue || topTs) * 1000).getTimezoneOffset() * 60
  const first = Math.ceil((tBot - tzOff) / minor) * minor + tzOff
  ctx.font = '500 10.5px "SF Mono", ui-monospace, Menlo, Consolas, monospace'
  ctx.textAlign = 'left'
  ctx.textBaseline = 'middle'
  for (let t = first; t <= tTop; t += minor) {
    const y = Math.round(tToY(t)) + 0.5
    const isMajor = (t - tzOff) % major === 0
    ctx.strokeStyle = isMajor
      ? (dark ? 'rgba(255,255,255,0.4)' : 'rgba(15,23,42,0.35)')
      : (dark ? 'rgba(255,255,255,0.14)' : 'rgba(15,23,42,0.14)')
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(0, y)
    ctx.lineTo(isMajor ? 12 : 6, y)
    ctx.stroke()
    if (isMajor) {
      ctx.fillStyle = dark ? 'rgba(235,239,248,0.7)' : 'rgba(28,30,38,0.62)'
      ctx.fillText(major < 60 ? hms(t).slice(3) : hm(t), 14, y)
    }
  }
}

function stopEdgeScroll() {
  if (edgeRaf) cancelAnimationFrame(edgeRaf)
  edgeRaf = 0
}

function updateTsAtY(localY) {
  const clampedY = Math.max(0, Math.min(H, localY))
  const ts = clampTs(viewTopTs.value - clampedY * zoom.value.secPerPx)
  emit('update:modelValue', ts)
  emit('scrub', ts)
  return ts
}

function startEdgeScrollLoop() {
  if (edgeRaf) return
  let prev = performance.now()
  const tick = (now) => {
    if (!dragging.value) { edgeRaf = 0; return }
    const dt = Math.min(32, Math.max(4, now - prev))
    prev = now
    const edgeZone = Math.min(110, H * 0.25)
    let speedPxPerSec = 0
    if (lastPointerY < edgeZone) {
      const r = Math.min(1, (edgeZone - lastPointerY) / edgeZone)
      speedPxPerSec = Math.pow(r, 1.4) * 560 // 向上拉红线，进度条加速向上翻滚看更新时间
    } else if (lastPointerY > H - edgeZone) {
      const r = Math.min(1, (lastPointerY - (H - edgeZone)) / edgeZone)
      speedPxPerSec = -Math.pow(r, 1.4) * 560 // 向下拉红线，进度条加速向下翻滚看更早时间
    }
    if (speedPxPerSec !== 0) {
      const nextTop = clampViewTop(viewTopTs.value + (speedPxPerSec * dt / 1000) * zoom.value.secPerPx)
      if (nextTop !== viewTopTs.value) {
        viewTopTs.value = nextTop
        updateTsAtY(lastPointerY)
      }
      edgeRaf = requestAnimationFrame(tick)
    } else {
      edgeRaf = 0
    }
  }
  edgeRaf = requestAnimationFrame(tick)
}

function onDown(e) {
  if (e.target.closest('.vt-zoom')) return
  e.preventDefault()
  e.currentTarget.setPointerCapture(e.pointerId)
  dragging.value = true
  emit('dragging', true)
  const rect = wrapEl.value.getBoundingClientRect()
  lastPointerY = e.clientY - rect.top
  // 按下即把红线移到手指/鼠标位置，随后上下拖动红线实时跟手预览
  updateTsAtY(lastPointerY)
  startEdgeScrollLoop()
}

function onMove(e) {
  if (!dragging.value || !wrapEl.value) return
  const rect = wrapEl.value.getBoundingClientRect()
  lastPointerY = e.clientY - rect.top
  updateTsAtY(lastPointerY)
  const edgeZone = Math.min(110, H * 0.25)
  if (lastPointerY < edgeZone || lastPointerY > H - edgeZone) startEdgeScrollLoop()
}

function onUp() {
  if (!dragging.value) return
  dragging.value = false
  stopEdgeScroll()
  emit('dragging', false)
  emit('seek', props.modelValue)
}

function onWheel(e) {
  e.preventDefault()
  if (e.ctrlKey) {
    setZoom(e.deltaY < 0 ? 1 : -1)
    return
  }
  // 滚轮滚动可视时间窗（不改变红线时间，方便先翻到目标时段再拖红线）
  viewTopTs.value = clampViewTop(viewTopTs.value - e.deltaY * 0.65 * zoom.value.secPerPx)
}

function setZoom(d) {
  const nxt = Math.max(0, Math.min(ZOOMS.length - 1, zoomIdx.value + d))
  if (nxt === zoomIdx.value) return
  const curY = needlePx.value
  zoomIdx.value = nxt
  viewTopTs.value = clampViewTop(props.modelValue + curY * zoom.value.secPerPx)
}

function resize() {
  if (!wrapEl.value) return
  W = wrapEl.value.clientWidth || 200
  H = wrapEl.value.clientHeight || 400
  ensureVisible(props.modelValue || props.dayEnd, 0.25)
  draw()
}

onMounted(() => {
  resize()
  if (typeof ResizeObserver !== 'undefined' && wrapEl.value) {
    ro = new ResizeObserver(resize)
    ro.observe(wrapEl.value)
  }
})
onBeforeUnmount(() => {
  stopEdgeScroll()
  if (ro) ro.disconnect()
})

watch(() => [props.dayStart, props.dayEnd], () => {
  viewTopTs.value = 0
  ensureVisible(props.modelValue || props.dayEnd, 0.25)
  draw()
})
watch(() => props.modelValue, (v) => {
  if (!dragging.value) ensureVisible(v, 0.25)
  draw()
})
watch(() => [viewTopTs.value, props.segments, props.motion, props.reviews, props.events, zoomIdx.value], draw)
</script>

<template>
  <div ref="wrapEl" class="vt" :class="{ dragging }"
    @pointerdown="onDown" @pointermove="onMove" @pointerup="onUp" @pointercancel="onUp" @wheel="onWheel">
    <canvas ref="canvasEl" class="vt-canvas" />
    <!-- 可直接上下拖动的红线与时间胶囊 -->
    <div class="vt-needle" :style="{ top: `${needlePx}px` }">
      <span class="vt-line"></span>
      <span class="vt-pill mono">{{ hms(modelValue) }}</span>
    </div>
    <div class="vt-zoom">
      <button type="button" title="放大" :disabled="zoomIdx >= ZOOMS.length - 1" @click.stop="setZoom(1)">+</button>
      <span class="mono">{{ zoom.label }}</span>
      <button type="button" title="缩小" :disabled="zoomIdx <= 0" @click.stop="setZoom(-1)">−</button>
    </div>
  </div>
</template>

<style scoped>
.vt {
  position: relative; width: 100%; height: 100%; min-height: 220px; overflow: hidden;
  border-radius: 16px; background: var(--lg-field-fill); border: 1px solid var(--border-subtle);
  cursor: ns-resize; user-select: none; touch-action: none; overscroll-behavior: none;
}
.vt.dragging { cursor: grabbing; }
.vt-canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
.vt-needle {
  position: absolute; left: 0; right: 0; height: 0; z-index: 3; pointer-events: none;
  display: flex; align-items: center; justify-content: center;
}
.vt-line { position: absolute; left: 0; right: 0; height: 2px; background: #ef4444; transform: translateY(-1px); }
.vt-pill {
  position: relative; padding: 3px 11px; border-radius: 999px; background: #ef4444; color: #fff;
  font-size: 11.5px; font-weight: 600; box-shadow: 0 3px 10px rgba(239, 68, 68, 0.42); white-space: nowrap;
  transition: transform 0.12s;
}
.vt.dragging .vt-pill { transform: scale(1.08); }
.vt-zoom {
  position: absolute; right: 8px; bottom: 8px; z-index: 4;
  display: flex; flex-direction: column; align-items: center; gap: 2px; padding: 3px;
  border-radius: 14px; background: var(--panel-solid); border: 1px solid var(--border);
  box-shadow: 0 4px 14px -4px rgba(var(--lg-shadow-color), 0.25);
}
.vt-zoom button {
  width: 28px; height: 28px; border-radius: 50%; border: none; background: transparent;
  color: var(--text); font-size: 16px; font-weight: 600; cursor: pointer;
}
.vt-zoom button:hover:not(:disabled) { background: var(--lg-field-fill); }
.vt-zoom button:disabled { opacity: 0.35; cursor: not-allowed; }
.vt-zoom span { font-size: 10px; color: var(--text2); }
</style>
