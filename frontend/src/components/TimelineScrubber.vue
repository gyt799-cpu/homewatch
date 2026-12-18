<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  dayStart: { type: Number, required: true }, // 当天 00:00:00 Unix 秒
  dayEnd: { type: Number, required: true },   // 当天最大可回放时间（今天则为当前时间）
  modelValue: { type: Number, required: true }, // 当前中心红线对应的 Unix 秒
  segments: { type: Array, default: () => [] }, // Frigate recordings 分段 [{ start_time, end_time, motion, objects }]
  events: { type: Array, default: () => [] },   // 当天识别事件 [{ id, label, start_time, end_time }]
  motion: { type: Array, default: () => [] },   // Frigate 原生 15s 动态波形 [{ t, m }]
  reviews: { type: Array, default: () => [] },  // Frigate 原生警报/检测区段 [{ s, e, sev }]
})

const emit = defineEmits(['update:modelValue', 'scrub', 'seek', 'dragging'])

const wrapEl = ref(null)
const canvasEl = ref(null)
const dragging = ref(false)

// 4 级缩放：每像素对应的秒数（越大越宽视野，越小越精细）
const ZOOMS = [
  { label: '24h', secPerPx: 96, major: 7200, minor: 1800 },
  { label: '4h', secPerPx: 18, major: 1800, minor: 300 },
  { label: '1h', secPerPx: 4.5, major: 600, minor: 60 },
  { label: '15m', secPerPx: 1.2, major: 120, minor: 15 },
]
const zoomIdx = ref(2) // 默认 1 小时精细视野，最适合滑动找画面
const curZoom = computed(() => ZOOMS[zoomIdx.value])

let width = 600
let height = 104
let dragStartX = 0
let dragStartTs = 0
let moved = false
let wheelTimer = null
let resizeObs = null
let lastX = 0
let lastT = 0
let velocityPxMs = 0
let inertiaRaf = 0
let curTsFloat = 0

const pad2 = (n) => String(n).padStart(2, '0')
function fmtClock(ts) {
  if (!ts) return '--:--:--'
  const d = new Date(ts * 1000)
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`
}
function fmtHM(ts) {
  const d = new Date(ts * 1000)
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`
}

function clampTs(ts) {
  return Math.max(props.dayStart, Math.min(props.dayEnd, Math.round(ts)))
}

