<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Icon from '../components/Icon.vue'
import Modal from '../components/Modal.vue'
import { api, driverOf, store, toast } from '../api'

const route = useRoute()
const router = useRouter()
const devices = ref([])
const loading = ref(true)
const showModal = ref(false)
const testing = ref(false)
const saving = ref(false)
const testResult = ref(null)

const form = reactive({
  id: null, name: '', type: 'fnos', url: '', username: '', password: '',
  interval: 10, enabled: true, options: {}, has_password: false,
})

const drv = computed(() => driverOf(form.type) || store.meta?.drivers?.[0])

function initOptions(type, existing = {}) {
  const d = driverOf(type)
  const opts = {}
  for (const f of d?.option_fields || []) {
    opts[f.key] = existing[f.key] ?? f.default ?? ''
  }
  return opts
}

function openAdd(type = null) {
  const t = type || store.meta?.drivers?.[0]?.type || 'fnos'
  Object.assign(form, {
    id: null, name: '', type: t, url: '', username: '', password: '',
    interval: 10, enabled: true, has_password: false, options: initOptions(t),
  })
  testResult.value = null
  showModal.value = true
}

function openEdit(d) {
  Object.assign(form, {
    id: d.id, name: d.name, type: d.type, url: d.url, username: d.username || '',
    password: '', interval: d.interval, enabled: d.enabled,
    has_password: d.has_password, options: initOptions(d.type, d.options || {}),
  })
  testResult.value = null
  showModal.value = true
}

function onTypeChange() {
  form.options = initOptions(form.type)
  testResult.value = null
}

async function load() {
  loading.value = true
  try {
    devices.value = await api('/devices')
  } finally {
    loading.value = false
  }
}

function payload() {
  return {
    name: form.name.trim() || drv.value?.label || form.type,
    type: form.type,
    url: form.url.trim(),
    username: form.username.trim(),
    password: form.password,
    interval: Number(form.interval) || 10,
    enabled: form.enabled,
    options: form.options,
  }
}

async function testConn() {
  if (!form.url.trim()) return toast('请先填写地址', 'error')
  testing.value = true
  testResult.value = null
  try {
    testResult.value = await api('/devices/test', {
      method: 'POST', body: { ...payload(), id: form.id },
    })
  } finally {
    testing.value = false
  }
}

async function save() {
  if (!form.url.trim()) return toast('请填写设备地址', 'error')
  if (!form.id && drv.value?.fields?.password?.required && !form.password) {
    return toast('请填写密码或令牌', 'error')
  }
  saving.value = true
  try {
    if (form.id) {
      await api(`/devices/${form.id}`, { method: 'PUT', body: payload() })
      toast('已更新设备配置', 'success')
    } else {
      await api('/devices', { method: 'POST', body: payload() })
      toast('已添加设备', 'success')
    }
    showModal.value = false
    await load()
  } finally {
    saving.value = false
  }
}

async function remove(d) {
  if (!confirm(`确定删除设备「${d.name}」？关联的历史指标与专属告警规则也会被删除。`)) return
  await api(`/devices/${d.id}`, { method: 'DELETE' })
  toast('已删除', 'success')
  await load()
}

async function toggleEnable(d) {
  await api(`/devices/${d.id}`, {
    method: 'PUT',
    body: { ...d, password: '', enabled: !d.enabled },
  })
  d.enabled = !d.enabled
}

async function move(idx, delta) {
  const target = idx + delta
  if (target < 0 || target >= devices.value.length) return
  const arr = [...devices.value]
  ;[arr[idx], arr[target]] = [arr[target], arr[idx]]
  devices.value = arr
  await api('/devices/order', { method: 'POST', body: arr.map((x) => x.id) })
}

