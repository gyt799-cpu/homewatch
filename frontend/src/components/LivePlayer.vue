<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Icon from './Icon.vue'
import CamImage from './CamImage.vue'
import FrigatePlayback from './FrigatePlayback.vue'

const props = defineProps({
  deviceId: [Number, String],
  camera: String,
  stream: String,
  streams: { type: Array, default: () => [] },
  cameras: { type: Array, default: () => [] },
  online: { type: Boolean, default: true },
  httpsPort: { type: Number, default: 8443 },
})
const emit = defineEmits(['select-camera', 'close'])

const viewTab = ref('live') // 'live' | 'playback'

// ---------- 实时直播（WebRTC + 双向语音对讲） ----------
const videoEl = ref(null)
const mode = ref('webrtc') // 'webrtc' | 'mjpeg'
const status = ref('connecting') // 'connecting' | 'live' | 'error'
const statusMsg = ref('正在建立 WebRTC 实时连接…')
const muted = ref(true) // 默认静音确保手机/桌面浏览器 100% 自动出画面，不触发自动播放拦截
const talking = ref(false)
const talkPending = ref(false)
const talkHint = ref('')
const micLevel = ref(0)
const needHttpsTip = ref(false)
const hasRemoteAudio = ref(false)

const streamOptions = computed(() => {
  const arr = props.streams?.length ? props.streams : [props.stream || props.camera]
  return [...new Set(arr.filter(Boolean))]
})
const activeStream = ref(props.stream || props.camera)

const httpsUrl = computed(() => {
  const port = props.httpsPort || 8443
  return `https://${location.hostname}:${port}${location.pathname}${location.search}`
})

let pc = null
let ws = null
let micStream = null
let audioCtx = null
let rafId = null
let connectTimer = null
let pendingCandidates = []
let closed = false

function cleanupRtc() {
  clearTimeout(connectTimer)
  pendingCandidates = []
  if (ws) {
    try { ws.onclose = null; ws.onerror = null; ws.onmessage = null; ws.close() } catch {}
    ws = null
  }
  if (pc) {
    try { pc.ontrack = null; pc.onicecandidate = null; pc.onconnectionstatechange = null; pc.close() } catch {}
    pc = null
  }
  if (videoEl.value) videoEl.value.srcObject = null
}

function stopMic() {
  if (rafId) { cancelAnimationFrame(rafId); rafId = null }
  if (audioCtx) { try { audioCtx.close() } catch {}; audioCtx = null }
  if (micStream) {
    micStream.getTracks().forEach((t) => { try { t.stop() } catch {} })
    micStream = null
  }
  micLevel.value = 0
  talking.value = false
  talkPending.value = false
}

function startLevelMeter(stream) {
  try {
    const AC = window.AudioContext || window.webkitAudioContext
    if (!AC) return
    audioCtx = new AC()
    const src = audioCtx.createMediaStreamSource(stream)
    const analyser = audioCtx.createAnalyser()
    analyser.fftSize = 256
    src.connect(analyser)
    const buf = new Uint8Array(analyser.frequencyBinCount)
    const tick = () => {
      if (!talking.value) return
      analyser.getByteTimeDomainData(buf)
      let sum = 0
      for (let i = 0; i < buf.length; i++) {
        const v = (buf[i] - 128) / 128
        sum += v * v
      }
      micLevel.value = Math.min(100, Math.round(Math.sqrt(sum / buf.length) * 320))
      rafId = requestAnimationFrame(tick)
    }
    tick()
  } catch {}
}

function checkBackchannelAccepted(answerSdp) {
  const sections = answerSdp.split(/\r?\nm=/)
  for (let i = 1; i < sections.length; i++) {
    const sec = sections[i]
    if (!sec.startsWith('audio ')) continue
    const firstLine = sec.split(/\r?\n/, 1)[0]
    const port = Number(firstLine.split(' ')[1])
    if (port > 0 && /(?:^|\n)a=(recvonly|sendrecv)\b/.test(sec)) return true
  }
  return false
}

