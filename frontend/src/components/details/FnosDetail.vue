<script setup>
import { computed } from 'vue'
import Ring from '../Ring.vue'
import PBar from '../PBar.vue'
import HistoryCharts from '../HistoryCharts.vue'
import { fmtBytes, fmtRate, fmtUptime, level, tempLevel } from '../../utils'

const props = defineProps({ dev: Object })
const m = computed(() => props.dev.metrics || {})
const d = computed(() => props.dev.data || {})

const charts = [
  {
    title: 'CPU 与内存 (%)', unit: '%', max: 100,
    lines: [{ key: 'cpu', name: 'CPU', color: '#38bdf8' }, { key: 'mem', name: '内存', color: '#a78bfa' }],
  },
  {
    title: '温度 (°C)', unit: '°C',
    lines: [{ key: 'temp_cpu', name: 'CPU 温度', color: '#f87171' }, { key: 'temp_disk_max', name: '硬盘最高温', color: '#fbbf24' }],
  },
  {
    title: '网络速率', unit: 'B/s',
    lines: [{ key: 'net_rx', name: '下行', color: '#34d399' }, { key: 'net_tx', name: '上行', color: '#818cf8' }],
  },
  {
    title: '磁盘读写', unit: 'B/s',
    lines: [{ key: 'disk_read', name: '读取', color: '#38bdf8' }, { key: 'disk_write', name: '写入', color: '#fbbf24' }],
  },
]
</script>

