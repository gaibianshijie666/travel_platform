import { reactive, ref } from 'vue'
import ElMessage from 'element-plus/es/components/message/index.mjs'

const key = 'xingyu.session'
export const state = reactive({
  token: sessionStorage.getItem(key) || '',
  user: null,
  mode: null,
  sessions: [],
  destinations: [],
  pending: [],
  activeCard: null,
  revision: 0,
  connected: true,
})
export const changing = ref(false)
export const can = (name) => state.user?.permissions.includes(name)
export const yuan = (n) =>
  '¥' + Number(n).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const stamp = (text) => text?.replace('T', ' ').slice(0, 16) || '—'
export const dayAfter = (delta) => {
  const base = new Date(state.mode.today + 'T12:00:00Z')
  base.setUTCDate(base.getUTCDate() + delta)
  return base.toISOString().slice(0, 10)
}
export function params(obj) {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(obj)) if (v !== '' && v !== null && v !== undefined) qs.set(k, v)
  return qs.toString()
}

export function logout() {
  sessionStorage.removeItem(key)
  Object.assign(state, {
    user: null,
    token: '',
    sessions: [],
    destinations: [],
    pending: [],
    activeCard: null,
    revision: 0,
  })
  if (location.hash !== '#/login') location.hash = '#/login'
}
export async function request(path, { method = 'GET', body, signal, stream = false } = {}) {
  const headers = {}
  const token = state.token
  if (token) headers.Authorization = 'Bearer ' + token
  if (body && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(body)
  }
  let response
  try {
    response = await fetch('/api' + path, { method, headers, body, signal, cache: 'no-store' })
  } catch (e) {
    if (e.name === 'AbortError' || e.name === 'TimeoutError') throw e
    throw new Error('连接中断，请确认本地服务已启动，再刷新页面。')
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    if (response.status === 401 && token && token === state.token) logout()
    const error = new Error(typeof data.detail === 'string' ? data.detail : '请求失败，请稍后再试。')
    error.status = response.status
    throw error
  }
  if (token !== state.token) throw new DOMException('账号已变更', 'AbortError')
  return stream ? response : response.json()
}
export const post = (path, body) => request(path, { method: 'POST', body })
export const notifyError = (e) => {
  if (e.name !== 'AbortError') ElMessage.error(e.message || '操作未完成，请刷新查看。')
}

export async function initialize() {
  try {
    state.mode = await request('/auth/mode')
    state.connected = true
    if (state.token) state.user = await request('/auth/me')
  } catch (e) {
    if (e.status !== 401) state.connected = false
  }
}
export async function login(username, password, name) {
  const result =
    name === undefined
      ? await post('/auth/login', { username, password })
      : await post('/auth/register', { username, password, name })
  state.user = result.user
  state.token = result.access_token
  sessionStorage.setItem(key, state.token)
  if (state.user.app_user_id || state.user.role === 'traveler') state.user = await request('/auth/me')
}
export async function refreshSessions() {
  state.sessions = await request('/chat/sessions')
}
export async function refreshActions() {
  state.pending = await request('/business/actions')
}
export async function refreshWorkspace() {
  await Promise.all([
    refreshSessions(),
    refreshActions(),
    request('/business/destinations').then((data) => (state.destinations = data)),
  ])
}
export async function prepareAction(data) {
  if (changing.value) return
  changing.value = true
  try {
    state.activeCard = await post('/business/actions', data)
    await refreshActions()
  } catch (e) {
    notifyError(e)
  } finally {
    changing.value = false
  }
}
export async function decide(action, decision) {
  if (changing.value) return
  changing.value = true
  const path = '/chat/actions/' + action.action_id
  try {
    const result = await post(path + '/confirm', { decision })
    action.receipt = result
    action.status = result.status === 'succeeded' ? 'confirmed' : result.status
  } catch (e) {
    try {
      Object.assign(action, await request(path))
    } catch {
      notifyError(e)
    }
    if (!action.receipt) ElMessage.warning('尚未收到确认回执，请先查看待办或订单状态。')
  } finally {
    changing.value = false
    state.revision++
    if (state.user) refreshActions().catch(notifyError)
  }
}
