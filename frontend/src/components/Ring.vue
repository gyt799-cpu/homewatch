<script setup>
import { computed } from 'vue'
import { level } from '../utils'
const props = defineProps({
  value: Number, label: String, sub: String, size: { type: Number, default: 92 },
  warn: { type: Number, default: 70 }, crit: { type: Number, default: 90 }, unit: { type: String, default: '%' },
  max: { type: Number, default: 100 },
})
const r = 40
const C = 2 * Math.PI * r
const pct = computed(() => (props.value == null ? 0 : Math.max(0, Math.min(1, props.value / props.max))))
const lv = computed(() => level(props.value == null ? null : (props.value / props.max) * 100, props.warn, props.crit))
const color = computed(() => ({ ok: 'var(--ok)', warn: 'var(--warn)', crit: 'var(--crit)', muted: 'var(--muted)' })[lv.value])
const text = computed(() => (props.value == null ? '-' : Math.round(props.value)))
</script>

<template>
  <div class="ring" :style="{ width: size + 'px' }">
    <svg :width="size" :height="size" viewBox="0 0 100 100">
      <circle cx="50" cy="50" :r="r" fill="none" stroke="rgba(148,163,184,.15)" stroke-width="8" />
      <circle cx="50" cy="50" :r="r" fill="none" :stroke="color" stroke-width="8" stroke-linecap="round"
        :stroke-dasharray="C" :stroke-dashoffset="C * (1 - pct)" transform="rotate(-90 50 50)"
        style="transition: stroke-dashoffset .6s" />
      <text x="50" y="52" text-anchor="middle" dominant-baseline="middle" fill="currentColor" font-size="22" font-weight="600">
        {{ text }}<tspan font-size="11" fill="#94a3b8" dx="1">{{ value == null ? '' : unit }}</tspan>
      </text>
    </svg>
    <div class="ring-label">{{ label }}</div>
    <div v-if="sub" class="ring-sub ellipsis">{{ sub }}</div>
  </div>
</template>

<style scoped>
.ring { display: flex; flex-direction: column; align-items: center; min-width: 0; }
.ring-label { font-size: 12px; color: var(--text2); margin-top: 2px; }
.ring-sub { font-size: 11px; color: var(--muted); max-width: 100%; }
</style>
