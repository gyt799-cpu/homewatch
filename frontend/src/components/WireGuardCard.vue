<script setup>
import { onMounted, reactive, ref } from 'vue'
import QRCode from 'qrcode'
import Icon from './Icon.vue'
import Modal from './Modal.vue'
import { api, toast } from '../api'
import { fmtAgo, fmtBytes } from '../utils'

const loading = ref(true)
const saving = ref(false)
const addingPeer = ref(false)
const status = ref(null)
const newPeerName = ref('')

const form = reactive({
  enabled: false,
  endpoint: '',
  listen_port: 51820,
  allowed_ips: '',
  home_url: '',
  lan_url: '',
})

const exportModal = ref(null) // { name, filename, conf, app_payload }
const qrTab = ref('app')      // 'app' | 'wg'
const qrAppUrl = ref('')
const qrWgUrl = ref('')

async function load() {
  loading.value = true
  try {
    const r = await api('/wg/status', { silent: true })
    status.value = r
    if (r?.config) {
      form.enabled = !!r.config.enabled
      form.endpoint = r.config.endpoint || ''
      form.listen_port = r.config.listen_port || 51820
      form.allowed_ips = r.config.allowed_ips || ''
      form.home_url = r.config.home_url || ''
      form.lan_url = r.config.lan_url || ''
    }
  } finally {
    loading.value = false
  }
}

async function saveConfig() {
  saving.value = true
  try {
    const r = await api('/wg/config', { method: 'PUT', body: { ...form } })
    status.value = r
    if (r.apply_ok) toast(r.apply_msg || 'WireGuard 配置已保存', 'success')
    else toast(r.apply_msg || '配置已保存，但未能启动 wg0', 'error')
  } finally {
    saving.value = false
  }
}

async function toggleEnabled() {
  form.enabled = !form.enabled
  await saveConfig()
}

async function addPeer() {
  addingPeer.value = true
  try {
    const p = await api('/wg/peers', { method: 'POST', body: { name: newPeerName.value.trim() } })
    newPeerName.value = ''
    toast(`已新增设备「${p.name}」`, 'success')
    await load()
    await openExport(p)
  } finally {
    addingPeer.value = false
  }
}

async function openExport(p) {
  const res = await api(`/wg/peers/${encodeURIComponent(p.id)}/export`)
  exportModal.value = res
  qrTab.value = 'app'
  const [appQr, wgQr] = await Promise.all([
    QRCode.toDataURL(res.app_payload, { width: 260, margin: 2 }),
    QRCode.toDataURL(res.conf, { width: 260, margin: 2 }),
  ])
  qrAppUrl.value = appQr
  qrWgUrl.value = wgQr
}

async function revokePeer(p) {
  if (!confirm(`确定吊销设备「${p.name}」（${p.ip}）？吊销后该设备将立刻无法通过隧道连接。`)) return
  await api(`/wg/peers/${encodeURIComponent(p.id)}`, { method: 'DELETE' })
  toast(`已吊销「${p.name}」`, 'success')
  await load()
}