async function connectWebRTC(withMic = false) {
  if (viewTab.value !== 'live') return
  cleanupRtc()
  mode.value = 'webrtc'
  status.value = 'connecting'
  statusMsg.value = withMic ? '正在开启双向语音对讲…' : '正在建立 WebRTC 实时连接…'
  talkHint.value = ''
  hasRemoteAudio.value = false

  const targetStream = activeStream.value || props.camera
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
  const wsUrl = `${proto}//${location.host}/api/frigate/${props.deviceId}/webrtc/ws?src=${encodeURIComponent(targetStream)}`

  const remoteStream = new MediaStream()
  pc = new RTCPeerConnection({ iceServers: [] })

  pc.addTransceiver('video', { direction: 'recvonly' })
  pc.addTransceiver('audio', { direction: 'recvonly' })
  if (withMic && micStream) {
    for (const track of micStream.getAudioTracks()) {
      pc.addTransceiver(track, { direction: 'sendonly' })
    }
  }

  pc.ontrack = (ev) => {
    if (ev.track.kind === 'audio') hasRemoteAudio.value = true
    remoteStream.addTrack(ev.track)
    const el = videoEl.value
    if (el) {
      if (el.srcObject !== remoteStream) el.srcObject = remoteStream
      el.muted = muted.value
      el.play().catch(() => {
        muted.value = true
        el.muted = true
        el.play().catch(() => {})
      })
    }
    status.value = 'live'
    statusMsg.value = ''
    clearTimeout(connectTimer)
  }

  pc.onicecandidate = (ev) => {
    if (ev.candidate && ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: 'webrtc/candidate', value: ev.candidate.candidate }))
    }
  }

  pc.onconnectionstatechange = () => {
    if (!pc || closed || viewTab.value !== 'live') return
    if (pc.connectionState === 'connected') {
      status.value = 'live'
      statusMsg.value = ''
      talkPending.value = false
      clearTimeout(connectTimer)
    } else if (pc.connectionState === 'failed' || pc.connectionState === 'disconnected') {
      if (withMic) {
        talkHint.value = '对讲连接中断，请点击重试'
        stopMic()
      } else if (status.value !== 'live') {
        fallbackMjpeg('WebRTC 连接失败，已自动切换为 MJPEG 画面')
      }
    }
  }

  ws = new WebSocket(wsUrl)

  ws.onopen = async () => {
    if (!pc || closed) return
    try {
      const offer = await pc.createOffer()
      await pc.setLocalDescription(offer)
      ws.send(JSON.stringify({ type: 'webrtc/offer', value: offer.sdp }))
    } catch (e) {
      fallbackMjpeg('创建 WebRTC 协商失败：' + e.message)
    }
  }

  ws.onmessage = async (ev) => {
    if (!pc || closed) return
    let msg
    try { msg = JSON.parse(ev.data) } catch { return }

    if (msg.type === 'webrtc/answer' && msg.value) {
      try {
        await pc.setRemoteDescription({ type: 'answer', sdp: msg.value })
        for (const cand of pendingCandidates) {
          await pc.addIceCandidate({ candidate: cand, sdpMid: '0' }).catch(() => {})
        }
        pendingCandidates = []
        if (withMic) {
          talkPending.value = false
          if (!checkBackchannelAccepted(msg.value)) {
            talkHint.value = '已连接，但该摄像头流未声明双向音频通道（需在 Frigate go2rtc 配置支持回传音频）'
          }
        }
      } catch (e) {
        if (withMic) {
          talkHint.value = '语音协商失败：' + e.message
          stopMic()
        } else {
          fallbackMjpeg('WebRTC 应答异常：' + e.message)
        }
      }
    } else if (msg.type === 'webrtc/candidate' && msg.value) {
      if (pc.remoteDescription) {
        pc.addIceCandidate({ candidate: msg.value, sdpMid: '0' }).catch(() => {})
      } else {
        pendingCandidates.push(msg.value)
      }
    } else if (msg.type === 'error') {
      if (withMic) {
        talkHint.value = msg.value || '开启对讲失败'
        stopMic()
      } else {
        fallbackMjpeg(msg.value || 'Frigate WebRTC 不可用，已切换为 MJPEG')
      }
    }
  }

  ws.onerror = () => {
    if (withMic) {
      talkHint.value = 'WebRTC 信令连接失败'
      stopMic()
    } else if (status.value !== 'live') {
      fallbackMjpeg('WebRTC 信令连接失败，已切换为 MJPEG 画面')
    }
  }

  connectTimer = setTimeout(() => {
    if (closed || status.value === 'live' || viewTab.value !== 'live') return
    if (withMic) {
      talkHint.value = '对讲连接超时，请确认 Frigate 8555 WebRTC 端口可访问'
      stopMic()
      connectWebRTC(false)
    } else {
      fallbackMjpeg('WebRTC 连接超时，已切换为 MJPEG 画面')
    }
  }, 8000)
}

function fallbackMjpeg(reason) {
  cleanupRtc()
  mode.value = 'mjpeg'
  status.value = 'error'
  statusMsg.value = reason || ''
}

function toggleMute() {
  muted.value = !muted.value
  if (videoEl.value) {
    videoEl.value.muted = muted.value
    if (!muted.value) videoEl.value.play().catch(() => {})
  }
}

