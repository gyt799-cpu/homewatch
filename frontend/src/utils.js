export function fmtBytes(v, digits = 1) {
  if (v == null || isNaN(v)) return '-'
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
  let i = 0
  v = Number(v)
  while (Math.abs(v) >= 1024 && i < units.length - 1) {
    v /= 1024
    i++
  }
  return `${v.toFixed(i === 0 ? 0 : digits)} ${units[i]}`
}

export function fmtRate(v) {
  if (v == null || isNaN(v)) return '-'
  return fmtBytes(v) + '/s'
}

/** 网速通常用 bit 表示 */
export function fmtBits(v) {
  if (v == null || isNaN(v)) return '-'
  let b = Number(v) * 8
  const units = ['bps', 'Kbps', 'Mbps', 'Gbps']
  let i = 0
  while (b >= 1000 && i < units.length - 1) {
    b /= 1000
    i++
  }
  return `${b.toFixed(i === 0 ? 0 : 1)} ${units[i]}`
}

export function fmtUptime(sec) {
  if (sec == null || isNaN(sec)) return '-'
  sec = Number(sec)
  const d = Math.floor(sec / 86400)
  const h = Math.floor((sec % 86400) / 3600)
  const m = Math.floor((sec % 3600) / 60)
  if (d > 0) return `${d}天${h}小时`
  if (h > 0) return `${h}小时${m}分`
  return `${m}分钟`
}

export function fmtTime(ts, withDate = true) {
  if (!ts) return '-'
  const ms = ts > 1e12 ? ts : ts * 1000
  const d = new Date(ms)
  const p = (n) => String(n).padStart(2, '0')
  const t = `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
  return withDate ? `${d.getMonth() + 1}-${p(d.getDate())} ${t}` : t
}

export function fmtAgo(ts) {
  if (!ts) return '-'
  const s = Math.floor(Date.now() / 1000 - ts)
  if (s < 5) return '刚刚'
  if (s < 60) return `${s}秒前`
  if (s < 3600) return `${Math.floor(s / 60)}分钟前`
  if (s < 86400) return `${Math.floor(s / 3600)}小时前`
  return `${Math.floor(s / 86400)}天前`
}

export function fmtNum(v, unit = '', digits = 1) {
  if (v == null || isNaN(v)) return '-'
  const n = Number(v)
  if (unit === 'B/s') return fmtRate(n)
  return (Number.isInteger(n) ? n : n.toFixed(digits)) + (unit ? ' ' + unit : '')
}

/** 根据百分比返回颜色等级 */
export function level(p, warn = 70, crit = 90) {
  if (p == null) return 'muted'
  if (p >= crit) return 'crit'
  if (p >= warn) return 'warn'
  return 'ok'
}

export function tempLevel(t) {
  return level(t, 65, 80)
}

export const LABEL_ZH = {
  person: '人', car: '汽车', dog: '狗', cat: '猫', bicycle: '自行车', motorcycle: '摩托车',
  bird: '鸟', package: '包裹', face: '人脸', license_plate: '车牌', bus: '公交', truck: '卡车',
}
