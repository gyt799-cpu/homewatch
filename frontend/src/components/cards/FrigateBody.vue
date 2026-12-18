<script setup>
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import CamImage from '../CamImage.vue'
import { fmtTime, LABEL_ZH } from '../../utils'

const props = defineProps({ dev: Object })
const router = useRouter()
const s = computed(() => props.dev.summary || {})
const m = computed(() => props.dev.metrics)
const cams = computed(() => (s.value.cameras || []).slice(0, 4))
</script>

<template>
  <div>
    <div class="row small text2 mb" style="gap: 14px">
      <span>摄像头 <b class="c-ok">{{ m.cameras_online ?? 0 }}</b>/{{ m.cameras_total ?? 0 }}</span>
      <span>检测 {{ m.detection_fps ?? '-' }} fps</span>
      <span>推理 {{ m.inference_ms ?? '-' }} ms</span>
      <span>近1h事件 {{ m.events_1h ?? 0 }}</span>
    </div>
    <div class="grid" :class="cams.length > 1 ? 'grid-2' : ''" style="gap: 8px">
      <CamImage v-for="c in cams" :key="c.name" :device-id="dev.id" :camera="c.name" :online="c.online" :interval="5000" :h="270" />
    </div>
    <div v-if="s.events?.length" class="events mt">
      <div v-for="e in s.events.slice(0, 6)" :key="e.id" class="ev" :title="`${e.camera} ${fmtTime(e.start_time)}`"
        @click="router.push(`/device/${dev.id}?tab=events`)">
        <img :src="`/api/frigate/${dev.id}/event/${e.id}/thumbnail.jpg`" loading="lazy" alt="" />
        <span>{{ LABEL_ZH[e.label] || e.label }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.events { display: grid; grid-template-columns: repeat(6, 1fr); gap: 6px; }
.ev { position: relative; aspect-ratio: 1; border-radius: 8px; overflow: hidden; background: #020617; cursor: pointer; }
.ev img { width: 100%; height: 100%; object-fit: cover; }
.ev span { position: absolute; left: 0; right: 0; bottom: 0; font-size: 11px; text-align: center; background: rgba(2, 6, 23, 0.7); }
</style>