async function toggleTalk() {
  needHttpsTip.value = false
  talkHint.value = ''

  if (talking.value) {
    stopMic()
    connectWebRTC(false)
    return
  }

  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    needHttpsTip.value = true
    return
  }

  talkPending.value = true
  try {
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      video: false,
    })
  } catch (e) {
    talkPending.value = false
    if (e.name === 'NotAllowedError') talkHint.value = '麦克风权限被拒绝，请在浏览器地址栏允许麦克风访问'
    else if (e.name === 'NotFoundError') talkHint.value = '未检测到可用的麦克风设备'
    else talkHint.value = '无法打开麦克风：' + (e.message || e.name)
    return
  }

  talking.value = true
  muted.value = false
  if (videoEl.value) videoEl.value.muted = false
  startLevelMeter(micStream)
  connectWebRTC(true)
}

function switchStream(s) {
  activeStream.value = s
  connectWebRTC(talking.value)
}

function switchTab(t) {
  if (viewTab.value === t) return
  viewTab.value = t
  if (t === 'playback') {
    stopMic()
    cleanupRtc()
  } else {
    connectWebRTC(false)
  }
}

onMounted(() => {
  closed = false
  activeStream.value = props.stream || props.camera
  connectWebRTC(false)
})

onBeforeUnmount(() => {
  closed = true
  stopMic()
  cleanupRtc()
})

watch(() => [props.deviceId, props.camera, props.stream], () => {
  stopMic()
  activeStream.value = props.stream || props.camera
  if (viewTab.value === 'live') connectWebRTC(false)
})
</script>

<template>
  <div class="lp">
    <!-- 顶部 Apple 分段模式切换：实时直播 / 历史回放 -->
    <div class="row" style="justify-content: space-between; flex-wrap: wrap">
      <div class="tabs" style="margin-bottom: 0">
        <button :class="{ active: viewTab === 'live' }" @click="switchTab('live')">实时直播</button>
        <button :class="{ active: viewTab === 'playback' }" @click="switchTab('playback')">历史回放</button>
      </div>
    </div>

    <!-- 实时直播模式 -->
    <div class="lp-stage">
      <template v-if="mode === 'webrtc'">
        <video ref="videoEl" class="lp-video" autoplay playsinline webkit-playsinline="true"
          x5-playsinline="true" x5-video-player-type="h5" disableremoteplayback disablepictureinpicture
          :muted="muted" @click="muted && toggleMute()" />
        <div v-if="status === 'connecting'" class="lp-overlay">
          <div class="lp-spin"></div>
          <span>{{ statusMsg }}</span>
        </div>
        <div class="lp-badges">
          <span class="lp-pill" :class="status === 'live' ? 'ok' : ''">
            <span class="dot" :class="status === 'live' ? 'ok' : ''"></span>
            WebRTC {{ status === 'live' ? '实时' : '连接中' }}
          </span>
          <span v-if="talking" class="lp-pill talk">
            <span class="pulse-dot"></span> 正在对讲
          </span>
        </div>
      </template>
      <template v-else>
        <CamImage :device-id="deviceId" :camera="camera" :online="online" live :h="720" />
      </template>
    </div>

    <div class="lp-bar">
      <button v-if="mode === 'webrtc'" class="btn btn-sm" :class="{ 'btn-primary': !muted }" @click="toggleMute">
        <Icon :name="muted ? 'volumeOff' : 'volume'" :size="15" />
        {{ muted ? '开启声音' : '声音已开' }}
      </button>

      <button class="btn btn-sm talk-btn" :class="{ active: talking }" :disabled="talkPending" @click="toggleTalk">
        <Icon :name="talking ? 'mic' : 'micOff'" :size="15" />
        {{ talkPending ? '连接对讲中…' : talking ? '结束对讲' : '开始语音对讲' }}
      </button>

      <div v-if="talking" class="mic-meter" title="麦克风实时音量">
        <div class="mic-fill" :style="{ width: Math.max(8, micLevel) + '%' }"></div>
      </div>

      <div class="spacer"></div>

      <select v-if="streamOptions.length > 1" :value="activeStream" class="select lp-sel"
        @change="(e) => switchStream(e.target.value)">
        <option v-for="s in streamOptions" :key="s" :value="s">{{ s }}</option>
      </select>

      <button v-if="mode === 'mjpeg'" class="btn btn-ghost btn-sm" @click="connectWebRTC(false)">
        <Icon name="refresh" :size="13" /> 切换 WebRTC
      </button>
      <button v-else class="btn btn-ghost btn-sm" @click="fallbackMjpeg('已手动切换为兼容 MJPEG 模式')">
        MJPEG 兼容
      </button>
    </div>

    <div v-if="needHttpsTip" class="lp-tip warn">
      <div>
        <b>浏览器安全限制：当前为 HTTP 访问，无法调用麦克风</b>
        <div class="small" style="margin-top: 2px">
          HomeWatch 已内置 HTTPS 服务（端口 {{ httpsPort || 8443 }}），点击右侧按钮切换后即可实时语音对讲（首次访问自签名证书点「高级 → 继续前往」即可）。
        </div>
      </div>
      <a class="btn btn-primary btn-sm" :href="httpsUrl" style="flex-shrink: 0">切换 HTTPS 对讲</a>
    </div>
    <div v-else-if="talkHint" class="lp-tip">{{ talkHint }}</div>
    <div v-else-if="mode === 'mjpeg' && statusMsg" class="lp-tip">{{ statusMsg }}</div>

    <!-- 全屏 / 影院级仿 Frigate 历史回放层（手机端 100dvh 满屏竖向时间轴，桌面端左视频右竖轴） -->
    <Teleport to="body">
      <div v-if="viewTab === 'playback'" class="fp-modal-mask" @mousedown.self="switchTab('live')">
        <div class="fp-modal-box">
          <FrigatePlayback
            :device-id="deviceId"
            :camera="camera"
            :cameras="cameras"
            @switch-live="switchTab('live')"
            @select-camera="(name) => emit('select-camera', name)"
            @close="emit('close')"
          />
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.lp { display: flex; flex-direction: column; gap: 10px; }
.lp-stage {
  position: relative; width: 100%; aspect-ratio: 16 / 9;
  background: #020617; border-radius: 14px; overflow: hidden;
}
.lp-video { width: 100%; height: 100%; object-fit: contain; display: block; background: #000; }
.lp-overlay {
  position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 10px; background: rgba(2, 6, 23, 0.72); color: #e2e8f0; font-size: 13px;
}
.lp-spin {
  width: 26px; height: 26px; border-radius: 50%;
  border: 2.5px solid rgba(255, 255, 255, 0.22); border-top-color: #38bdf8;
  animation: lp-rot 0.8s linear infinite;
}
@keyframes lp-rot { to { transform: rotate(360deg); } }

.lp-badges {
  position: absolute; top: 10px; left: 10px; z-index: 3;
  display: flex; align-items: center; gap: 6px;
}
.lp-pill {
  display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px;
  background: rgba(15, 23, 42, 0.7); color: #e2e8f0; font-size: 11.5px; backdrop-filter: blur(8px);
}
.lp-pill.talk { background: rgba(229, 72, 77, 0.9); color: #fff; font-weight: 600; }
.pulse-dot {
  width: 7px; height: 7px; border-radius: 50%; background: #fff;
  animation: lp-pulse 1s ease-in-out infinite;
}
@keyframes lp-pulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.4; transform: scale(0.75); } }

