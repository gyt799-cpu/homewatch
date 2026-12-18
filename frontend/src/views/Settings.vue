<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import Icon from '../components/Icon.vue'
import Modal from '../components/Modal.vue'
import WireGuardCard from '../components/WireGuardCard.vue'
import { api, store, toast } from '../api'

const isAdmin = computed(() => store.role === 'admin')
const pwd = reactive({ new_username: store.user || 'admin', old_password: '', new_password: '', confirm: '' })
const saving = ref(false)
const health = ref({})

// 城市天气设置（仅管理员）
const weatherCity = ref('')
const weatherData = ref(null)
const weatherSaving = ref(false)

// 账号管理（仅管理员）
const users = ref([])
const newUser = reactive({ username: '', password: '', role: 'user' })
const creatingUser = ref(false)
const editingUser = ref(null)
const editForm = reactive({ role: 'user', password: '' })

async function loadUsers() {
  if (!isAdmin.value) return
  users.value = await api('/users', { silent: true }).catch(() => [])
}

async function addUser() {
  const uname = newUser.username.trim()
  if (uname.length < 2) return toast('用户名至少 2 位', 'error')
  if (newUser.password.length < 4) return toast('密码至少 4 位', 'error')
  creatingUser.value = true
  try {
    await api('/users', { method: 'POST', body: { username: uname, password: newUser.password, role: newUser.role } })
    toast(`已创建${newUser.role === 'admin' ? '管理员' : '普通'}账号「${uname}」`, 'success')
    newUser.username = ''
    newUser.password = ''
    newUser.role = 'user'
    await loadUsers()
  } finally {
    creatingUser.value = false
  }
}

function openUserEdit(u) {
  editingUser.value = u
  editForm.role = u.role
  editForm.password = ''
}

async function saveUserEdit() {
  if (!editingUser.value) return
  await api(`/users/${encodeURIComponent(editingUser.value.username)}`, {
    method: 'PUT',
    body: { role: editForm.role, password: editForm.password || null },
  })
  toast(`已更新账号「${editingUser.value.username}」`, 'success')
  editingUser.value = null
  await loadUsers()
}

async function removeUser(u) {
  if (!confirm(`确定删除账号「${u.username}」？`)) return
  await api(`/users/${encodeURIComponent(u.username)}`, { method: 'DELETE' })
  toast(`已删除账号「${u.username}」`, 'success')
  await loadUsers()
}

async function saveWeather(clear = false) {
  weatherSaving.value = true
  try {
    const city = clear ? '' : weatherCity.value.trim()
    const r = await api('/settings/weather', { method: 'PUT', body: { city } })
    weatherCity.value = r.city || ''
    weatherData.value = r.enabled ? r : null
    toast(r.enabled ? `已获取「${r.name || r.city}」实时天气` : '已清除内置城市天气', 'success')
  } finally {
    weatherSaving.value = false
  }
}