function downloadConf(res) {
  const blob = new Blob([res.conf], { type: 'text/plain;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = res.filename || 'homewatch-wg.conf'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

async function copyText(txt, label = '配置') {
  try {
    await navigator.clipboard.writeText(txt)
    toast(`已复制${label}`, 'success')
  } catch {
    toast('复制失败，请手动选中复制', 'error')
  }
}

onMounted(load)
</script>

<template>
  <div class="card wg-card">
    <div class="row mb" style="flex-wrap: wrap; gap: 10px">
      <div class="row" style="gap: 8px">
        <h3>内置 WireGuard 远程安全访问</h3>
        <span v-if="status?.running" class="tag ok">运行中 · UDP {{ form.listen_port }}</span>
        <span v-else-if="status && !status.capabilities?.supported" class="tag warn">需容器 NET_ADMIN 权限</span>
        <span v-else class="tag">未开启</span>
      </div>
      <div class="spacer"></div>
      <label class="switch" title="开启或关闭内置 WireGuard 服务端">
        <input type="checkbox" :checked="form.enabled" :disabled="saving" @change="toggleEnabled" />
        <span></span>
      </label>
    </div>

    <div v-if="status && !status.capabilities?.supported" class="banner warn mb">
      当前环境暂不满足内置 WireGuard 运行条件（需 Linux Docker + <code>cap_add: [NET_ADMIN]</code> + <code>wireguard-tools</code>）。你仍可在此预生成客户端配置与二维码，升级 Compose 权限后即可一键启用。
    </div>

    <form class="wg-grid mb" @submit.prevent="saveConfig">
      <div class="field" style="margin-bottom: 0">
        <label>公网域名或 IP（支持 IPv4 / IPv6 DDNS）</label>
        <input v-model="form.endpoint" class="input" placeholder="例如：home.example.com" />
      </div>
      <div class="field" style="margin-bottom: 0">
        <label>WireGuard UDP 端口（爱快仅需放行此 1 个 UDP 端口）</label>
        <input v-model.number="form.listen_port" type="number" min="1024" max="65535" class="input mono" />
      </div>
      <div class="field" style="margin-bottom: 0">
        <label>允许访问的内网网段（仅代理家内网，不影响手机其他软件）</label>
        <input v-model="form.allowed_ips" class="input mono" placeholder="192.168.4.0/24, 10.88.0.0/24" />
      </div>
      <div class="field" style="margin-bottom: 0">
        <label>手机端访问地址（扫码一键写入 HomeWatch 安卓客户端）</label>
        <input v-model="form.home_url" class="input mono" placeholder="https://192.168.4.12:8444" />
      </div>
      <div class="wg-actions">
        <button class="btn btn-primary btn-sm" type="submit" :disabled="saving">
          {{ saving ? '应用中…' : '保存并应用配置' }}
        </button>
        <span class="small muted">公钥：{{ (status?.config?.public_key || '').slice(0, 14) }}…</span>
      </div>
    </form>

    <!-- 手机 / 客户端设备列表 -->
    <div class="row mb" style="gap: 8px; flex-wrap: wrap">
      <input v-model="newPeerName" class="input" style="max-width: 240px" placeholder="设备名称（如：我的手机）"
        @keyup.enter="addPeer" />
      <button class="btn btn-primary btn-sm" :disabled="addingPeer" @click="addPeer">
        <Icon name="plus" :size="14" /> 新增手机 / 客户端
      </button>
      <div class="spacer"></div>
      <button class="btn btn-ghost btn-sm" @click="load"><Icon name="refresh" :size="13" /> 刷新状态</button>
    </div>

    <div v-if="!status?.peers?.length" class="small muted" style="padding: 12px 0">
      尚未添加任何客户端。点击上方「新增手机 / 客户端」即可生成专属密钥与一键扫码二维码。
    </div>

    <div v-else class="wg-peers">
      <div v-for="p in status.peers" :key="p.id" class="wg-peer">
        <div class="row" style="gap: 9px; min-width: 0; flex: 1">
          <span class="dot" :class="p.online ? 'ok' : ''"></span>
          <div style="min-width: 0">
            <div class="row" style="gap: 8px">
              <b class="ellipsis">{{ p.name }}</b>
              <span class="pill mono">{{ p.ip }}</span>
              <span v-if="p.online" class="small c-ok">在线</span>
            </div>
            <div class="small muted mono" style="margin-top: 2px">
              <template v-if="p.latest_handshake">最近握手 {{ fmtAgo(p.latest_handshake) }}</template>
              <template v-else>尚未连接</template>
              <template v-if="p.rx_bytes || p.tx_bytes"> · ↓{{ fmtBytes(p.tx_bytes) }} ↑{{ fmtBytes(p.rx_bytes) }}</template>
            </div>
          </div>
        </div>
        <div class="row" style="gap: 6px; flex-shrink: 0">
          <button class="btn btn-sm btn-primary" @click="openExport(p)">扫码 / 导出</button>
          <button class="btn btn-sm btn-danger" @click="revokePeer(p)">吊销</button>
        </div>
      </div>
    </div>

    <!-- 一键扫码 & 导出配置弹窗 -->
    <Modal v-if="exportModal" :title="`一键导入配置 · ${exportModal.name}`" width="520px" @close="exportModal = null">
      <div class="tabs mb">
        <button :class="{ active: qrTab === 'app' }" @click="qrTab = 'app'">HomeWatch 安卓 App 扫码</button>
        <button :class="{ active: qrTab === 'wg' }" @click="qrTab = 'wg'">标准 WireGuard 客户端</button>
      </div>

      <div v-if="qrTab === 'app'" class="qr-box">
        <img v-if="qrAppUrl" :src="qrAppUrl" alt="HomeWatch App QR" class="qr-img" />
        <div class="small text2" style="text-align: center">
          打开 <b>HomeWatch 安卓客户端</b> 点「扫码一键导入」，一次扫描即可同时导入 <b>WireGuard 加密隧道 + 家庭内网地址</b>。
        </div>
        <div class="row" style="gap: 8px; margin-top: 8px">
          <button class="btn btn-sm" @click="copyText(exportModal.app_payload, 'App 整合配置')">复制 App 一键配置</button>
          <button class="btn btn-sm" @click="downloadConf(exportModal)">下载 .conf 文件</button>
        </div>
      </div>

      <div v-else class="qr-box">
        <img v-if="qrWgUrl" :src="qrWgUrl" alt="WireGuard QR" class="qr-img" />
        <pre class="conf-pre mono">{{ exportModal.conf }}</pre>
        <div class="row" style="gap: 8px; margin-top: 8px">
          <button class="btn btn-sm btn-primary" @click="downloadConf(exportModal)">下载 {{ exportModal.filename }}</button>
          <button class="btn btn-sm" @click="copyText(exportModal.conf, 'WireGuard 配置')">复制配置文本</button>
        </div>
      </div>
    </Modal>
  </div>
</template>

<style scoped>
.wg-card { grid-column: 1 / -1; }
.wg-grid {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 14px;
}
@media (max-width: 720px) { .wg-grid { grid-template-columns: 1fr; } }
.wg-actions {
  grid-column: 1 / -1; display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
}
.wg-peers { display: flex; flex-direction: column; gap: 8px; }
.wg-peer {
  display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
  padding: 10px 12px; border-radius: 14px; background: var(--lg-field-fill);
}
.qr-box {
  display: flex; flex-direction: column; align-items: center; gap: 10px;
}
.qr-img {
  width: 240px; height: 240px; border-radius: 14px; background: #fff; padding: 8px;
  box-shadow: 0 4px 18px rgba(0, 0, 0, 0.12);
}
.conf-pre {
  width: 100%; max-height: 170px; overflow: auto; margin: 0; padding: 10px 12px;
  border-radius: 12px; background: var(--lg-field-fill); font-size: 11.5px; line-height: 1.5;
  white-space: pre-wrap; word-break: break-all;
}
</style>
