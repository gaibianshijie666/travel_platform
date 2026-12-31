import { reactive, ref } from 'vue'
import { normalizeHost, query, requestId, sessionFrames, tokenReader } from './model.js'
let initial = import.meta.env.VITE_API_ORIGIN || 'http://127.0.0.1:8835'
// #ifdef H5
initial = import.meta.env.VITE_API_ORIGIN || location.origin
// #endif
let host = normalizeHost(initial)
try {
  host = normalizeHost(uni.getStorageSync('xingyu.origin') || host)
} catch {}
export const state = reactive({ host, user: null, mode: null, hotelFilter: null, showFavorites: false })
let token = '',
  generation = 0
export const go = (page) => uni.switchTab({ url: '/pages/' + page })
export const toast = (title) => uni.showToast({ title, icon: 'none', duration: 2300 })
export const confirm = (title, content) =>
  new Promise((resolve) =>
    uni.showModal({
      title,
      content,
      confirmColor: '#006456',
      success: (r) => resolve(r.confirm),
      fail: () => resolve(false),
    }),
  )
export function logout() {
  token = ''
  generation++
  Object.assign(state, { user: null, mode: null, hotelFilter: null, showFavorites: false })
  uni.reLaunch({ url: '/pages/login' })
}
export function valid() {
  if (token && state.user) return true
  logout()
  return false
}
export function setHost(value) {
  if (token) throw new Error('请退出账号后切换服务')
  state.host = normalizeHost(value)
  generation++
  state.mode = null
  uni.setStorageSync('xingyu.origin', state.host)
}
export function api(path, method = 'GET', data, stream = false, update = null) {
  const stamp = generation
  return new Promise((resolve, reject) => {
    const options = {
      url: state.host + '/api/' + path,
      method,
      data,
      header: {
        'Content-Type': typeof data === 'string' ? 'application/x-www-form-urlencoded' : 'application/json',
        ...(token ? { Authorization: 'Bearer ' + token } : {}),
      },
      dataType: stream ? 'text' : 'json',
      timeout: stream ? 95000 : 45000,
      success(res) {
        if (stamp !== generation) return reject(new Error('账号已切换'))
        if (res.statusCode >= 200 && res.statusCode < 300) return resolve(res.data)
        if (res.statusCode === 401 && token) logout()
        const msg =
          typeof res.data?.detail === 'string' ? res.data.detail : '请求失败（' + res.statusCode + '）'
        reject(Object.assign(new Error(msg), { status: res.statusCode }))
      },
      fail() {
        reject(new Error('网络连接失败，请检查服务地址，并核对已提交的操作。'))
      },
    }
    // #ifdef MP-WEIXIN
    if (stream && update) {
      const task = wx.request({ ...options, enableChunked: true })
      let read = tokenReader(update)
      task.onChunkReceived?.((chunk) => {
        if (stamp !== generation || !read) return
        try {
          read(chunk.data)
        } catch {
          read = null
        }
      })
      return
    }
    // #endif
    uni.request(options)
  })
}
export const get = (path, args) => api(args ? query(path, args) : path)
export const post = (path, body) => api(path, 'POST', body)
export async function mode() {
  state.mode = await get('auth/mode')
  return state.mode
}
export async function login(data, register) {
  const result = await post(register ? 'auth/register' : 'auth/login', data)
  if (result.user.role !== 'traveler') throw new Error('移动端仅供游客使用，运营管理请前往网页端。')
  generation++
  state.user = result.user
  token = result.access_token
}
export function useTask() {
  const busy = ref(false),
    error = ref('')
  async function run(fn) {
    if (busy.value) return
    busy.value = true
    error.value = ''
    try {
      return await fn()
    } catch (e) {
      error.value = e.message || '未完成，请稍后重试。'
    } finally {
      busy.value = false
    }
  }
  return { busy, error, run }
}
export function hotel(city, day) {
  state.hotelFilter = { city, day }
  go('hotels')
}
export function pendingKey() {
  return 'xingyu.request.' + state.host + '.' + (state.user?.id || 'signed-out')
}
export async function recover(id) {
  const stamp = generation
  for (let i = 0; i < 10; i++) {
    if (generation !== stamp) throw new Error('账号已切换')
    try {
      const result = await get('chat/requests/' + id)
      if (result.status !== 'running') {
        if (uni.getStorageSync(pendingKey()) === id) uni.removeStorageSync(pendingKey())
        return result
      }
    } catch (e) {
      if (e.status !== 404 || i >= 2) throw e
    }
    await new Promise((resolve) => setTimeout(resolve, 1200))
  }
  throw new Error('服务器仍在处理，请稍后查询原回复。')
}
export async function ask(message, sid, update) {
  const id = requestId(),
    stamp = generation
  const key = pendingKey()
  uni.setStorageSync(key, id)
  try {
    const raw = await api('chat/stream', 'POST', { message, session_id: sid, request_id: id }, true, update)
    const done = sessionFrames(raw)
    if (done && done.request_id !== id) throw new Error('回复编号不一致')
  } catch (e) {
    if (stamp !== generation) throw e
    if (e.status >= 400 && e.status < 500) {
      uni.removeStorageSync(key)
      throw e
    }
  }
  return recover(id)
}
