<script setup>
import { computed } from 'vue'
import Ring from '../Ring.vue'
import PBar from '../PBar.vue'
import Icon from '../Icon.vue'
import { fmtBytes, fmtRate, fmtUptime } from '../../utils'

const props = defineProps({ dev: Object })
const m = computed(() => props.dev.metrics)
const s = computed(() => props.dev.summary || {})
const smartBad = computed(() => (s.value.smart || []).filter((d) => d.passed === false).length)
</script>

<template>
  <div>
    <div class="grid grid-3" style="gap: 8px">
      <Ring :value="m.cpu" label="CPU" :sub="s.cpu_count ? s.cpu_count + ' 核' : ''" />
      <Ring :value="m.mem" label="内存" :sub="s.mem_total ? fmtBytes(s.mem_used, 1) + ' / ' + fmtBytes(s.mem_total, 0) : ''" />
      <Ring :value="m.temp_cpu" label="CPU 温度" unit="°" :warn="65" :crit="80" :sub="m.temp_disk_max != null ? '硬盘 ' + m.temp_disk_max + '°' : ''" />
    </div>
    <div class="row mt" style="gap: 18px">
      <div class="stat"><span class="label"><Icon name="down" :size="12" /> 下行</span><span class="value" style="font-size:16px">{{ fmtRate(m.net_rx) }}</span></div>
      <div class="stat"><span class="label"><Icon name="up" :size="12" /> 上行</span><span class="value" style="font-size:16px">{{ fmtRate(m.net_tx) }}</span></div>
      <div class="stat"><span class="label">负载</span><span class="value" style="font-size:16px">{{ s.load?.[0]?.toFixed(2) ?? '-' }}</span></div>
      <div class="stat"><span class="label">运行</span><span class="value" style="font-size:16px">{{ fmtUptime(s.uptime) }}</span></div>
    </div>
    <div class="col mt" style="gap: 10px">
      <PBar v-for="f in (s.filesystems || []).slice(0, 4)" :key="f.device" :pct="f.pct" :label="f.mount"
        :right="`${fmtBytes(f.used, 1)} / ${fmtBytes(f.total, 1)}`" />
    </div>
    <div v-if="smartBad" class="banner crit" style="margin: 12px 0 0">⚠️ {{ smartBad }} 块硬盘 SMART 检测异常</div>
  </div>
</template>