<template>
  <div>
    <!-- 顶部概览 -->
    <div class="grid grid-2">
      <div class="card">
        <div class="card-title">核心指标</div>
        <div class="grid grid-4" style="gap: 8px; justify-items: center">
          <Ring :value="m.cpu" label="CPU" :sub="(d.cpu_count || '-') + ' 核'" />
          <Ring :value="m.mem" label="内存" :sub="fmtBytes(d.mem_used, 1) + ' / ' + fmtBytes(d.mem_total, 0)" />
          <Ring :value="m.temp_cpu" label="CPU 温度" unit="°" :warn="65" :crit="80" />
          <Ring :value="m.swap" label="Swap" :sub="d.swap_total ? fmtBytes(d.swap_used, 1) : '未启用'" />
        </div>
        <div v-if="d.cpu_cores?.length" class="cores mt">
          <div v-for="(c, i) in d.cpu_cores" :key="i" class="core">
            <span class="small muted">C{{ i }}</span>
            <div class="bar" :class="level(c)" style="flex: 1"><i :style="{ width: (c || 0) + '%' }"></i></div>
            <span class="small mono" style="width: 36px; text-align: right">{{ c != null ? Math.round(c) + '%' : '-' }}</span>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-title">主机信息</div>
        <div class="kv">
          <span>主机名</span><span class="mono">{{ d.hostname || '-' }}</span>
          <span>操作系统</span><span>{{ d.os || '-' }}</span>
          <span>内核版本</span><span class="mono">{{ d.kernel || '-' }}</span>
          <span>处理器</span><span>{{ d.cpu_model || '-' }} ({{ d.cpu_count || '-' }} 线程)</span>
          <span>运行时间</span><span>{{ fmtUptime(d.uptime) }}</span>
          <span>平均负载</span><span class="mono">{{ (d.load || []).map((x) => x.toFixed(2)).join(' / ') || '-' }}</span>
          <span>内存缓存</span><span class="mono">{{ fmtBytes(d.mem_cached) }}</span>
          <span>实时网速</span><span class="mono">↓ {{ fmtRate(m.net_rx) }} · ↑ {{ fmtRate(m.net_tx) }}</span>
          <span>实时磁盘</span><span class="mono">读 {{ fmtRate(m.disk_read) }} · 写 {{ fmtRate(m.disk_write) }}</span>
        </div>
      </div>
    </div>

    <!-- 存储与网卡 -->
    <div class="grid grid-2 mt">
      <div class="card">
        <div class="card-title">存储空间</div>
        <div v-if="!d.filesystems?.length" class="empty">无挂载信息</div>
        <div v-else class="col" style="gap: 12px">
          <PBar v-for="f in d.filesystems" :key="f.device" :pct="f.pct" :label="`${f.mount} (${f.device})`"
            :right="`${fmtBytes(f.used, 1)} / ${fmtBytes(f.total, 1)} (${f.pct}%)`" />
        </div>
      </div>

      <div class="card">
        <div class="card-title">网络接口与温度传感器</div>
        <div v-if="d.interfaces?.length" class="table-wrap mb">
          <table class="table">
            <thead><tr><th>接口</th><th class="num">下行</th><th class="num">上行</th><th class="num">累计下/上</th></tr></thead>
            <tbody>
              <tr v-for="n in d.interfaces" :key="n.name">
                <td class="mono">{{ n.name }}</td>
                <td class="num mono c-ok">{{ fmtRate(n.rx) }}</td>
                <td class="num mono">{{ fmtRate(n.tx) }}</td>
                <td class="num mono muted">{{ fmtBytes(n.rx_total) }} / {{ fmtBytes(n.tx_total) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="d.sensors?.length" class="row wrap">
          <span v-for="(s, i) in d.sensors" :key="i" class="tag" :class="tempLevel(s.temp)">
            {{ s.chip }}/{{ s.label }}: {{ s.temp }}°C
          </span>
        </div>
      </div>
    </div>

    <!-- SMART 硬盘健康 -->
    <div v-if="d.smart?.length" class="card mt">
      <div class="card-title">硬盘 SMART 健康状态</div>
      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr><th>设备</th><th>型号</th><th class="num">容量</th><th class="num">温度</th><th>健康</th>
              <th class="num">通电时长</th><th class="num">重映射/待定</th><th class="num">寿命损耗</th></tr>
          </thead>
          <tbody>
            <tr v-for="s in d.smart" :key="s.name">
              <td class="mono">/dev/{{ s.name }}</td>
              <td>{{ s.model || '-' }}</td>
              <td class="num mono">{{ fmtBytes(s.capacity, 0) }}</td>
              <td class="num mono"><span v-if="s.temp != null" class="tag" :class="tempLevel(s.temp)">{{ s.temp }}°C</span><span v-else>-</span></td>
              <td>
                <span v-if="s.passed === true" class="tag ok">健康</span>
                <span v-else-if="s.passed === false" class="tag crit">异常</span>
                <span v-else class="tag">未知</span>
              </td>
              <td class="num mono">{{ s.power_on_hours != null ? `${s.power_on_hours}h` : '-' }}</td>
              <td class="num mono" :class="(s.reallocated || s.pending) ? 'c-warn' : ''">
                {{ s.reallocated ?? '-' }} / {{ s.pending ?? '-' }}
              </td>
              <td class="num mono">{{ s.percentage_used != null ? s.percentage_used + '%' : '-' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Docker 容器 -->
    <div v-if="d.containers?.length" class="card mt">
      <div class="card-title">Docker 容器 ({{ d.containers.filter((c) => c.state === 'running').length }} / {{ d.containers.length }} 运行中)</div>
      <div class="table-wrap" style="max-height: 360px">
        <table class="table">
          <thead><tr><th>容器名</th><th>状态</th><th>镜像</th><th class="num">CPU</th><th class="num">内存</th></tr></thead>
          <tbody>
            <tr v-for="c in d.containers" :key="c.name">
              <td style="font-weight: 500">{{ c.name }}</td>
              <td><span class="tag" :class="c.state === 'running' ? 'ok' : ''">{{ c.status || c.state }}</span></td>
              <td class="mono muted">{{ c.image }}</td>
              <td class="num mono">{{ c.cpu || '-' }}</td>
              <td class="num mono">{{ c.mem || '-' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <HistoryCharts :device-id="dev.id" :charts="charts" />
  </div>
</template>

<style scoped>
.cores { display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); gap: 6px 12px; }
.core { display: flex; align-items: center; gap: 6px; }
</style>
