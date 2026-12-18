import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import { api, store, loadMeta } from './api'
import './style.css'

// iOS 26 液态玻璃光源跟随引擎（参考 liquid-glass-ui light-source.js）
// 采用事件委托 + rAF 合批，自动追踪指针位置更新镜面高光 --lg-light-x / --lg-light-y
;(function initLiquidLight() {
  const SELECTOR = '.card, .l-card, .schip, .modal, .topnav-glass'
  let raf = null
  let lastEv = null

  function clamp(v, min, max) {
    return v < min ? min : v > max ? max : v
  }

  function flush() {
    raf = null
    const ev = lastEv
    if (!ev || !(ev.target instanceof Element)) return
    const el = ev.target.closest(SELECTOR)
    if (!el) return
    const rect = el.getBoundingClientRect()
    if (!rect.width || !rect.height) return
    const x = clamp(((ev.clientX - rect.left) / rect.width) * 100, -15, 115)
    const y = clamp(((ev.clientY - rect.top) / rect.height) * 100, -15, 115)
    el.style.setProperty('--lg-light-x', `${x.toFixed(1)}%`)
    el.style.setProperty('--lg-light-y', `${y.toFixed(1)}%`)
  }

  window.addEventListener('pointermove', (e) => {
    if (e.pointerType === 'touch') return
    lastEv = e
    if (raf == null) raf = requestAnimationFrame(flush)
  }, { passive: true })
})()

router.beforeEach(async (to) => {
  if (to.meta.public) return true
  if (!store.user) {
    try {
      const me = await api('/auth/me', { silent: true })
      store.user = me.username
      store.role = me.role || 'admin'
      store.defaultPassword = me.default_password
      await loadMeta()
    } catch {
      return { name: 'login', query: { next: to.fullPath } }
    }
  }
  if (to.meta.adminOnly && store.role !== 'admin') {
    return { name: 'dashboard' }
  }
  return true
})

createApp(App).use(router).mount('#app')
