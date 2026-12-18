<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import Icon from '../components/Icon.vue'
import Modal from '../components/Modal.vue'
import { api, driverOf, store, toast } from '../api'
import { fmtTime } from '../utils'

const tab = ref('events')
const devices = ref([])
const rules = ref([])
const channels = ref([])
const events = ref([])
const activeAlerts = ref([])

// 规则弹窗
const showRule = ref(false)
const rform = reactive({ id: null, name: '', device_id: null, metric: 'online', op: '<', threshold: 1, duration: 3, channel_ids: [], enabled: true })

// 渠道弹窗
const showChan = ref(false)
const testingChan = ref(false)
const cform = reactive({ id: null, name: '', type: 'bark', config: {}, enabled: true })

const channelTypes = computed(() => store.meta?.channel_types || {})

const metricOptions = computed(() => {
  if (rform.device_id) {
    const dev = devices.value.find((d) => d.id === rform.device_id)
    const drv = driverOf(dev?.type)
    return Object.entries(drv?.metrics || {}).map(([k, v]) => ({ key: k, ...v }))
  }
  const map = new Map()
  for (const d of store.meta?.drivers || []) {
    for (const [k, v] of Object.entries(d.metrics || {})) {
      if (!map.has(k)) map.set(k, { key: k, ...v })
    }
  }
  return Array.from(map.values())
})

const currentMetricMeta = computed(() => metricOptions.value.find((m) => m.key === rform.metric))

async function loadAll() {
  const [ds, rs, cs, evs, act] = await Promise.all([
    api('/devices'),
    api('/alert-rules'),
    api('/channels'),
    api('/alert-events?limit=200'),
    api('/alerts/active'),
  ])
  devices.value = ds
  rules.value = rs
  channels.value = cs
  events.value = evs
  activeAlerts.value = act
}

function devName(id) {
  if (id == null) return '全部设备'
  return devices.value.find((d) => d.id === id)?.name || `#${id}`
}

function metricLabel(key) {
  for (const d of store.meta?.drivers || []) {
    if (d.metrics?.[key]) return d.metrics[key].label
  }
  return key
}

// ---------- 规则 ----------
function openAddRule() {
  Object.assign(rform, { id: null, name: '', device_id: null, metric: 'cpu', op: '>', threshold: 85, duration: 3, channel_ids: [], enabled: true })
  showRule.value = true
}

function openEditRule(r) {
  Object.assign(rform, { ...r, channel_ids: [...(r.channel_ids || [])] })
  showRule.value = true
}

function toggleRuleChannel(cid) {
  const i = rform.channel_ids.indexOf(cid)
  if (i >= 0) rform.channel_ids.splice(i, 1)
  else rform.channel_ids.push(cid)
}

async function saveRule() {
  if (!rform.name.trim()) return toast('请填写规则名称', 'error')
  const body = { ...rform, threshold: Number(rform.threshold), duration: Number(rform.duration) || 1 }
  if (rform.id) await api(`/alert-rules/${rform.id}`, { method: 'PUT', body })
  else await api('/alert-rules', { method: 'POST', body })
  toast('已保存规则', 'success')
  showRule.value = false
  await loadAll()
}

async function toggleRule(r) {
  await api(`/alert-rules/${r.id}`, { method: 'PUT', body: { ...r, enabled: !r.enabled } })
  r.enabled = !r.enabled
}

async function deleteRule(r) {
  if (!confirm(`确定删除告警规则「${r.name}」？`)) return
  await api(`/alert-rules/${r.id}`, { method: 'DELETE' })
  toast('已删除', 'success')
  await loadAll()
}

// ---------- 渠道 ----------
function initChanCfg(type, existing = {}) {
  const cfg = {}
  for (const f of channelTypes.value[type]?.fields || []) {
    cfg[f.key] = existing[f.key] ?? f.default ?? ''
  }
  return cfg
}

function openAddChan() {
  const t = Object.keys(channelTypes.value)[0] || 'webhook'
  Object.assign(cform, { id: null, name: '', type: t, config: initChanCfg(t), enabled: true })
  showChan.value = true
}

function openEditChan(c) {
  Object.assign(cform, { id: c.id, name: c.name, type: c.type, config: initChanCfg(c.type, c.config || {}), enabled: c.enabled })
  showChan.value = true
}

async function testChan() {
  testingChan.value = true
  try {
    const r = await api('/channels/test', { method: 'POST', body: cform })
    if (r.ok) toast('测试消息已发送', 'success')
    else toast('发送失败：' + r.error, 'error')
  } finally {
    testingChan.value = false
  }
}

