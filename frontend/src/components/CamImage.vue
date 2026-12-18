<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Icon from './Icon.vue'

const props = defineProps({
  deviceId: [Number, String], camera: String, interval: { type: Number, default: 3000 },
  h: { type: Number, default: 360 }, live: Boolean, online: { type: Boolean, default: true },
})
const src = ref('')
const err = ref(false)
let failCount = 0
let timer

function base() {
  return `/api/frigate/${props.deviceId}/camera/${encodeURIComponent(props.camera)}`
}

function load() {
  if (props.live) return
  const url = `${base()}/latest.jpg?h=${props.h}&t=${Date.now()}`
  const img = new Image()
  img.onload = () => { src.value = url; err.value = false; failCount = 0 }
  img.onerror = () => {
    failCount += 1
    if (!src.value && failCount >= 2) err.value = true
    else if (failCount >= 5) err.value = true
  }
  img.src = url
}

function setup() {
  clearInterval(timer)
  failCount = 0
  err.value = false
  if (props.live) {
    src.value = `${base()}/stream?h=${Math.max(props.h, 480)}&fps=8&t=${Date.now()}`
  } else {
    load()
    timer = setInterval(() => { if (!document.hidden) load() }, props.interval)
  }
}

onMounted(setup)
onBeforeUnmount(() => { clearInterval(timer); src.value = '' })
watch(() => [props.live, props.camera, props.deviceId], setup)
</script>

<template>
  <div class="cam">
    <img v-if="src && !err" :src="src" alt="" @error="err = true" />
    <div v-else class="cam-empty"><Icon name="camera" :size="28" /><span class="small">{{ err ? '画面加载失败' : '加载中…' }}</span></div>
    <div class="cam-label"><span class="dot" :class="online ? 'ok' : 'crit'"></span>{{ camera }}<span v-if="live" class="tag crit" style="height:18px;margin-left:6px">LIVE</span></div>
  </div>
</template>

<style scoped>
.cam { position: relative; aspect-ratio: 16 / 9; background: #020617; border-radius: 10px; overflow: hidden; }
.cam img { width: 100%; height: 100%; object-fit: cover; display: block; }
.cam-empty { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; color: var(--muted); }
.cam-label { position: absolute; left: 8px; bottom: 8px; display: flex; align-items: center; gap: 6px; font-size: 12px; padding: 2px 8px; border-radius: 6px; background: rgba(2, 6, 23, 0.65); }
</style>
