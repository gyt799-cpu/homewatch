<script setup>
import { computed, ref } from 'vue'
import Ring from '../Ring.vue'
import HistoryCharts from '../HistoryCharts.vue'
import { fmtBits, fmtBytes, fmtUptime } from '../../utils'

const props = defineProps({ dev: Object })
const m = computed(() => props.dev.metrics || {})
const d = computed(() => props.dev.data || {})
const kw = ref('')
const sortBy = ref('download')

const clients = computed(() => {
  const q = kw.value.trim().toLowerCase()
  let arr = [...(d.value.clients || [])]
  if (q) arr = arr.filter((c) => `${c.name} ${c.ip} ${c.mac}`.toLowerCase().includes(q))
  arr.sort((a, b) => (b[sortBy.value] || 0) - (a[sortBy.value] || 0))
  return arr
})

const charts = [
  {
    title: 'CPU 与内存 (%)', unit: '%', max: 100,
    lines: [{ key: 'cpu', name: 'CPU', color: '#38bdf8' }, { key: 'mem', name: '内存', color: '#a78bfa' }],
  },
  {
    title: '实时网速', unit: 'B/s',
    lines: [{ key: 'net_rx', name: '下行', color: '#34d399' }, { key: 'net_tx', name: '上行', color: '#818cf8' }],
  },
  {
    title: 'CPU 温度 (°C)', unit: '°C',
    lines: [{ key: 'temp_cpu', name: '温度', color: '#f87171' }],
  },
  {
    title: '连接数与在线终端', unit: '',
    lines: [{ key: 'conn', name: '连接数', color: '#fbbf24' }, { key: 'online_users', name: '在线终端', color: '#38bdf8' }],
  },
]
</script>

<template>
  <div>
    <div class="grid grid-2">
      <div class="card">
        <div class="card-title">路由负载</div>
        <div class="grid grid-3" style="gap: 8px; justify-items: center">
          <Ring :value="m.cpu" label="CPU" />
          <Ring :value="m.mem" label="内存" :sub="d.mem_total_kb ? fmtBytes(d.mem_total_kb * 1024, 0) : ''" />
          <Ring :value="m.temp_cpu" label="CPU 温度" unit="°" :warn="65" :crit="80" />
        </div>
        <div class="grid grid-4 mt" style="gap: 10px">
          <div class="stat"><span class="label">下行</span><span class="value" style="font-size:16px;color:#7dd3fc">{{ fmtBits(m.net_rx) }}</span></div>
          <div class="stat"><span class="label">上行</span><span class="value" style="font-size:16px;color:#c4b5fd">{{ fmtBits(m.net_tx) }}</span></div>
          <div class="stat"><span class="label">连接数</span><span class="value" style="font-size:16px">{{ m.conn ?? '-' }}</span></div>
          <div class="stat"><span class="label">在线终端</span><span class="value" style="font-size:16px">{{ m.online_users ?? '-' }}</span></div>
        </div>
      </div>

      <div class="card">
        <div class="card-title">系统与外网接口</div>
        <div class="kv mb">
          <span>主机 / 型号</span><span>{{ d.hostname || '-' }} {{ d.model ? `(${d.model})` : '' }}</span>
          <span>固件版本</span><span class="mono">{{ d.version || '-' }}</span>
          <span>运行时间</span><span>{{ fmtUptime(d.uptime) }}</span>
          <span>累计流量</span><span class="mono">↓ {{ fmtBytes(d.total_down) }} · ↑ {{ fmtBytes(d.total_up) }}</span>
          <span>有线 / 无线</span><span>{{ d.online_wired ?? '-' }} / {{ d.online_wireless ?? '-' }} 台</span>
        </div>
        <div v-if="d.wans?.length" class="col" style="gap: 8px">
          <div v-for="w in d.wans" :key="w.interface" class="wan">
            <div class="row">
              <span class="dot" :class="w.ok ? 'ok' : 'crit'"></span>
              <b>{{ w.interface }}</b>
              <span class="text2 small">{{ w.comment }}</span>
              <span class="spacer"></span>
              <span class="tag" :class="w.ok ? 'ok' : 'crit'">{{ w.ok ? '在线' : (w.errmsg || '断线') }}</span>
            </div>
            <div class="row small muted mt" style="margin-top: 6px">
              <span class="mono">IP: {{ w.ip_addr || '-' }}</span>
              <span class="mono">GW: {{ w.gateway || '-' }}</span>
              <span class="spacer"></span>
              <span class="mono">↓{{ fmtBits(w.download) }} ↑{{ fmtBits(w.upload) }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 在线终端 -->
    <div class="card mt">
      <div class="row mb wrap">
        <h3>在线终端 ({{ clients.length }})</h3>
        <div class="spacer"></div>
        <input v-model="kw" class="input" style="max-width: 220px; height: 32px" placeholder="搜索名称 / IP / MAC" />
        <select v-model="sortBy" class="select" style="width: 130px; height: 32px">
          <option value="download">按下行排序</option>
          <option value="upload">按上行排序</option>
          <option value="total_down">按累计下行</option>
          <option value="connect_num">按连接数</option>
        </select>
      </div>
      <div v-if="!clients.length" class="empty">暂无匹配终端</div>
      <div v-else class="table-wrap" style="max-height: 440px">
        <table class="table">
          <thead>
            <tr><th>名称</th><th>IP</th><th>MAC</th><th>接入</th><th class="num">下行</th><th class="num">上行</th><th class="num">累计下/上</th><th class="num">连接数</th></tr>
          </thead>
          <tbody>
            <tr v-for="c in clients" :key="c.mac || c.ip">
              <td style="font-weight: 500">{{ c.name || '-' }}</td>
              <td class="mono">{{ c.ip }}</td>
              <td class="mono muted">{{ c.mac }}</td>
              <td class="muted">{{ c.link || '-' }}</td>
              <td class="num mono c-ok">{{ fmtBits(c.download) }}</td>
              <td class="num mono">{{ fmtBits(c.upload) }}</td>
              <td class="num mono muted">{{ fmtBytes(c.total_down) }} / {{ fmtBytes(c.total_up) }}</td>
              <td class="num mono">{{ c.connect_num ?? '-' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <HistoryCharts :device-id="dev.id" :charts="charts" />
  </div>
</template>

<style scoped>
.wan { padding: 10px 12px; border-radius: 10px; background: rgba(2, 6, 23, 0.35); border: 1px solid var(--border); }
</style>
