<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import CamImage from '../components/CamImage.vue'
import LivePlayer from '../components/LivePlayer.vue'
import Icon from '../components/Icon.vue'
import Modal from '../components/Modal.vue'
import { api } from '../api'
import { fmtAgo, fmtTime, LABEL_ZH } from '../utils'

const router = useRouter()
const frigates = ref([])
const loading = ref(true)
const cols = ref(2)
const mjpegAll = ref(false)
const hideOffline = ref(false)
const activeCam = ref(null) // { deviceId, name, online }
const activeEvent = ref(null)
const nowSec = ref(Math.floor(Date.now() / 1000))
let pollTimer
let clockTimer

async function load() {
  try {
    const ov = await api('/overview', { silent: true })
    const fdevs = (ov.devices || []).filter((d) => d.type === 'frigate' && d.enabled)
    const states = await Promise.all(
      fdevs.map((d) => api(`/devices/${d.id}/state`, { silent: true }).catch(() => d)),
    )
    frigates.value = states
  } finally {
    loading.value = false
  }
}

const allEvents = computed(() => {
  const arr = []
  for (const f of frigates.value) {
    for (const e of f.data?.events || []) {
      arr.push({ ...e, deviceId: f.id, deviceName: f.name })
    }
  }
  arr.sort((a, b) => (b.start_time || 0) - (a.start_time || 0))
  return arr
})

// 每个摄像头最近 90 秒内或进行中的识别事件（用于红框与左上角人形/车辆角标）
const hotByCam = computed(() => {
  const map = {}
  const now = nowSec.value
  for (const e of allEvents.value) {
    const key = `${e.deviceId}:${e.camera}`
    if (map[key]) continue
    const isOngoing = !e.end_time
    const isRecent = e.start_time && now - e.start_time <= 90
    if (isOngoing || isRecent) map[key] = e
  }
  return map
})

const cameras = computed(() => {
  const arr = []
  for (const f of frigates.value) {
    for (const c of f.data?.cameras || []) {
      if (hideOffline.value && !c.online) continue
      const key = `${f.id}:${c.name}`
      arr.push({
        ...c,
        key,
        deviceId: f.id,
        deviceName: f.name,
        hot: hotByCam.value[key] || null,
      })
    }
  }
  // 有实时目标检测的排在前面，在线的排在离线前面
  arr.sort((a, b) => Number(!!b.hot) - Number(!!a.hot) || Number(!!b.online) - Number(!!a.online))
  return arr
})

const onlineCount = computed(() => cameras.value.filter((c) => c.online).length)

const activeCamEvents = computed(() => {
  if (!activeCam.value) return []
  return allEvents.value
    .filter((e) => e.deviceId === activeCam.value.deviceId && e.camera === activeCam.value.name)
    .slice(0, 8)
})

function labelIcon(label) {
  if (label === 'person') return 'walk'
  if (['car', 'truck', 'bus', 'motorcycle', 'bicycle'].includes(label)) return 'car'
  if (['cat', 'dog', 'bird'].includes(label)) return 'paw'
  return 'alert'
}

function shortAgo(ts) {
  if (!ts) return ''
  const s = Math.max(0, Math.floor(nowSec.value - ts))
  if (s < 15) return '刚才'
  if (s < 60) return `${s}秒前`
  if (s < 3600) return `${Math.floor(s / 60)}分钟前`
  if (s < 86400) return `${Math.floor(s / 3600)}小时前`
  return `${Math.floor(s / 86400)}天前`
}

onMounted(() => {
  load()
  pollTimer = setInterval(() => { if (!document.hidden) load() }, 6000)
  clockTimer = setInterval(() => { nowSec.value = Math.floor(Date.now() / 1000) }, 2000)
})
onBeforeUnmount(() => {
  clearInterval(pollTimer)
  clearInterval(clockTimer)
})
</script>

