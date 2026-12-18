import { reactive } from 'vue'
import router from './router'

export const store = reactive({
  user: null,
  role: 'admin',
  defaultPassword: false,
  meta: null,
  toasts: [],
})

export function toast(msg, type = 'info') {
  const id = Math.random()
  store.toasts.push({ id, msg, type })
  setTimeout(() => {
    const i = store.toasts.findIndex((t) => t.id === id)
    if (i >= 0) store.toasts.splice(i, 1)
  }, 3500)
}

export async function api(path, { method = 'GET', body, silent = false } = {}) {
  const opt = { method, headers: {}, credentials: 'same-origin' }
  if (body !== undefined) {
    opt.headers['Content-Type'] = 'application/json'
    opt.body = JSON.stringify(body)
  }
  let res
  try {
    res = await fetch('/api' + path, opt)
  } catch (e) {
    if (!silent) toast('网络错误：' + e.message, 'error')
    throw e
  }
  if (res.status === 401 && !path.startsWith('/auth/login')) {
    store.user = null
    store.role = 'user'
    if (router.currentRoute.value.name !== 'login') {
      router.replace({ name: 'login', query: { next: router.currentRoute.value.fullPath } })
    }
    throw new Error('未登录')
  }
  const data = res.headers.get('content-type')?.includes('json') ? await res.json() : await res.text()
  if (!res.ok) {
    let msg = data?.detail ?? data
    if (Array.isArray(msg)) msg = msg.map((d) => `${d.loc?.slice(-1)[0]}: ${d.msg}`).join('; ')
    if (!silent) toast(String(msg), 'error')
    throw new Error(msg)
  }
  return data
}

export async function loadMeta(force = false) {
  if (!store.meta || force) store.meta = await api('/meta')
  return store.meta
}

export function driverOf(type) {
  return store.meta?.drivers.find((d) => d.type === type)
}