function draw() {
  const canvas = canvasEl.value
  if (!canvas || !width) return
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
    canvas.width = Math.round(width * dpr)
    canvas.height = Math.round(height * dpr)
  }
  const ctx = canvas.getContext('2d')
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, width, height)

  const dark = document.documentElement.getAttribute('data-theme') === 'dark'
  const secPerPx = curZoom.value.secPerPx
  const centerTs = props.modelValue
  const halfW = width / 2
  const minVisTs = centerTs - halfW * secPerPx
  const maxVisTs = centerTs + halfW * secPerPx
  const tsToX = (t) => halfW + (t - centerTs) / secPerPx

  // 1. 有效日期范围底色区分（超出当天范围的区域更暗）
  const validL = Math.max(0, tsToX(props.dayStart))
  const validR = Math.min(width, tsToX(props.dayEnd))
  ctx.fillStyle = dark ? 'rgba(255, 255, 255, 0.03)' : 'rgba(15, 23, 42, 0.03)'
  if (validL > 0) ctx.fillRect(0, 0, validL, height)
  if (validR < width) ctx.fillRect(validR, 0, width - validR, height)

  // 2. 警报 / 检测区段底带（仿 Frigate 浅红/浅橙高亮带）
  const midY = 60
  const alertBand = dark ? 'rgba(239, 68, 68, 0.28)' : 'rgba(239, 68, 68, 0.16)'
  const detBand = dark ? 'rgba(245, 158, 11, 0.24)' : 'rgba(245, 158, 11, 0.16)'
  for (let i = 0; i < props.reviews.length; i++) {
    const rv = props.reviews[i]
    if (rv.e < minVisTs || rv.s > maxVisTs) continue
    const x1 = tsToX(rv.s)
    const x2 = tsToX(rv.e)
    ctx.fillStyle = rv.sev === 'alert' ? alertBand : detBand
    ctx.fillRect(x1, 30, Math.max(2, x2 - x1), 54)
  }

  // 3. 录像覆盖淡蓝底条 + 仿 Frigate 橙黄色对称动态波形
  const recColor = dark ? 'rgba(64, 156, 255, 0.14)' : 'rgba(0, 122, 255, 0.09)'
  const motionColor = dark ? 'rgba(255, 186, 48, 0.92)' : 'rgba(245, 158, 11, 0.94)'
  const objColor = dark ? 'rgba(255, 99, 105, 0.9)' : 'rgba(239, 68, 68, 0.9)'

  for (let i = 0; i < props.segments.length; i++) {
    const seg = props.segments[i]
    const st = Number(seg.start_time || 0)
    const ed = Number(seg.end_time || st + (seg.duration || 10))
    if (ed < minVisTs || st > maxVisTs) continue
    const x1 = tsToX(st)
    const x2 = tsToX(ed)
    const w = Math.max(1.5, x2 - x1)
    ctx.fillStyle = recColor
    ctx.fillRect(x1, midY - 12, w, 24)

    if (!props.motion.length) {
      const mVal = Number(seg.motion || 0)
      const objects = Number(seg.objects || 0)
      if (mVal > 0 || objects > 0) {
        const norm = Math.min(1, Math.log10(1 + mVal) / 3.8)
        const barH = Math.max(4, Math.round(norm * 28))
        ctx.fillStyle = objects > 0 ? objColor : motionColor
        const bw = Math.max(2, Math.min(w - 0.6, 5))
        ctx.beginPath()
        ctx.roundRect(x1 + (w - bw) / 2, midY - barH / 2, bw, barH, 2)
        ctx.fill()
      }
    }
  }

  // Frigate 原生 15 秒动态脉冲波形（精准还原 Frigate 橙黄对称脉冲）
  if (props.motion.length) {
    ctx.fillStyle = motionColor
    const slotW = Math.max(2, Math.min(4.5, 15 / secPerPx * 0.72))
    for (let i = 0; i < props.motion.length; i++) {
      const item = props.motion[i]
      if (item.t + 15 < minVisTs || item.t > maxVisTs) continue
      const mVal = Number(item.m || 0)
      if (mVal <= 0.5) continue
      const x = tsToX(item.t + 7.5)
      const barH = Math.max(3, Math.round(Math.min(1, mVal / 100) * 34))
      ctx.beginPath()
      ctx.roundRect(x - slotW / 2, midY - barH / 2, slotW, barH, 1.5)
      ctx.fill()
    }
  }

  // 4. AI 检测事件圆点标记（底部事件轨）
  for (let i = 0; i < props.events.length; i++) {
    const ev = props.events[i]
    const t = Number(ev.start_time || 0)
    if (t < minVisTs || t > maxVisTs) continue
    const x = tsToX(t)
    const lbl = ev.label || ''
    ctx.fillStyle = lbl === 'person'
      ? '#ef4444'
      : ['car', 'truck', 'bus', 'motorcycle', 'bicycle'].includes(lbl)
        ? '#0a84ff'
        : '#30b958'
    ctx.beginPath()
    ctx.arc(x, 86, 3.2, 0, Math.PI * 2)
    ctx.fill()
  }

  // 4. 刻度尺与时间标签
  const { major, minor } = curZoom.value
  const firstTick = Math.floor(minVisTs / minor) * minor
  ctx.textAlign = 'center'
  ctx.textBaseline = 'top'
  ctx.font = '500 10.5px "SF Mono", ui-monospace, Menlo, Consolas, monospace'

  for (let t = firstTick; t <= maxVisTs + minor; t += minor) {
    if (t < props.dayStart - minor || t > props.dayEnd + minor) continue
    const x = Math.round(tsToX(t)) + 0.5
    const isMajor = (t - props.dayStart) % major === 0
    ctx.strokeStyle = isMajor
      ? (dark ? 'rgba(255, 255, 255, 0.36)' : 'rgba(15, 23, 42, 0.34)')
      : (dark ? 'rgba(255, 255, 255, 0.14)' : 'rgba(15, 23, 42, 0.14)')
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(x, 0)
    ctx.lineTo(x, isMajor ? 14 : 8)
    ctx.stroke()

    if (isMajor && t >= props.dayStart && t <= props.dayEnd + 60) {
      ctx.fillStyle = dark ? 'rgba(235, 239, 248, 0.68)' : 'rgba(28, 30, 38, 0.62)'
      ctx.fillText(fmtHM(t), x, 17)
    }
  }
}