<template>
  <div class="mon-page">
    <div v-if="loading" class="empty">加载监控画面中…</div>

    <div v-else-if="!frigates.length" class="card empty" style="max-width: 560px; margin: 40px auto; padding: 52px 20px">
      <Icon name="camera" :size="36" class="muted" />
      <div style="font-size: 16px; color: var(--text); margin: 12px 0 6px">尚未添加 Frigate 监控设备</div>
      <div class="small muted mb">添加 Frigate 后即可在此实时预览多路摄像头画面与 AI 识别动态</div>
      <button class="btn btn-primary" @click="router.push('/devices?add=1')"><Icon name="plus" :size="15" /> 添加 Frigate</button>
    </div>

    <template v-else>
      <!-- 顶部最近事件横向缩略图条（仿 Frigate 移动端顶部动态条） -->
      <div v-if="allEvents.length" class="ev-strip">
        <div v-for="e in allEvents.slice(0, 16)" :key="e.id" class="ev-tile" @click="activeEvent = e">
          <img :src="`/api/frigate/${e.deviceId}/event/${e.id}/thumbnail.jpg`" loading="lazy" alt="" />
          <div class="ev-top">
            <span class="ev-chip"><Icon :name="labelIcon(e.label)" :size="11" /> {{ LABEL_ZH[e.label] || e.label }}</span>
          </div>
          <div class="ev-time">{{ shortAgo(e.start_time) }}</div>
        </div>
      </div>

      <!-- 精简工具条 -->
      <div class="toolbar">
        <div class="row" style="gap: 8px">
          <span class="pill ok"><span class="dot ok"></span>{{ onlineCount }}/{{ cameras.length }} 在线</span>
          <span v-if="cameras.some((c) => c.hot)" class="pill crit">检测到目标</span>
        </div>
        <div class="spacer"></div>
        <label class="row small text2" style="cursor: pointer; gap: 6px">
          <label class="switch"><input type="checkbox" v-model="hideOffline" /><span></span></label>
          <span>隐藏离线</span>
        </label>
        <label class="row small text2" style="cursor: pointer; gap: 6px" title="多路同时开启 MJPEG 流可能受浏览器并发限制，建议点击单个画面看高清直播">
          <label class="switch"><input type="checkbox" v-model="mjpegAll" /><span></span></label>
          <span>全部实时流</span>
        </label>
        <div class="row hide-sm" style="gap: 4px">
          <button v-for="n in [1, 2, 3]" :key="n" class="btn btn-sm" :class="{ 'btn-primary': cols === n }"
            @click="cols = n">{{ n }}列</button>
        </div>
      </div>

      <!-- 实时监控画面墙 -->
      <div class="cam-wall" :style="{ '--cols': cols }">
        <div v-for="c in cameras" :key="c.key" class="feed" :class="{ hot: !!c.hot, offline: !c.online }"
          @click="activeCam = c">
          <CamImage :device-id="c.deviceId" :camera="c.name" :online="c.online" :live="mjpegAll && c.online"
            :interval="1500" :h="480" />

          <!-- 检测到目标时的左上角半透明圆形图标 + 右上角红点 -->
          <div v-if="c.hot" class="detect-badge" :title="`${LABEL_ZH[c.hot.label] || c.hot.label} (${shortAgo(c.hot.start_time)})`">
            <Icon :name="labelIcon(c.hot.label)" :size="18" />
          </div>
          <div v-if="c.hot" class="rec-dot"></div>

          <!-- 右下角帧率提示 -->
          <div class="fps-chip mono">{{ c.online ? `${c.camera_fps} fps` : '离线' }}</div>
        </div>
      </div>
    </template>

    <!-- 全屏高清实时流与语音对讲弹窗 -->
    <Modal v-if="activeCam" :title="`实时直播与对讲 · ${activeCam.name}`" width="940px" @close="activeCam = null">
      <LivePlayer :device-id="activeCam.deviceId" :camera="activeCam.name" :stream="activeCam.stream || activeCam.name"
        :streams="activeCam.streams || []" :online="activeCam.online" />
      <div v-if="activeCamEvents.length" class="mt">
        <div class="small text2 mb">该摄像头近期识别事件</div>
        <div class="ev-strip" style="padding: 0">
          <div v-for="e in activeCamEvents" :key="e.id" class="ev-tile sm" @click="activeEvent = e">
            <img :src="`/api/frigate/${e.deviceId}/event/${e.id}/thumbnail.jpg`" loading="lazy" alt="" />
            <div class="ev-top"><span class="ev-chip">{{ LABEL_ZH[e.label] || e.label }}</span></div>
            <div class="ev-time">{{ shortAgo(e.start_time) }}</div>
          </div>
        </div>
      </div>
    </Modal>

    <!-- 事件录像 / 高清快照弹窗 -->
    <Modal v-if="activeEvent" :title="`${activeEvent.camera} · ${LABEL_ZH[activeEvent.label] || activeEvent.label}`"
      width="820px" @close="activeEvent = null">
      <div class="small text2 mb">
        时间：{{ fmtTime(activeEvent.start_time) }}
        <template v-if="activeEvent.score"> · 置信度 {{ Math.round(activeEvent.score * 100) }}%</template>
      </div>
      <video v-if="activeEvent.has_clip" controls autoplay playsinline
        style="width: 100%; border-radius: 12px; background: #000"
        :src="`/api/frigate/${activeEvent.deviceId}/event/${activeEvent.id}/clip.mp4`" />
      <img v-else-if="activeEvent.has_snapshot" style="width: 100%; border-radius: 12px"
        :src="`/api/frigate/${activeEvent.deviceId}/event/${activeEvent.id}/snapshot.jpg`" alt="" />
      <img v-else style="width: 100%; border-radius: 12px"
        :src="`/api/frigate/${activeEvent.deviceId}/event/${activeEvent.id}/thumbnail.jpg`" alt="" />
    </Modal>
  </div>
