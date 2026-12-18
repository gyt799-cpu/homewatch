<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, LegendComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { fmtNum } from '../utils'

echarts.use([LineChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer])

const props = defineProps({
  series: { type: Array, default: () => [] }, // [{name, data:[[ts,v]], color}]
  unit: { type: String, default: '' },
  height: { type: Number, default: 220 },
  max: Number,
})
const el = ref()
let chart
let ro

const COLORS = ['#38bdf8', '#a78bfa', '#34d399', '#fbbf24', '#f87171', '#f472b6']

function render() {
  if (!chart) return
  chart.setOption({
    animation: false,
    color: COLORS,
    grid: { left: 8, right: 12, top: 28, bottom: 4, containLabel: true },
    legend: { top: 0, right: 0, textStyle: { color: '#94a3b8', fontSize: 11 }, itemWidth: 12, itemHeight: 8 },
    tooltip: {
      trigger: 'axis', backgroundColor: '#141c33', borderColor: 'rgba(148,163,184,.25)', textStyle: { color: '#e2e8f0', fontSize: 12 },
      valueFormatter: (v) => fmtNum(v, props.unit),
    },
    xAxis: {
      type: 'time', axisLine: { lineStyle: { color: 'rgba(148,163,184,.25)' } },
      axisLabel: { color: '#64748b', fontSize: 11, hideOverlap: true }, splitLine: { show: false },
    },
    yAxis: {
      type: 'value', max: props.max, min: 0,
      axisLabel: { color: '#64748b', fontSize: 11, formatter: (v) => fmtNum(v, props.unit, 0) },
      splitLine: { lineStyle: { color: 'rgba(148,163,184,.08)' } },
    },
    series: props.series.map((s, i) => ({
      name: s.name, type: 'line', data: s.data, showSymbol: false, smooth: true, lineStyle: { width: 1.6 },
      itemStyle: { color: s.color || COLORS[i % COLORS.length] },
      areaStyle: {
        color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
          { offset: 0, color: (s.color || COLORS[i % COLORS.length]) + '55' },
          { offset: 1, color: (s.color || COLORS[i % COLORS.length]) + '00' },
        ]),
      },
    })),
  }, true)
}

onMounted(() => {
  chart = echarts.init(el.value)
  render()
  ro = new ResizeObserver(() => chart?.resize())
  ro.observe(el.value)
})
onBeforeUnmount(() => {
  ro?.disconnect()
  chart?.dispose()
})
watch(() => props.series, render, { deep: true })
</script>

<template>
  <div ref="el" :style="{ height: height + 'px', width: '100%' }"></div>
</template>