function stopInertia() {
  if (inertiaRaf) {
    cancelAnimationFrame(inertiaRaf)
    inertiaRaf = 0
  }
}

function onPointerDown(e) {
  if (e.target.closest('.ts-zoom')) return
  e.preventDefault()
  stopInertia()
  e.currentTarget.setPointerCapture(e.pointerId)
  dragging.value = true
  moved = false
  dragStartX = e.clientX
  dragStartTs = props.modelValue
  curTsFloat = props.modelValue
  lastX = e.clientX
  lastT = performance.now()
  velocityPxMs = 0
  emit('dragging', true)
}

function onPointerMove(e) {
  if (!dragging.value) return
  const now = performance.now()
  const dxTotal = e.clientX - dragStartX
  if (Math.abs(dxTotal) > 3) moved = true
  const dt = Math.max(1, now - lastT)
  const instVel = (e.clientX - lastX) / dt
  velocityPxMs = velocityPxMs * 0.55 + instVel * 0.45
  lastX = e.clientX
  lastT = now
  // 向左划动（dx < 0）时间前进，向右划动（dx > 0）时间后退（自然卷尺手感）
  curTsFloat = clampTs(dragStartTs - dxTotal * curZoom.value.secPerPx)
  emit('update:modelValue', curTsFloat)
  emit('scrub', curTsFloat)
}

function onPointerUp(e) {
  if (!dragging.value) return
  dragging.value = false
  // 若是点击（未拖动），直接跳到点击位置对应时间
  if (!moved && wrapEl.value) {
    emit('dragging', false)
    const rect = wrapEl.value.getBoundingClientRect()
    const offsetPx = e.clientX - (rect.left + rect.width / 2)
    const targetTs = clampTs(props.modelValue + offsetPx * curZoom.value.secPerPx)
    emit('update:modelValue', targetTs)
    emit('scrub', targetTs)
    emit('seek', targetTs)
    return
  }

  // 快速轻扫惯性滑行（仿 Frigate 手机端丝滑惯性，停稳后再加载高清段）
  const age = performance.now() - lastT
  if (age < 90 && Math.abs(velocityPxMs) > 0.18) {
    let vel = Math.max(-3.5, Math.min(3.5, velocityPxMs))
    let prevT = performance.now()
    curTsFloat = props.modelValue
    const step = (now) => {
      const dt = Math.min(32, Math.max(4, now - prevT))
      prevT = now
      const next = clampTs(curTsFloat - vel * dt * curZoom.value.secPerPx)
      const hitEdge = next === props.dayStart || next === props.dayEnd
      curTsFloat = next
      emit('update:modelValue', next)
      emit('scrub', next)
      vel *= Math.pow(0.92, dt / 16)
      if (!hitEdge && Math.abs(vel) > 0.03) {
        inertiaRaf = requestAnimationFrame(step)
      } else {
        inertiaRaf = 0
        emit('dragging', false)
        emit('seek', next)
      }
    }
    inertiaRaf = requestAnimationFrame(step)
    return
  }

  emit('dragging', false)
  emit('seek', props.modelValue)
}

function onWheel(e) {
  e.preventDefault()
  if (e.ctrlKey) {
    zoom(e.deltaY < 0 ? 1 : -1)
    return
  }
  const deltaPx = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY
  const nextTs = clampTs(props.modelValue + deltaPx * 0.45 * curZoom.value.secPerPx)
  emit('dragging', true)
  emit('update:modelValue', nextTs)
  emit('scrub', nextTs)
  clearTimeout(wheelTimer)
  wheelTimer = setTimeout(() => {
    emit('dragging', false)
    emit('seek', nextTs)
  }, 260)
}

function zoom(delta) {
  const nxt = Math.max(0, Math.min(ZOOMS.length - 1, zoomIdx.value + delta))
  zoomIdx.value = nxt
}

