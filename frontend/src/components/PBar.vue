<script setup>
import { computed } from 'vue'
import { level } from '../utils'
const props = defineProps({ pct: Number, label: String, right: String, warn: { type: Number, default: 80 }, crit: { type: Number, default: 90 } })
const lv = computed(() => level(props.pct, props.warn, props.crit))
</script>

<template>
  <div class="pbar">
    <div class="row small" style="margin-bottom: 4px">
      <span class="ellipsis text2" style="flex: 1">{{ label }}</span>
      <span class="mono">{{ right ?? (pct == null ? '-' : pct.toFixed(1) + '%') }}</span>
    </div>
    <div class="bar" :class="lv"><i :style="{ width: (pct || 0) + '%' }"></i></div>
  </div>
</template>
