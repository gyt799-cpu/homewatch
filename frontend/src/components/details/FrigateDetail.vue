<script setup>
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import CamImage from '../CamImage.vue'
import LivePlayer from '../LivePlayer.vue'
import PBar from '../PBar.vue'
import Modal from '../Modal.vue'
import HistoryCharts from '../HistoryCharts.vue'
import { fmtBytes, fmtTime, fmtUptime, LABEL_ZH } from '../../utils'

const props = defineProps({ dev: Object })
const route = useRoute()
const tab = ref(route.query.tab === 'events' ? 'events' : 'live')
const liveMode = ref(false)
const fullCam = ref(null)
const camFilter = ref('all')
const labelFilter = ref('all')
const activeEvent = ref(null)

const m = computed(() => props.dev.metrics || {})
const d = computed(() => props.dev.data || {})
const cameras = computed(() => d.value.cameras || [])
const events = computed(() => d.value.events || [])

const labels = computed(() => [...new Set(events.value.map((e) => e.label).filter(Boolean))])
const filteredEvents = computed(() => events.value.filter((e) => {
  if (camFilter.value !== 'all' && e.camera !== camFilter.value) return false
  if (labelFilter.value !== 'all' && e.label !== labelFilter.value) return false
  return true
}))

const charts = [
  {
    title: '检测帧率与推理耗时', unit: '',
    lines: [{ key: 'detection_fps', name: '检测 FPS', color: '#38bdf8' }, { key: 'inference_ms', name: '推理 ms', color: '#fbbf24' }],
  },
  {
    title: '在线摄像头与近1小时事件', unit: '',
    lines: [{ key: 'cameras_online', name: '在线摄像头', color: '#34d399' }, { key: 'events_1h', name: '近1h事件', color: '#f87171' }],
  },
]
</script>

