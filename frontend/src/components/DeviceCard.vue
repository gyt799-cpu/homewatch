<script setup>
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import Icon from './Icon.vue'
import FnosBody from './cards/FnosBody.vue'
import IkuaiBody from './cards/IkuaiBody.vue'
import FrigateBody from './cards/FrigateBody.vue'
import HaBody from './cards/HaBody.vue'
import { driverOf } from '../api'
import { fmtAgo } from '../utils'

const props = defineProps({ dev: Object })
const emit = defineEmits(['refresh'])
const router = useRouter()
const BODY = { fnos: FnosBody, ikuai: IkuaiBody, frigate: FrigateBody, homeassistant: HaBody }
const drv = computed(() => driverOf(props.dev.type))
const status = computed(() => (props.dev.online == null ? 'muted' : props.dev.online ? 'ok' : 'crit'))
</script>

<template>
  <div class="card dcard" :class="'t-' + dev.type">
    <div class="card-head clickable" @click="router.push(`/device/${dev.id}`)">
      <div class="dicon"><Icon :name="drv?.icon" :size="18" /></div>
      <div style="min-width: 0; flex: 1">
        <div class="row"><h3 class="ellipsis">{{ dev.name }}</h3><span class="dot" :class="status"></span>
          <span v-if="dev.alerts" class="tag crit">{{ dev.alerts }} 告警</span></div>
        <div class="small muted ellipsis">{{ drv?.label }} · {{ dev.online == null ? '等待首次采集' : fmtAgo(dev.updated_at) }}
          <template v-if="dev.latency_ms != null"> · {{ dev.latency_ms }}ms</template></div>
      </div>
      <Icon name="external" :size="15" class="muted" />
    </div>
    <div v-if="!dev.enabled" class="empty">已停用</div>
    <div v-else-if="dev.online === false" class="banner crit" style="margin: 0">离线：{{ dev.error }}</div>
    <div v-else-if="dev.online == null" class="empty">采集中…</div>
    <component :is="BODY[dev.type]" v-else :dev="dev" @refresh="emit('refresh')" />
  </div>
</template>

<style scoped>
.clickable { cursor: pointer; }
.dicon { width: 36px; height: 36px; border-radius: 10px; display: flex; align-items: center; justify-content: center; flex-shrink: 0;
  background: linear-gradient(135deg, rgba(56, 189, 248, 0.2), rgba(129, 140, 248, 0.2)); color: var(--primary); }
.t-frigate .dicon { background: rgba(248, 113, 113, 0.15); color: #fca5a5; }
.t-homeassistant .dicon { background: rgba(56, 189, 248, 0.15); color: #7dd3fc; }
.t-ikuai .dicon { background: rgba(52, 211, 153, 0.15); color: #6ee7b7; }
.t-fnos .dicon { background: rgba(167, 139, 250, 0.15); color: #c4b5fd; }
.dcard { display: flex; flex-direction: column; }
</style>
