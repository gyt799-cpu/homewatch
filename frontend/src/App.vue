<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Icon from './components/Icon.vue'
import { api, store } from './api'

const route = useRoute()
const router = useRouter()
const isPublic = computed(() => route.meta.public)
const theme = ref(localStorage.getItem('hw_theme') || 'light')

function applyTheme(t) {
  theme.value = t
  localStorage.setItem('hw_theme', t)
  document.documentElement.setAttribute('data-theme', t)
}

function toggleTheme() {
  applyTheme(theme.value === 'light' ? 'dark' : 'light')
}

onMounted(() => applyTheme(theme.value))

const allNav = [
  { to: '/', name: 'dashboard', label: '首页总览', icon: 'home', adminOnly: false },
  { to: '/devices', name: 'devices', label: '设备管理', icon: 'devices', adminOnly: true },
  { to: '/alerts', name: 'alerts', label: '告警通知', icon: 'bell', adminOnly: true },
  { to: '/settings', name: 'settings', label: '设置', icon: 'settings', adminOnly: false },
]
const nav = computed(() => allNav.filter((n) => !n.adminOnly || store.role === 'admin'))

function isActive(n) {
  return route.name === n.name || (n.name === 'dashboard' && route.name === 'device')
}

async function logout() {
  await api('/auth/logout', { method: 'POST' })
  store.user = null
  store.role = 'user'
  router.replace('/login')
}
</script>

<template>
  <div v-if="isPublic"><router-view /></div>
  <div v-else class="shell">
    <!-- 悬浮液态玻璃胶囊顶栏 -->
    <header class="topbar">
      <div class="topbar-inner">
        <router-link to="/" class="brand">
          <span class="brand-mark"><img src="/favicon.svg" width="22" height="22" alt="" /></span>
          <span class="brand-name">HomeWatch</span>
        </router-link>

        <nav class="topnav-glass">
          <router-link v-for="n in nav" :key="n.to" :to="n.to" class="nav-pill" :class="{ active: isActive(n) }">
            <Icon :name="n.icon" :size="15" />
            <span>{{ n.label }}</span>
            <span v-if="n.name === 'settings' && store.defaultPassword" class="nav-badge" title="建议修改默认密码"></span>
          </router-link>
        </nav>

        <div class="user-box">
          <button class="glass-ico" :title="theme === 'light' ? '切换深色外观' : '切换浅色外观'" @click="toggleTheme">
            <Icon :name="theme === 'light' ? 'moon' : 'sun'" :size="15" />
          </button>
          <button class="glass-ico" title="退出登录" @click="logout">
            <Icon name="logout" :size="15" />
          </button>
        </div>
      </div>
    </header>

    <main class="main">
      <router-view v-slot="{ Component }">
        <component :is="Component" :key="route.fullPath" />
      </router-view>
    </main>
  </div>

  <div class="toasts">
    <div v-for="t in store.toasts" :key="t.id" class="toast" :class="t.type">{{ t.msg }}</div>
  </div>
</template>

<style scoped>
.shell { min-height: 100vh; display: flex; flex-direction: column; }

.topbar {
  position: sticky; top: 0; z-index: 50;
  padding: 12px 22px 6px;
}
.topbar-inner {
  max-width: 1440px; margin: 0 auto;
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
}

.brand {
  display: inline-flex; align-items: center; gap: 9px; color: var(--text); flex-shrink: 0;
  padding: 5px 13px 5px 7px; border-radius: 999px;
  background: var(--panel);
  -webkit-backdrop-filter: blur(20px) saturate(180%);
  backdrop-filter: blur(20px) saturate(180%);
  border: 1px solid var(--border);
  box-shadow: var(--shadow);
  transition: transform var(--lg-duration-fast) var(--lg-spring-fast);
}
.brand:active { transform: scale(0.97); }
.brand-mark {
  width: 26px; height: 26px; border-radius: 50%; overflow: hidden;
  display: inline-flex; align-items: center; justify-content: center;
}
.brand-name { font-weight: 700; font-size: 14.5px; letter-spacing: -0.02em; }

/* 居中液态玻璃分段胶囊导航 */
.topnav-glass {
  position: relative;
  isolation: isolate;
  display: inline-flex; align-items: center; gap: 3px;
  padding: 4px; border-radius: 999px;
  background: var(--panel);
  -webkit-backdrop-filter: blur(24px) saturate(190%) brightness(1.04);
  backdrop-filter: blur(24px) saturate(190%) brightness(1.04);
  border: 1px solid var(--border);
  box-shadow: var(--shadow);
  overflow-x: auto; scrollbar-width: none;
}
.topnav-glass::-webkit-scrollbar { display: none; }
.topnav-glass::before {
  content: ''; position: absolute; inset: 0; border-radius: inherit; pointer-events: none;
  background: radial-gradient(240px circle at var(--lg-light-x, 50%) var(--lg-light-y, 0%), rgba(255, 255, 255, var(--lg-specular-strength)), transparent 65%);
}

.nav-pill {
  position: relative; z-index: 1;
  display: inline-flex; align-items: center; gap: 6px;
  padding: 6px 14px; border-radius: 999px;
  color: var(--text2); font-size: 13px; font-weight: 500; white-space: nowrap;
  transition: color 0.18s ease, background 0.22s var(--lg-ease-out), transform var(--lg-duration-fast) var(--lg-spring-fast);
}
.nav-pill:hover { color: var(--text); }
.nav-pill:active { transform: scale(0.96); }
.nav-pill.active {
  color: var(--text);
  background: var(--panel-solid);
  box-shadow: 0 3px 10px -3px rgba(var(--lg-shadow-color), 0.18), inset 0 1px 1px rgba(255, 255, 255, var(--lg-inner-highlight));
  font-weight: 600;
}
.nav-badge {
  width: 6px; height: 6px; border-radius: 50%; background: var(--warn);
  margin-left: -1px;
}

.user-box { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
.glass-ico {
  width: 36px; height: 36px; border-radius: 50%;
  border: 1px solid var(--border);
  background: var(--panel);
  -webkit-backdrop-filter: blur(20px) saturate(180%);
  backdrop-filter: blur(20px) saturate(180%);
  box-shadow: var(--shadow);
  color: var(--text2); cursor: pointer;
  display: inline-flex; align-items: center; justify-content: center;
  transition: transform var(--lg-duration-fast) var(--lg-spring-fast), color 0.15s, background 0.15s;
}
.glass-ico:hover { color: var(--text); background: var(--panel-solid); }
.glass-ico:active { transform: scale(0.93); }

.main { flex: 1; min-width: 0; }

@media (max-width: 720px) {
  .topbar { padding: 8px 12px 4px; }
  .brand-name { display: none; }
  .brand { padding: 5px; }
  .nav-pill { padding: 6px 10px; font-size: 12.5px; }
  .nav-pill span:not(.nav-badge) { display: none; }
}
</style>