function updateSize() {
  if (!wrapEl.value) return
  width = wrapEl.value.clientWidth || 600
  draw()
}

onMounted(() => {
  updateSize()
  if (typeof ResizeObserver !== 'undefined' && wrapEl.value) {
    resizeObs = new ResizeObserver(updateSize)
    resizeObs.observe(wrapEl.value)
  }
})

onBeforeUnmount(() => {
  stopInertia()
  clearTimeout(wheelTimer)
  if (resizeObs) resizeObs.disconnect()
})

watch(() => [props.modelValue, props.dayStart, props.dayEnd, props.segments, props.events, props.motion, props.reviews, zoomIdx.value], draw)
</script>

<template>
  <div ref="wrapEl" class="ts-wrap" :class="{ dragging }"
    @pointerdown="onPointerDown" @pointermove="onPointerMove" @pointerup="onPointerUp" @pointercancel="onPointerUp"
    @wheel="onWheel">
    <canvas ref="canvasEl" class="ts-canvas" />

    <!-- 中央红色指针与悬浮时间胶囊（仿 Frigate 回放时间尺） -->
    <div class="ts-needle">
      <span class="ts-pill mono">{{ fmtClock(modelValue) }}</span>
      <span class="ts-line"></span>
    </div>

    <!-- 缩放按钮 -->
    <div class="ts-zoom">
      <button type="button" title="放大时间轴（更精细）" :disabled="zoomIdx >= ZOOMS.length - 1" @click.stop="zoom(1)">+</button>
      <span class="ts-ztag mono">{{ curZoom.label }}</span>
      <button type="button" title="缩小时间轴（看更长时段）" :disabled="zoomIdx <= 0" @click.stop="zoom(-1)">−</button>
    </div>

    <div class="ts-hint small">左右拖动或滚轮划动时间轴即可定位回放</div>
  </div>
</template>

<style scoped>
.ts-wrap {
  position: relative;
  width: 100%;
  height: 112px;
  border-radius: 16px;
  overflow: hidden;
  background: var(--lg-field-fill);
  border: 1px solid var(--border-subtle);
  cursor: grab;
  user-select: none;
  touch-action: none;
}
.ts-wrap.dragging { cursor: grabbing; }
.ts-canvas { width: 100%; height: 104px; display: block; }

.ts-needle {
  position: absolute; top: 0; bottom: 0; left: 50%;
  transform: translateX(-50%);
  display: flex; flex-direction: column; align-items: center;
  pointer-events: none; z-index: 3;
}
.ts-pill {
  margin-top: 2px;
  padding: 2px 10px;
  border-radius: 999px;
  background: #ef4444;
  color: #fff;
  font-size: 11.5px;
  font-weight: 600;
  box-shadow: 0 3px 10px rgba(239, 68, 68, 0.36);
  white-space: nowrap;
}
.ts-line {
  width: 2px;
  flex: 1;
  background: linear-gradient(180deg, #ef4444 0%, rgba(239, 68, 68, 0.55) 100%);
}

.ts-zoom {
  position: absolute; right: 8px; bottom: 8px; z-index: 4;
  display: inline-flex; align-items: center; gap: 3px;
  padding: 3px; border-radius: 999px;
  background: var(--panel-solid);
  border: 1px solid var(--border);
  box-shadow: 0 4px 14px -4px rgba(var(--lg-shadow-color), 0.22);
  backdrop-filter: blur(12px);
}
.ts-zoom button {
  width: 24px; height: 24px; border-radius: 50%; border: none;
  background: transparent; color: var(--text); font-size: 15px; font-weight: 600;
  cursor: pointer; display: flex; align-items: center; justify-content: center;
}
.ts-zoom button:hover:not(:disabled) { background: var(--lg-field-fill); }
.ts-zoom button:disabled { opacity: 0.35; cursor: not-allowed; }
.ts-ztag { font-size: 10.5px; color: var(--text2); padding: 0 3px; }

.ts-hint {
  position: absolute; left: 10px; bottom: 6px; z-index: 2;
  font-size: 10.5px; color: var(--muted); pointer-events: none;
}
</style>