async function savePwd() {
  if (!pwd.old_password || !pwd.new_password) return toast('请填写完整', 'error')
  if (pwd.new_password.length < 6) return toast('新密码至少 6 位', 'error')
  if (pwd.new_password !== pwd.confirm) return toast('两次输入的新密码不一致', 'error')
  saving.value = true
  try {
    const r = await api('/auth/password', {
      method: 'POST',
      body: { old_password: pwd.old_password, new_password: pwd.new_password, new_username: pwd.new_username },
    })
    store.user = r.username
    store.defaultPassword = false
    pwd.old_password = pwd.new_password = pwd.confirm = ''
    toast('账号密码已更新', 'success')
    await loadUsers()
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  const tasks = [
    api('/health', { silent: true }).catch(() => ({})),
    api('/weather', { silent: true }).catch(() => null),
  ]
  const [h, w] = await Promise.all(tasks)
  health.value = h || {}
  if (w?.city) weatherCity.value = w.city
  if (w?.enabled && !w?.error) weatherData.value = w
  await loadUsers()
})
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1>系统设置</h1>
        <div class="sub">
          当前登录：{{ store.user }} ·
          <span class="tag" :class="isAdmin ? 'info' : 'ok'">{{ isAdmin ? '管理员' : '普通账号（仅控制设备）' }}</span>
        </div>
      </div>
    </div>

    <div v-if="store.defaultPassword" class="banner warn">
      当前仍在使用默认管理员密码 admin，建议在下方修改密码以保障安全。
    </div>

    <div class="grid grid-2">
      <!-- 内置 WireGuard 远程安全访问（仅管理员可见，跨两栏） -->
      <WireGuardCard v-if="isAdmin" />

      <!-- 账号与权限管理（仅管理员可见） -->
      <div v-if="isAdmin" class="card">
        <div class="row mb">
          <h3>账号与权限管理</h3>
          <div class="spacer"></div>
          <span class="small muted">普通账号仅可查看与控制设备，不可增删设备</span>
        </div>

        <form class="user-add-row mb" @submit.prevent="addUser">
          <input v-model="newUser.username" class="input" placeholder="新用户名" autocomplete="off" />
          <input v-model="newUser.password" type="password" class="input" placeholder="初始密码（≥4位）" autocomplete="new-password" />
          <select v-model="newUser.role" class="select">
            <option value="user">普通账号</option>
            <option value="admin">管理员</option>
          </select>
          <button class="btn btn-primary" type="submit" :disabled="creatingUser">
            <Icon name="plus" :size="14" /> 添加
          </button>
        </form>

        <div class="user-list">
          <div v-for="u in users" :key="u.username" class="user-item">
            <div class="row" style="gap: 8px; min-width: 0">
              <b class="ellipsis">{{ u.username }}</b>
              <span class="pill" :class="u.role === 'admin' ? 'info' : 'ok'">
                {{ u.role === 'admin' ? '管理员' : '普通账号' }}
              </span>
              <span v-if="u.username === store.user" class="small muted">当前</span>
            </div>
            <div class="row" style="gap: 6px">
              <button class="btn btn-sm" @click="openUserEdit(u)">编辑</button>
              <button v-if="u.username !== store.user" class="btn btn-sm btn-danger" @click="removeUser(u)">删除</button>
            </div>
          </div>
        </div>
      </div>

      <!-- 城市天气设置（仅管理员） -->
      <form v-if="isAdmin" class="card" @submit.prevent="saveWeather(false)">
        <h3 class="mb">城市天气</h3>
        <div class="small muted mb">输入任意城市名（含县/区/旗，如「北京」「上海」「杭州」），即可在首页常驻显示实时天气与 4 日预报。</div>
        <div class="field">
          <label>城市名称（留空关闭内置天气）</label>
          <div class="row" style="gap: 8px">
            <input v-model="weatherCity" class="input" placeholder="例如：北京、上海、杭州" />
            <button class="btn btn-primary" type="submit" :disabled="weatherSaving" style="flex-shrink: 0">
              {{ weatherSaving ? '获取中…' : '保存并获取' }}
            </button>
            <button v-if="weatherCity || weatherData" class="btn btn-ghost" type="button" :disabled="weatherSaving"
              style="flex-shrink: 0" @click="saveWeather(true)">清除</button>
          </div>
        </div>
        <div v-if="weatherData" class="row" style="margin-top: 12px; padding: 12px 14px; border-radius: 14px; background: var(--lg-field-fill); gap: 14px">
          <div>
            <div style="font-size: 24px; font-weight: 700" class="mono">{{ weatherData.temp }}°C</div>
            <div class="small muted">{{ weatherData.name }} · {{ weatherData.text }}</div>
          </div>
          <div class="spacer"></div>
          <div class="small text2 mono" style="text-align: right; line-height: 1.7">
            <div>体感 {{ weatherData.feels_like }}°C · 湿度 {{ weatherData.humidity }}%</div>
            <div>今日 {{ weatherData.today_min }}°C ~ {{ weatherData.today_max }}°C · 风速 {{ weatherData.wind_kmh }} km/h</div>
          </div>
        </div>
      </form>

      <!-- 修改当前账号密码 -->
      <form class="card" @submit.prevent="savePwd">
        <h3 class="mb">修改我的账号与密码</h3>
        <div class="field"><label>用户名</label><input v-model="pwd.new_username" class="input" /></div>
        <div class="field"><label>原密码</label><input v-model="pwd.old_password" type="password" class="input" /></div>
        <div class="field"><label>新密码（至少 6 位）</label><input v-model="pwd.new_password" type="password" class="input" /></div>
        <div class="field"><label>确认新密码</label><input v-model="pwd.confirm" type="password" class="input" /></div>
        <button class="btn btn-primary" :disabled="saving">{{ saving ? '保存中…' : '保存修改' }}</button>
      </form>

      <!-- 关于 -->
      <div class="card">
        <h3 class="mb">关于 HomeWatch</h3>
        <div class="kv">
          <span>版本</span><span class="mono">v{{ health.version || '0.1.0' }}</span>
          <span>当前用户</span><span class="mono">{{ store.user }}（{{ isAdmin ? '管理员' : '普通账号' }}）</span>
          <span v-if="health.https_port">HTTPS 语音对讲端口</span>
          <span v-if="health.https_port" class="mono">{{ health.https_port }}</span>
          <span>数据存储</span><span>SQLite（所有设备密码均使用 Fernet 加密存储）</span>
          <span v-if="isAdmin">API 文档</span>
          <span v-if="isAdmin"><a href="/api/docs" target="_blank">/api/docs</a></span>
        </div>
      </div>
    </div>

    <!-- 编辑用户弹窗 -->
    <Modal v-if="editingUser" :title="`编辑账号 · ${editingUser.username}`" width="420px" @close="editingUser = null">
      <div class="field">
        <label>账号权限</label>
        <select v-model="editForm.role" class="select">
          <option value="user">普通账号（仅查看与控制设备，不可删减设备）</option>
          <option value="admin">管理员（全部管理权限）</option>
        </select>
      </div>
      <div class="field">
        <label>重置密码（留空则不修改）</label>
        <input v-model="editForm.password" type="password" class="input" placeholder="输入新密码（≥4位）" />
      </div>
      <template #foot>
        <button class="btn btn-ghost" @click="editingUser = null">取消</button>
        <button class="btn btn-primary" @click="saveUserEdit">保存</button>
      </template>
    </Modal>
  </div>
</template>

<style scoped>
.user-add-row {
  display: grid; grid-template-columns: 1fr 1.1fr 104px auto; gap: 8px; align-items: center;
}
@media (max-width: 680px) { .user-add-row { grid-template-columns: 1fr 1fr; } }
.user-list { display: flex; flex-direction: column; gap: 8px; }
.user-item {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  padding: 10px 12px; border-radius: 14px; background: var(--lg-field-fill);
}
</style>
