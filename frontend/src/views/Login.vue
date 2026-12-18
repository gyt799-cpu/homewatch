<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, store, loadMeta } from '../api'

const route = useRoute()
const router = useRouter()
const username = ref('admin')
const password = ref('')
const loading = ref(false)
const err = ref('')

async function submit() {
  loading.value = true
  err.value = ''
  try {
    const r = await api('/auth/login', { method: 'POST', body: { username: username.value, password: password.value }, silent: true })
    store.user = r.username
    store.role = r.role || 'admin'
    store.defaultPassword = r.default_password
    await loadMeta(true)
    router.replace(route.query.next || '/')
  } catch (e) {
    err.value = e.message
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="wrap-login">
    <form class="card login" @submit.prevent="submit">
      <div class="center mb">
        <img src="/favicon.svg" width="56" height="56" alt="" />
        <h1 style="margin-top: 10px; font-size: 22px">HomeWatch</h1>
        <div class="text2 small">家庭设备监视器 · 管理登录</div>
      </div>
      <div class="field"><label>用户名</label><input v-model="username" class="input" autocomplete="username" /></div>
      <div class="field"><label>密码</label><input v-model="password" type="password" class="input" autocomplete="current-password" autofocus /></div>
      <div v-if="err" class="banner crit">{{ err }}</div>
      <button class="btn btn-primary" style="width: 100%; height: 40px" :disabled="loading">{{ loading ? '登录中…' : '登 录' }}</button>
      <div class="muted small center" style="margin-top: 14px">管理员与家庭成员账号均可登录</div>
    </form>
  </div>
</template>

<style scoped>
.wrap-login { min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 20px; }
.login { width: 100%; max-width: 390px; padding: 34px 30px; border-radius: 26px; }
</style>