</template>

<style scoped>
.mon-page { max-width: 1280px; margin: 0 auto; padding: 12px 14px 90px; }

/* 顶部横向事件缩略图条 */
.ev-strip {
  display: flex; gap: 8px; overflow-x: auto; padding-bottom: 8px; margin-bottom: 10px;
  scrollbar-width: none;
}
.ev-strip::-webkit-scrollbar { display: none; }
.ev-tile {
  position: relative; flex: 0 0 156px; height: 88px; border-radius: 11px; overflow: hidden;
  background: #060b14; cursor: pointer; border: 1px solid rgba(148, 163, 184, 0.16);
  transition: transform 0.14s, border-color 0.14s;
}
.ev-tile.sm { flex-basis: 128px; height: 74px; }
.ev-tile:hover { transform: translateY(-1px); border-color: var(--primary); }
.ev-tile img { width: 100%; height: 100%; object-fit: cover; display: block; }
.ev-tile::after {
  content: ''; position: absolute; inset: 0;
  background: linear-gradient(180deg, rgba(0, 0, 0, 0.18) 0%, transparent 45%, rgba(0, 0, 0, 0.72) 100%);
  pointer-events: none;
}
.ev-top { position: absolute; top: 6px; left: 6px; z-index: 2; }
.ev-chip {
  display: inline-flex; align-items: center; gap: 3px; padding: 2px 7px; border-radius: 999px;
  font-size: 11px; color: #fff; background: rgba(15, 23, 42, 0.68); backdrop-filter: blur(6px);
}
.ev-time {
  position: absolute; left: 8px; bottom: 5px; z-index: 2;
  font-size: 13px; font-weight: 600; color: #fff; text-shadow: 0 1px 4px rgba(0, 0, 0, 0.8);
}

/* 控制条 */
.toolbar {
  display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 10px;
}

/* 实时画面墙 */
.cam-wall {
  display: grid; gap: 10px;
  grid-template-columns: repeat(var(--cols, 2), minmax(0, 1fr));
}
.feed {
  position: relative; border-radius: 14px; overflow: hidden; cursor: pointer;
  border: 2px solid rgba(148, 163, 184, 0.14); background: #050a12;
  transition: transform 0.15s, border-color 0.2s, box-shadow 0.2s;
}
.feed:hover { border-color: rgba(56, 189, 248, 0.5); }
.feed.hot {
  border: 2.5px solid #dc2626;
  box-shadow: 0 0 0 1px rgba(220, 38, 38, 0.35), 0 8px 24px rgba(220, 38, 38, 0.24);
}
.feed.offline { opacity: 0.6; }
.feed :deep(.cam) { border-radius: 0; }

/* 左上角圆形目标检测角标 */
.detect-badge {
  position: absolute; top: 10px; left: 10px; z-index: 4;
  width: 36px; height: 36px; border-radius: 50%;
  background: rgba(100, 116, 139, 0.72); backdrop-filter: blur(8px);
  color: #fff; display: flex; align-items: center; justify-content: center;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.35);
}
/* 右上角红点 */
.rec-dot {
  position: absolute; top: 13px; right: 13px; z-index: 4;
  width: 10px; height: 10px; border-radius: 50%; background: #ef4444;
  box-shadow: 0 0 0 3px rgba(239, 68, 68, 0.35);
  animation: pulse 1.4s ease-in-out infinite;
}
@keyframes pulse {
  0%, 100% { transform: scale(1); opacity: 1; }
  50% { transform: scale(1.2); opacity: 0.65; }
}
.fps-chip {
  position: absolute; right: 8px; bottom: 8px; z-index: 3;
  font-size: 11px; padding: 2px 7px; border-radius: 6px;
  background: rgba(2, 6, 23, 0.62); color: rgba(226, 232, 240, 0.85);
}

@media (max-width: 720px) {
  .mon-page { padding: 8px 8px 92px; }
  .cam-wall { grid-template-columns: 1fr !important; gap: 10px; }
  .hide-sm { display: none; }
}
</style>
