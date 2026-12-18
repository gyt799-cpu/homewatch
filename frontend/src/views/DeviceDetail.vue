<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import Icon from '../components/Icon.vue'
import FnosDetail from '../components/details/FnosDetail.vue'
import IkuaiDetail from '../components/details/IkuaiDetail.vue'
import FrigateDetail from '../components/details/FrigateDetail.vue'
import HaDetail from '../components/details/HaDetail.vue'
import { api, driverOf, store } from '../api'
import { fmtAgo } from '../utils'

const props = defineProps({ id: [Number, String] })
const router = useRouter()
const dev = ref(null)
const loading = ref(true)
const refreshing = ref(false)
let timer

const DETAIL = { fnos: FnosDetail, ikuai: IkuaiDetail, frigate: FrigateDetail, homeassistant: HaDetail }
const drv = computed(() => driverOf(dev.value?.type))

async function load(manual = false) {
  if (manual) {
    refreshing.value = true
    await api(`/devices/${props.id}/refresh`, { method: 'POST', silent: true }).catch(() => {})
    await new Promise((r) => setTimeout(r, 600))
  }
  try {
    dev.value = await api(`/devices/${props.id}/state`, { silent: !manual })
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

onMounted(() => {
  load()
  timer = setInterval(() => { if (!document.hidden) load() }, 5000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <div class="page">
    <div class="page-head">
      <button class="btn btn-icon" @click="router.push('/')"><Icon name="back" :size="16" /></button>
      <div v-if="dev">
        <div class="row">
          <h1>{{ dev.name }}</h1>
          <span class="dot" :class="dev.online === true ? 'ok' : dev.online === false ? 'crit' : ''"></span>
          <span class="tag info">{{ drv?.label }}</span>
        </div>
        <div class="sub mono">
          {{ dev.url }} · {{ dev.updated_at ? fmtAgo(dev.updated_at) + '更新' : '等待采集' }}
          <template v-if="dev.latency_ms != null"> · {{ dev.latency_ms }}ms</template>
        </div>
      </div>
      <div class="spacer"></div>
      <button class="btn btn-sm" :disabled="refreshing" @click="load(true)">
        <Icon name="refresh" :size="14" :class="{ spin: refreshing }" /> 立即刷新
      </button>
      <button v-if="store.role === 'admin'" class="btn btn-sm" @click="router.push('/devices')">管理设备</button>
    </div>

    <div v-if="loading" class="empty">加载中…</div>
    <div v-else-if="!dev" class="card empty">设备不存在</div>
    <template v-else>
      <div v-if="dev.online === false" class="banner crit">设备当前离线：{{ dev.error }}</div>
      <component :is="DETAIL[dev.type]" :dev="dev" @refresh="load(true)" />
    </template>
  </div>
</template>
