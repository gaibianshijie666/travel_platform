export function normalizeHost(value) {
  const host = String(value || '')
    .trim()
    .replace(/\/+$/, '')
    .replace(/\/api$/, '')
  const m = /^(https?):\/\/([a-z0-9.-]+)(?::([1-9]\d{0,4}))?$/i.exec(host)
  if (!m || +m[3] > 65535 || m[2].split('.').some((s) => !s || s.length > 63 || /^-|-$/.test(s)))
    throw new Error('请输入服务根地址，如 https://travel.example.org')
  if (m[1].toLowerCase() === 'http') {
    const local =
      /^(localhost|127\.0\.0\.1|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)$/
    if (!local.test(m[2]) || m[2].split('.').some((part) => +part > 255))
      throw new Error('公网服务器必须使用 HTTPS')
  }
  return host.toLowerCase()
}
export function shift(iso, days) {
  const date = new Date(iso + 'T12:00:00Z')
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}
export function query(path, args) {
  const pairs = Object.entries(args).filter(([, v]) => v !== '' && v != null)
  return path + '?' + pairs.map(([k, v]) => encodeURIComponent(k) + '=' + encodeURIComponent(v)).join('&')
}
export function defaults(form) {
  const { city, days, people, pace, interests } = form
  return {
    city,
    days: Number(days),
    people: Number(people),
    pace,
    interests: [...interests],
    budget: form.budget === '' || form.budget == null ? null : Number(form.budget),
  }
}
export function favorite(plan) {
  const p = plan.preferences
  return {
    preferences: { ...defaults(p), start: p.start, avoid: p.avoid || [] },
    route: plan.days.map((d) => d.stops.map((p) => p.name)),
  }
}
export function canConfirm(mode) {
  return mode?.payment_mode === 'demo'
}
export function requestId() {
  return 'mobile_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 13)
}
export function sessionFrames(raw) {
  let completed
  for (const block of String(raw).replace(/\r\n/g, '\n').split('\n\n')) {
    if (!block.startsWith('event: done\n')) continue
    const payload = block.split('\n').find((line) => line.startsWith('data:'))
    if (payload) completed = JSON.parse(payload.slice(5).trim())
  }
  return completed
}

// 按空行切帧，完整帧后再解码，避免中文被任意网络分段截断。仅作临时展示。
export function tokenReader(update) {
  const frame = []
  let text = ''
  return function receive(buffer) {
    for (const byte of new Uint8Array(buffer)) {
      if (byte === 13) continue
      if (byte !== 10 || frame[frame.length - 1] !== 10) {
        if (frame.length > 524288) throw new Error('消息帧过长')
        frame.push(byte)
        continue
      }
      const raw = decodeURIComponent(frame.map((n) => '%' + n.toString(16).padStart(2, '0')).join(''))
      frame.length = 0
      if (!/^event: (token|replace)\n/.test(raw)) continue
      const line = raw.split('\n').find((x) => x.startsWith('data:'))
      if (!line) continue
      const data = JSON.parse(line.slice(5))
      text = raw.startsWith('event: token') ? text + data.delta : data.answer
      update(text)
    }
  }
}