onMounted(async () => {
  await load()
  if (route.query.add) openAdd()
})
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1>设备管理</h1>
        <div class="sub">添加、配置、测试与排序你的家庭设备</div>
      </div>
      <div class="spacer"></div>
      <button class="btn btn-primary" @click="openAdd()"><Icon name="plus" :size="15" /> 添加设备</button>
    </div>

    <!-- 快捷类型入口 -->
    <div class="grid grid-4 mb">
      <div v-for="d in store.meta?.drivers || []" :key="d.type" class="card quick" @click="openAdd(d.type)">
        <div class="row">
          <div class="qicon"><Icon :name="d.icon" :size="18" /></div>
          <div style="min-width: 0; flex: 1">
            <div style="font-weight: 600">{{ d.label }}</div>
            <div class="small muted ellipsis">{{ d.description }}</div>
          </div>
          <Icon name="plus" :size="15" class="muted" />
        </div>
      </div>
    </div>

    <div class="card">
      <div v-if="loading" class="empty">加载中…</div>
      <div v-else-if="!devices.length" class="empty">暂无设备，点击上方卡片快速添加。</div>
      <div v-else class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>排序</th>
              <th>名称</th>
              <th>类型</th>
              <th>地址</th>
              <th>轮询</th>
              <th>启用</th>
              <th style="text-align: right">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(d, idx) in devices" :key="d.id">
              <td>
                <div class="row" style="gap: 2px">
                  <button class="btn btn-ghost btn-icon btn-sm" :disabled="idx === 0" @click="move(idx, -1)"><Icon name="up" :size="13" /></button>
                  <button class="btn btn-ghost btn-icon btn-sm" :disabled="idx === devices.length - 1" @click="move(idx, 1)"><Icon name="down" :size="13" /></button>
                </div>
              </td>
              <td>
                <a href="javascript:;" @click="router.push(`/device/${d.id}`)" style="font-weight: 500">{{ d.name }}</a>
              </td>
              <td><span class="tag info">{{ driverOf(d.type)?.label || d.type }}</span></td>
              <td class="mono text2">{{ d.url }}</td>
              <td class="mono">{{ d.interval }}s</td>
              <td>
                <label class="switch">
                  <input type="checkbox" :checked="d.enabled" @change="toggleEnable(d)" /><span></span>
                </label>
              </td>
              <td style="text-align: right">
                <div class="row" style="justify-content: flex-end">
                  <button class="btn btn-sm" @click="openEdit(d)"><Icon name="edit" :size="13" /> 编辑</button>
                  <button class="btn btn-sm btn-danger" @click="remove(d)"><Icon name="trash" :size="13" /></button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 添加 / 编辑弹窗 -->
    <Modal v-if="showModal" :title="form.id ? '编辑设备' : '添加设备'" @close="showModal = false">
      <div class="field">
        <label>设备类型</label>
        <div class="type-grid">
          <button v-for="d in store.meta?.drivers || []" :key="d.type" type="button" class="type-btn"
            :class="{ active: form.type === d.type }" :disabled="!!form.id"
            @click="form.type = d.type; onTypeChange()">
            <Icon :name="d.icon" :size="16" /> {{ d.label }}
          </button>
        </div>
        <div v-if="drv?.help" class="help">{{ drv.help }}</div>
      </div>

      <div class="grid grid-2" style="gap: 12px">
        <div class="field">
          <label>设备名称</label>
          <input v-model="form.name" class="input" :placeholder="drv?.label" />
        </div>
        <div class="field">
          <label>采集间隔（秒）</label>
          <input v-model.number="form.interval" type="number" min="3" max="3600" class="input" />
        </div>
      </div>

      <div class="field">
        <label>{{ drv?.fields?.url?.label || '地址' }} *</label>
        <input v-model="form.url" class="input mono" :placeholder="drv?.fields?.url?.placeholder" />
      </div>

      <div class="grid grid-2" style="gap: 12px">
        <div class="field">
          <label>{{ drv?.fields?.username?.label || '用户名' }}<span v-if="drv?.fields?.username?.required"> *</span></label>
          <input v-model="form.username" class="input" autocomplete="off" />
        </div>
        <div class="field">
          <label>{{ drv?.fields?.password?.label || '密码' }}<span v-if="drv?.fields?.password?.required && !form.id"> *</span></label>
          <input v-model="form.password" type="password" class="input" autocomplete="new-password"
            :placeholder="form.id && form.has_password ? '留空表示保持原密码不变' : ''" />
        </div>
      </div>

      <!-- 额外选项 -->
      <template v-if="drv?.option_fields?.length">
        <div class="small muted mb" style="margin-top: 6px; border-top: 1px solid var(--border); padding-top: 12px">高级选项</div>
        <div v-for="f in drv.option_fields" :key="f.key" class="field">
          <div v-if="f.type === 'bool'" class="row">
            <label class="switch">
              <input type="checkbox" v-model="form.options[f.key]" /><span></span>
            </label>
            <span class="text2">{{ f.label }}</span>
          </div>
          <template v-else>
            <label>{{ f.label }}</label>
            <input v-if="f.type === 'number'" v-model.number="form.options[f.key]" type="number" class="input" />
            <input v-else v-model="form.options[f.key]" class="input" />
          </template>
        </div>
      </template>

      <div class="row" style="margin-top: 8px">
        <label class="switch"><input type="checkbox" v-model="form.enabled" /><span></span></label>
        <span class="text2">启用监控</span>
      </div>

      <div v-if="testResult" class="banner mt" :class="testResult.ok ? 'ok-banner' : 'crit'" style="margin-bottom: 0">
        <template v-if="testResult.ok">
          ✅ 连接成功（耗时 {{ testResult.latency_ms }}ms）
        </template>
        <template v-else>
          ❌ 连接失败：{{ testResult.error }}
        </template>
      </div>

      <template #foot>
        <button class="btn" :disabled="testing" @click="testConn">
          {{ testing ? '测试中…' : '测试连接' }}
        </button>
        <div class="spacer"></div>
        <button class="btn btn-ghost" @click="showModal = false">取消</button>
        <button class="btn btn-primary" :disabled="saving" @click="save">
          {{ saving ? '保存中…' : '保存' }}
        </button>
      </template>
    </Modal>
  </div>
</template>

<style scoped>
.quick { cursor: pointer; transition: border-color 0.15s, transform 0.15s; }
.quick:hover { border-color: var(--primary); transform: translateY(-2px); }
.qicon { width: 34px; height: 34px; border-radius: 9px; background: rgba(56, 189, 248, 0.14); color: var(--primary); display: flex; align-items: center; justify-content: center; flex-shrink: 0; }
.type-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
.type-btn { display: flex; align-items: center; gap: 8px; padding: 9px 12px; border-radius: 9px; border: 1px solid var(--border-strong); background: rgba(2, 6, 23, 0.4); color: var(--text2); cursor: pointer; font-size: 13px; font-family: inherit; }
.type-btn.active { border-color: var(--primary); background: rgba(56, 189, 248, 0.14); color: var(--text); }
.type-btn:disabled { opacity: 0.6; cursor: not-allowed; }
.ok-banner { background: rgba(52, 211, 153, 0.12); border: 1px solid rgba(52, 211, 153, 0.35); color: #a7f3d0; }
</style>
