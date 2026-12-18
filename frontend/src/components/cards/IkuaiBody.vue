<script setup>
import { computed } from 'vue'
import Ring from '../Ring.vue'
import Icon from '../Icon.vue'
import { fmtBits, fmtUptime } from '../../utils'

const props = defineProps({ dev: Object })
const m = computed(() => props.dev.metrics)
const s = computed(() => props.dev.summary || {})
</script>

<template>
  <div>
    <div class="grid grid-3" style="gap: 8px">
      <Ring :value="m.cpu" label="CPU" />
      <Ring :value="m.mem" label="内存" />
      <Ring :value="m.temp_cpu" label="温度" unit="°" :warn="65" :crit="80" />
    </div>
    <div class="grid grid-2 mt" style="gap: 10px">
      <div class="speed down"><Icon name="down" :size="14" /> <span>{{ fmtBits(m.net_rx) }}</span></div>
      <div class="speed up"><Icon name="up" :size="14" /> <span>{{ fmtBits(m.net_tx) }}</span></div>
    </div>
    <div class="row mt" style="gap: 18px">
      <div class="stat"><span class="label">在线终端</span><span class="value" style="font-size:16px">{{ m.online_users ?? '-' }}</span></div>
      <div class="stat"><span class="label">连接数</span><span class="value" style="font-size:16px">{{ m.conn ?? '-' }}</span></div>
      <div class="stat"><span class="label">运行</span><span class="value" style="font-size:16px">{{ fmtUptime(s.uptime) }}</span></div>
    </div>
    <div class="col mt" style="gap: 6px">
      <div v-for="w in s.wans || []" :key="w.interface" class="row small">
        <span class="dot" :class="w.ok ? 'ok' : 'crit'"></span>
        <b>{{ w.interface }}</b><span class="muted ellipsis">{{ w.comment }}</span>
        <span class="mono text2">{{ w.ip_addr }}</span>
        <span class="spacer"></span>
        <span class="mono muted">↓{{ fmtBits(w.download) }} ↑{{ fmtBits(w.upload) }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.speed { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border-radius: 10px; font-size: 18px; font-weight: 600; font-variant-numeric: tabular-nums; }
.speed.down { background: rgba(56, 189, 248, 0.1); color: #7dd3fc; }
.speed.up { background: rgba(167, 139, 250, 0.1); color: #c4b5fd; }
</style>