.lp-bar {
  display: flex; align-items: center; flex-wrap: wrap; gap: 8px;
  padding: 8px 10px; border-radius: 14px; background: var(--lg-field-fill); border: 1px solid var(--border-subtle);
}
.talk-btn.active {
  background: var(--crit); border-color: var(--crit); color: #fff;
  box-shadow: 0 3px 12px rgba(229, 72, 77, 0.35);
}
.mic-meter {
  width: 72px; height: 8px; border-radius: 999px; background: var(--border-subtle); overflow: hidden;
}
.mic-fill {
  height: 100%; border-radius: 999px;
  background: linear-gradient(90deg, #30b958, #f5a524, #e5484d);
  transition: width 0.08s linear;
}
.lp-sel { height: 28px; width: auto; min-width: 110px; font-size: 12px; padding: 0 8px; }
.lp-tip {
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  padding: 10px 12px; border-radius: 12px; font-size: 12.5px;
  background: var(--lg-field-fill); border: 1px solid var(--border-subtle); color: var(--text2);
}
.lp-tip.warn {
  background: rgba(245, 165, 36, 0.12); border-color: rgba(245, 165, 36, 0.35); color: var(--text);
}
</style>

<style>
/* 全屏/影院级回放容器（Teleport 到 body，避免被外层 Modal 宽度与内边距束缚） */
.fp-modal-mask {
  position: fixed; inset: 0; z-index: 220;
  display: flex; align-items: center; justify-content: center;
  background: rgba(10, 14, 24, 0.56);
  backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px);
  padding: 16px;
}
.fp-modal-box {
  width: min(1180px, 96vw); height: min(86vh, 760px);
  border-radius: 22px; padding: 14px 16px;
  background: var(--panel-solid); border: 1px solid var(--border);
  box-shadow: var(--shadow-lg);
  display: flex; flex-direction: column; overflow: hidden;
}
@media (max-width: 860px) {
  .fp-modal-mask { padding: 0; background: var(--panel-solid); }
  .fp-modal-box {
    width: 100vw; height: 100dvh; max-width: 100vw; max-height: 100dvh;
    border-radius: 0; border: none; box-shadow: none;
    padding: max(8px, env(safe-area-inset-top)) 10px max(10px, env(safe-area-inset-bottom));
  }
}
</style>