<template>
  <div>
    <div class="tabs">
      <button :class="{ active: tab === 'live' }" @click="tab = 'live'">实时画面 ({{ cameras.length }})</button>
      <button :class="{ active: tab === 'events' }" @click="tab = 'events'">识别事件 ({{ events.length }})</button>
      <button :class="{ active: tab === 'system' }" @click="tab = 'system'">NVR 性能与历史</button>
    </div>

    <!-- 实时画面 -->
    <div v-if="tab === 'live'">
      <div class="row mb">
        <div class="small text2">
          在线 <b class="c-ok">{{ m.cameras_online ?? 0 }}</b> / {{ m.cameras_total ?? 0 }} ·
          检测 {{ m.detection_fps ?? '-' }} fps · 推理 {{ m.inference_ms ?? '-' }} ms
        </div>
        <div class="spacer"></div>
        <label class="row small" style="cursor: pointer">
          <label class="switch"><input type="checkbox" v-model="liveMode" /><span></span></label>
          <span>实时 MJPEG 流（更流畅，更占带宽）</span>
        </label>
      </div>
      <div v-if="!cameras.length" class="card empty">未检测到摄像头</div>
      <div v-else class="grid grid-2">
        <div v-for="c in cameras" :key="c.name" class="card" style="padding: 10px">
          <div style="cursor: pointer" @click="fullCam = c">
            <CamImage :device-id="dev.id" :camera="c.name" :online="c.online" :live="liveMode" :interval="2500" :h="480" />
          </div>
          <div class="row small muted" style="margin-top: 8px; padding: 0 4px">
            <span>采集 {{ c.camera_fps }} fps</span>
            <span>处理 {{ c.process_fps }} fps</span>
            <span>检测 {{ c.detection_fps }} fps</span>
            <span class="spacer"></span>
            <a href="javascript:;" @click="fullCam = c">放大实时看</a>
          </div>
        </div>
      </div>
    </div>

    <!-- 识别事件 -->
    <div v-if="tab === 'events'">
      <div class="row mb wrap">
        <select v-model="camFilter" class="select" style="width: 160px; height: 32px">
          <option value="all">全部摄像头</option>
          <option v-for="c in cameras" :key="c.name" :value="c.name">{{ c.name }}</option>
        </select>
        <select v-model="labelFilter" class="select" style="width: 140px; height: 32px">
          <option value="all">全部目标</option>
          <option v-for="l in labels" :key="l" :value="l">{{ LABEL_ZH[l] || l }}</option>
        </select>
        <span class="small muted">共 {{ filteredEvents.length }} 条</span>
      </div>
      <div v-if="!filteredEvents.length" class="card empty">暂无识别事件</div>
      <div v-else class="ev-grid">
        <div v-for="e in filteredEvents" :key="e.id" class="card ev-card" @click="activeEvent = e">
          <div class="ev-thumb">
            <img :src="`/api/frigate/${dev.id}/event/${e.id}/thumbnail.jpg`" loading="lazy" alt="" />
            <span class="tag info ev-badge">{{ LABEL_ZH[e.label] || e.label }}
              <template v-if="e.score"> {{ Math.round(e.score * 100) }}%</template>
            </span>
          </div>
          <div style="padding: 10px">
            <div class="row"><b class="ellipsis">{{ e.camera }}</b><span class="spacer"></span>
              <span v-if="e.has_clip" class="tag ok" style="height: 18px">录像</span></div>
            <div class="small muted">{{ fmtTime(e.start_time) }}</div>
          </div>
        </div>
      </div>
    </div>

    <!-- 系统状态 -->
    <div v-if="tab === 'system'">
      <div class="grid grid-2">
        <div class="card">
          <div class="card-title">服务信息与检测器</div>
          <div class="kv mb">
            <span>Frigate 版本</span><span class="mono">{{ d.version || '-' }}</span>
            <span>运行时间</span><span>{{ fmtUptime(d.uptime) }}</span>
            <span>检测总帧率</span><span class="mono">{{ m.detection_fps ?? '-' }} fps</span>
          </div>
          <div v-if="d.detectors?.length" class="col" style="gap: 6px">
            <div v-for="dt in d.detectors" :key="dt.name" class="row small">
              <span>检测器 <b>{{ dt.name }}</b></span><span class="spacer"></span>
              <span class="mono">{{ dt.inference_speed }} ms</span>
            </div>
          </div>
        </div>
        <div class="card">
          <div class="card-title">存储占用</div>
          <div v-if="!d.storage?.length" class="empty">无存储信息</div>
          <div v-else class="col" style="gap: 12px">
            <PBar v-for="s in d.storage" :key="s.path" :pct="s.pct" :label="s.path"
              :right="`${fmtBytes(s.used_mb * 1048576, 1)} / ${fmtBytes(s.total_mb * 1048576, 1)}`" />
          </div>
        </div>
      </div>
      <HistoryCharts :device-id="dev.id" :charts="charts" />
    </div>

    <!-- 放大直播与语音对讲弹窗 -->
    <Modal v-if="fullCam" :title="`实时画面与对讲 · ${fullCam.name}`" width="880px" @close="fullCam = null">
      <LivePlayer :device-id="dev.id" :camera="fullCam.name" :stream="fullCam.stream || fullCam.name"
        :streams="fullCam.streams || []" :online="fullCam.online" />
    </Modal>

    <!-- 事件详情弹窗 -->
    <Modal v-if="activeEvent" :title="`${activeEvent.camera} · ${LABEL_ZH[activeEvent.label] || activeEvent.label}`"
      width="780px" @close="activeEvent = null">
      <div class="small text2 mb">
        时间：{{ fmtTime(activeEvent.start_time) }}
        <template v-if="activeEvent.score"> · 置信度：{{ Math.round(activeEvent.score * 100) }}%</template>
        <template v-if="activeEvent.zones?.length"> · 区域：{{ activeEvent.zones.join(', ') }}</template>
      </div>
      <video v-if="activeEvent.has_clip" controls autoplay style="width: 100%; border-radius: 10px; background: #000"
        :src="`/api/frigate/${dev.id}/event/${activeEvent.id}/clip.mp4`" />
      <img v-else-if="activeEvent.has_snapshot" style="width: 100%; border-radius: 10px"
        :src="`/api/frigate/${dev.id}/event/${activeEvent.id}/snapshot.jpg`" alt="" />
      <img v-else style="width: 100%; border-radius: 10px"
        :src="`/api/frigate/${dev.id}/event/${activeEvent.id}/thumbnail.jpg`" alt="" />
    </Modal>
  </div>
</template>

<style scoped>
.ev-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 12px; }
.ev-card { padding: 0; overflow: hidden; cursor: pointer; transition: transform 0.15s; }
.ev-card:hover { transform: translateY(-2px); border-color: var(--primary); }
.ev-thumb { position: relative; aspect-ratio: 16 / 10; background: #020617; }
.ev-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
.ev-badge { position: absolute; top: 8px; left: 8px; backdrop-filter: blur(6px); }
</style>