async function saveChan() {
  if (!cform.name.trim()) cform.name = channelTypes.value[cform.type]?.label || cform.type
  if (cform.id) await api(`/channels/${cform.id}`, { method: 'PUT', body: cform })
  else await api('/channels', { method: 'POST', body: cform })
  toast('已保存渠道', 'success')
  showChan.value = false
  await loadAll()
}

async function deleteChan(c) {
  if (!confirm(`确定删除通知渠道「${c.name}」？`)) return
  await api(`/channels/${c.id}`, { method: 'DELETE' })
  toast('已删除', 'success')
  await loadAll()
}

onMounted(loadAll)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1>告警与通知</h1>
        <div class="sub">配置离线/性能阈值告警，并通过 Bark、微信、飞书、Telegram 等渠道推送</div>
      </div>
      <div class="spacer"></div>
      <button v-if="tab === 'rules'" class="btn btn-primary btn-sm" @click="openAddRule"><Icon name="plus" :size="14" /> 新建规则</button>
      <button v-if="tab === 'channels'" class="btn btn-primary btn-sm" @click="openAddChan"><Icon name="plus" :size="14" /> 添加渠道</button>
    </div>

    <div v-if="activeAlerts.length" class="banner crit">
      🔴 当前有 {{ activeAlerts.length }} 条告警正在触发：
      <span v-for="(a, i) in activeAlerts" :key="a.id">{{ i ? '；' : '' }}{{ a.message }}</span>
    </div>

    <div class="tabs">
      <button :class="{ active: tab === 'events' }" @click="tab = 'events'">告警记录 ({{ events.length }})</button>
      <button :class="{ active: tab === 'rules' }" @click="tab = 'rules'">告警规则 ({{ rules.length }})</button>
      <button :class="{ active: tab === 'channels' }" @click="tab = 'channels'">通知渠道 ({{ channels.length }})</button>
    </div>

    <!-- 告警记录 -->
    <div v-if="tab === 'events'" class="card">
      <div v-if="!events.length" class="empty">暂无告警记录，一切运行平稳。</div>
      <div v-else class="table-wrap">
        <table class="table">
          <thead>
            <tr><th>时间</th><th>状态</th><th>规则</th><th>设备</th><th>内容</th></tr>
          </thead>
          <tbody>
            <tr v-for="e in events" :key="e.id">
              <td class="mono text2">{{ fmtTime(e.ts) }}</td>
              <td><span class="tag" :class="e.status === 'firing' ? 'crit' : 'ok'">{{ e.status === 'firing' ? '触发' : '恢复' }}</span></td>
              <td>{{ e.rule_name || '-' }}</td>
              <td>{{ e.device_name || '-' }}</td>
              <td style="white-space: normal">{{ e.message }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 告警规则 -->
    <div v-if="tab === 'rules'" class="card">
      <div v-if="!rules.length" class="empty">暂无告警规则，点击右上角「新建规则」。</div>
      <div v-else class="table-wrap">
        <table class="table">
          <thead>
            <tr><th>规则名</th><th>生效设备</th><th>触发条件</th><th>连续次数</th><th>启用</th><th style="text-align: right">操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in rules" :key="r.id">
              <td style="font-weight: 500">{{ r.name }}</td>
              <td><span class="tag">{{ devName(r.device_id) }}</span></td>
              <td class="mono">{{ metricLabel(r.metric) }} {{ r.op }} {{ r.threshold }}</td>
              <td class="mono">{{ r.duration }} 次</td>
              <td><label class="switch"><input type="checkbox" :checked="r.enabled" @change="toggleRule(r)" /><span></span></label></td>
              <td style="text-align: right">
                <div class="row" style="justify-content: flex-end">
                  <button class="btn btn-sm" @click="openEditRule(r)"><Icon name="edit" :size="13" /></button>
                  <button class="btn btn-sm btn-danger" @click="deleteRule(r)"><Icon name="trash" :size="13" /></button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 通知渠道 -->
    <div v-if="tab === 'channels'" class="card">
      <div v-if="!channels.length" class="empty">尚未配置通知渠道。未指定渠道的告警规则会发送给所有已启用的渠道。</div>
      <div v-else class="table-wrap">
        <table class="table">
          <thead>
            <tr><th>名称</th><th>类型</th><th>状态</th><th style="text-align: right">操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="c in channels" :key="c.id">
              <td style="font-weight: 500">{{ c.name }}</td>
              <td><span class="tag info">{{ channelTypes[c.type]?.label || c.type }}</span></td>
              <td><span class="tag" :class="c.enabled ? 'ok' : ''">{{ c.enabled ? '已启用' : '已停用' }}</span></td>
              <td style="text-align: right">
                <div class="row" style="justify-content: flex-end">
                  <button class="btn btn-sm" @click="openEditChan(c)"><Icon name="edit" :size="13" /> 编辑</button>
                  <button class="btn btn-sm btn-danger" @click="deleteChan(c)"><Icon name="trash" :size="13" /></button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 规则弹窗 -->
    <Modal v-if="showRule" :title="rform.id ? '编辑告警规则' : '新建告警规则'" @close="showRule = false">
      <div class="field"><label>规则名称 *</label><input v-model="rform.name" class="input" placeholder="如：飞牛 CPU 过高 / 硬盘温度过高" /></div>
      <div class="grid grid-2" style="gap: 12px">
        <div class="field">
          <label>生效设备</label>
          <select v-model="rform.device_id" class="select">
            <option :value="null">全部设备（有该指标即生效）</option>
            <option v-for="d in devices" :key="d.id" :value="d.id">{{ d.name }}</option>
          </select>
        </div>
        <div class="field">
          <label>监控指标</label>
          <select v-model="rform.metric" class="select">
            <option v-for="m in metricOptions" :key="m.key" :value="m.key">{{ m.label }} ({{ m.key }})</option>
          </select>
        </div>
      </div>
      <div class="grid grid-3" style="gap: 12px">
        <div class="field">
          <label>比较条件</label>
          <select v-model="rform.op" class="select">
            <option v-for="o in store.meta?.ops || ['>', '>=', '<', '<=', '==', '!=']" :key="o" :value="o">{{ o }}</option>
          </select>
        </div>
        <div class="field">
          <label>阈值 {{ currentMetricMeta?.unit ? `(${currentMetricMeta.unit})` : '' }}</label>
          <input v-model.number="rform.threshold" type="number" step="any" class="input" />
        </div>
        <div class="field">
          <label>连续触发次数</label>
          <input v-model.number="rform.duration" type="number" min="1" max="100" class="input" />
        </div>
      </div>
      <div class="field" v-if="channels.length">
        <label>通知渠道（不选则推送到所有已启用渠道）</label>
        <div class="row wrap">
          <button v-for="c in channels" :key="c.id" type="button" class="btn btn-sm"
            :class="{ 'btn-primary': rform.channel_ids.includes(c.id) }" @click="toggleRuleChannel(c.id)">
            {{ c.name }}
          </button>
        </div>
      </div>
      <template #foot>
        <button class="btn btn-ghost" @click="showRule = false">取消</button>
        <button class="btn btn-primary" @click="saveRule">保存</button>
      </template>
    </Modal>

    <!-- 渠道弹窗 -->
    <Modal v-if="showChan" :title="cform.id ? '编辑通知渠道' : '添加通知渠道'" @close="showChan = false">
      <div class="grid grid-2" style="gap: 12px">
        <div class="field">
          <label>渠道类型</label>
          <select v-model="cform.type" class="select" @change="cform.config = initChanCfg(cform.type)">
            <option v-for="(v, k) in channelTypes" :key="k" :value="k">{{ v.label }}</option>
          </select>
        </div>
        <div class="field"><label>备注名称</label><input v-model="cform.name" class="input" :placeholder="channelTypes[cform.type]?.label" /></div>
      </div>
      <div v-if="channelTypes[cform.type]?.help" class="small muted mb">{{ channelTypes[cform.type].help }}</div>
      <div v-for="f in channelTypes[cform.type]?.fields || []" :key="f.key" class="field">
        <label>{{ f.label }}<span v-if="f.required"> *</span></label>
        <input v-model="cform.config[f.key]" class="input" :placeholder="f.default || ''" />
      </div>
      <div class="row"><label class="switch"><input type="checkbox" v-model="cform.enabled" /><span></span></label><span class="text2">启用此渠道</span></div>
      <template #foot>
        <button class="btn" :disabled="testingChan" @click="testChan">{{ testingChan ? '发送中…' : '发送测试消息' }}</button>
        <div class="spacer"></div>
        <button class="btn btn-ghost" @click="showChan = false">取消</button>
        <button class="btn btn-primary" @click="saveChan">保存</button>
      </template>
    </Modal>
  </div>
</template>
