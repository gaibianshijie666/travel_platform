<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { state, can, request, refreshSessions, refreshActions, notifyError, yuan } from '../api/client.js'
import { streamTurn } from '../composables/useSse.js'
import MessageBubble from '../components/MessageBubble.vue'

const router = useRouter(),
  route = useRoute()
const input = ref(''),
  editor = ref(),
  list = ref(),
  turns = ref([]),
  busy = ref(false),
  loading = ref(false)
const active = ref(null),
  error = ref(''),
  upcoming = ref(null)
const staff = computed(() => can('reports:read'))
const suggestions = computed(() =>
  staff.value
    ? [
        ['trend', '分析退款', '上月退款最多的酒店'],
        ['stats', '查看趋势', '近 14 天的订单量趋势'],
        ['orders', '办理订单', '查看订单 XY4001 的退款进度'],
      ]
    : [
        ['hotel', '按预算找酒店', '找大理 400 元以内的酒店'],
        ['map', '看看目的地攻略', '大理洱海环湖怎么玩？'],
        [
          'orders',
          '核对退订条件',
          upcoming.value ? '订单 ' + upcoming.value.order_no + ' 能免费取消吗？' : '查看我的订单',
        ],
      ],
)
const shortcut = computed(() =>
  staff.value
    ? ['本月营收环比', '各城市退款率和复购率', '按酒店分组呢']
    : [
        '规划成都三日游，亲子慢游',
        '大理今天天气如何？',
        '故宫博物院最新公告',
        '查看我的订单',
        '只看可免费取消的',
        '成都有哪些美食？',
      ],
)
const storage = 'xingyu.pending.' + state.user.id
let controller,
  cycle = 0,
  retryId
async function bottom(force = false) {
  await nextTick()
  const pane = list.value
  if (pane && (force || pane.scrollHeight - pane.scrollTop - pane.clientHeight < 180))
    pane.scrollTop = pane.scrollHeight
}
function resize() {
  const el = editor.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = Math.min(135, el.scrollHeight) + 'px'
}
async function nextTrip() {
  if (staff.value) return
  try {
    const info = await request('/business/orders?upcoming=true&size=1')
    upcoming.value = info.items[0] || null
  } catch (e) {
    notifyError(e)
  }
}
async function restore(id, scroll = true, version = cycle) {
  try {
    const data = await request('/chat/sessions/' + id)
    if (version !== cycle) return
    const running = data.turns.at(-1)?.status === 'running'
    turns.value = data.turns
    busy.value = running
    if (!running) sessionStorage.removeItem(storage)
    else retryId = setTimeout(() => restore(id, true, version), 1300)
    if (scroll) bottom(true)
  } catch (e) {
    if (version !== cycle) return
    error.value = e.message
    busy.value = false
  }
}
async function load() {
  const sid = Number(route.params.sid) || null
  if (sid && sid === active.value && busy.value) return
  const version = ++cycle
  controller?.abort()
  clearTimeout(retryId)
  active.value = sid
  error.value = ''
  input.value = typeof route.query.draft === 'string' ? route.query.draft.slice(0, 1200) : ''
  turns.value = []
  busy.value = false
  loading.value = true
  if (sid) await restore(sid, true, version)
  else {
    await nextTrip()
    const req = sessionStorage.getItem(storage)
    if (req && !route.query.new && !route.query.draft && version === cycle) {
      try {
        const turn = await request('/chat/requests/' + req)
        if (version === cycle) await router.replace('/chat/' + turn.session_id)
      } catch (e) {
        if (e.status === 404) sessionStorage.removeItem(storage)
        else error.value = e.message
      }
    }
  }
  if (version === cycle) {
    loading.value = false
    await nextTick()
    resize()
  }
}
watch(() => route.fullPath, load, { immediate: true })
watch(
  () => state.revision,
  () => {
    if (!busy.value) active.value ? restore(active.value, false) : nextTrip()
  },
)
onBeforeUnmount(() => {
  ++cycle
  controller?.abort()
  clearTimeout(retryId)
})

async function send(value) {
  const message = (value || input.value).trim()
  if (!message || busy.value || loading.value) return
  const version = cycle
  const id = crypto.randomUUID()
  const body = { request_id: id, message, session_id: active.value }
  error.value = ''
  input.value = ''
  turns.value.push({ ...body, status: 'running', answer: '' })
  const turn = turns.value.at(-1)
  busy.value = true
  sessionStorage.setItem(storage, id)
  controller = new AbortController()
  await nextTick()
  resize()
  bottom(true)
  try {
    await streamTurn(body, controller.signal, (event, data) => {
      if (version !== cycle) return
      if (event === 'session') {
        active.value = data.session_id
        if (!body.session_id) router.replace('/chat/' + data.session_id)
      } else if (event === 'token') {
        turn.answer += data.delta
      } else if (event === 'error') throw new Error(data.message)
      else Object.assign(turn, data)
      bottom()
    })
    if (version !== cycle) return
    await restore(active.value, false, version)
    bottom(true)
  } catch (e) {
    if (version !== cycle) return
    try {
      const saved = await request('/chat/requests/' + id)
      if (version !== cycle) return
      active.value = saved.session_id
      if (!route.params.sid) router.replace('/chat/' + saved.session_id)
      await restore(saved.session_id, true, version)
    } catch {
      error.value = e.message + ' 请先核对历史记录或待确认事项。'
      turn.status = 'interrupted'
      turn.answer = '本轮未收到完整回执。'
      busy.value = false
    }
  } finally {
    if (version === cycle) {
      Promise.all([refreshSessions(), refreshActions()]).catch(notifyError)
      if (window.innerWidth > 760) editor.value?.focus()
    }
  }
}
function keydown(e) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
    e.preventDefault()
    send()
  }
}
</script>
<template>
  <div class="chat-page">
    <div class="scroll" ref="list" v-loading="loading">
      <div class="thread" v-if="!loading">
        <div v-if="!turns.length" class="welcome">
          <section class="panorama">
            <h1>你好，{{ state.user.name }}</h1>
            <p>{{ staff ? '从一条提问开始，核对经营数据与订单。' : '想去哪里走走？' }}</p>
          </section>
          <div class="welcome-grid" :class="{ single: staff || !upcoming }">
            <section class="prompts">
              <h2>{{ staff ? '常用查询' : '从这里开始' }}</h2>
              <button class="prompt" v-for="[icon, title, q] in suggestions" :key="title" @click="send(q)">
                <span class="mark"><Icon :name="icon" :size="21" /></span>
                <span class="grow"
                  ><strong>{{ title }}</strong
                  ><small>{{ q }}</small></span
                >
                <Icon name="arrow" :size="16" />
              </button>
            </section>
            <section v-if="upcoming && !staff" class="trip">
              <div class="between">
                <h2>近期入住</h2>
                <router-link class="link small" to="/orders"
                  >全部订单 <Icon name="arrow" :size="12"
                /></router-link>
              </div>
              <article class="ticket">
                <div class="between">
                  <span class="row"><Icon name="pin" :size="16" />{{ upcoming.city }}</span>
                  <span class="chip good">{{ upcoming.status_label }}</span>
                </div>
                <h3>{{ upcoming.hotel_name }}</h3>
                <small class="muted">{{ upcoming.room_name }} · 一间一晚</small>
                <div class="date between">
                  <span class="row"><Icon name="calendar" :size="16" />{{ upcoming.depart_date }}</span>
                  <strong>{{ yuan(upcoming.amount) }}</strong>
                </div>
                <div class="perforation between">
                  <span class="muted small">{{ upcoming.order_no }}</span>
                  <router-link class="link" :to="{ name: 'orders', query: { id: upcoming.order_id } }"
                    >查看详情<Icon name="right" :size="15"
                  /></router-link>
                </div>
              </article>
            </section>
          </div>
        </div>
        <MessageBubble v-for="turn in turns" :key="turn.request_id" :turn="turn" :busy="busy" @ask="send" />
      </div>
    </div>
    <div class="compose-wrap">
      <div class="compose">
        <div v-if="error" role="alert" class="notice bad">
          <span class="grow">{{ error }}</span>
          <button class="link" @click="load">重新查看</button>
        </div>
        <div v-if="turns.length && !busy" class="quick">
          <button v-for="q in shortcut" :key="q" @click="send(q)">{{ q }}</button>
        </div>
        <div class="composer">
          <textarea
            ref="editor"
            rows="1"
            v-model="input"
            @keydown="keydown"
            @input="resize"
            maxlength="1200"
            aria-label="输入消息"
            :placeholder="staff ? '问我订单、退款或经营数据…' : '试试“规划大理三日游，两人预算 1500 元”…'"
          ></textarea>
          <div class="between">
            <span class="small muted"
              ><span class="desktop">Enter 发送，Shift + Enter 换行</span
              ><span v-if="input.length > 900">{{ input.length }} / 1200</span></span
            >
            <button
              class="send"
              aria-label="发送"
              :disabled="!input.trim() || busy || loading"
              @click="send()"
            >
              <Icon :name="busy ? 'loading' : 'send'" :class="{ spin: busy }" :size="21" />
            </button>
          </div>
        </div>
        <div class="disclaimer">攻略仅供参考，订单按预订时的条款办理。所有交易均为模拟。</div>
      </div>
    </div>
  </div>
</template>
<style scoped>
.chat-page {
  height: 100%;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.scroll {
  overflow: auto;
  flex: 1;
  scrollbar-width: thin;
  scrollbar-color: #c8d6d3 transparent;
  min-height: 0;
}
.thread,
.compose {
  width: min(900px, 100% - 70px);
  margin: 0 auto;
}
.thread {
  padding: 32px 0 6px;
}
.panorama {
  display: flex;
  flex-direction: column;
  justify-content: center;
  position: relative;
  isolation: isolate;
  border-radius: 19px;
  min-height: clamp(154px, 22vh, 220px);
  padding: 30px 38px;
  overflow: hidden;
  color: #fff;
  background: #175553;
}
.panorama:before,
.panorama:after {
  position: absolute;
  content: '';
  inset: 0;
  z-index: -1;
}
.panorama:before {
  background: center 49% / cover no-repeat url('/erhai.png');
}
.panorama:after {
  background: linear-gradient(90deg, rgba(4, 59, 63, 0.8), rgba(6, 71, 72, 0.48) 35%, transparent 72%);
}
.panorama h1 {
  font-size: clamp(26px, 2.45vw, 36px);
  font-weight: 650;
  letter-spacing: 1px;
}
.panorama p {
  margin-top: 8px;
  font-size: 17px;
}
.welcome-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.25fr) minmax(275px, 1fr);
  gap: 36px;
  margin: 28px 0 14px;
}
.welcome-grid h2 {
  font-size: 16px;
}
.welcome-grid.single {
  display: block;
}
.prompt {
  display: flex;
  align-items: center;
  gap: 14px;
  text-align: left;
  border-bottom: 1px solid var(--line);
  width: 100%;
  padding: 14px 2px;
  transition: color 0.2s;
}
.prompt:last-child {
  border: none;
}
.prompt:first-of-type {
  margin-top: 4px;
}
.prompt:hover {
  color: var(--brand);
}
.mark {
  display: grid;
  place-items: center;
  border-radius: 12px;
  width: 41px;
  height: 41px;
  background: #dff0eb;
  color: var(--brand);
  flex: none;
}
.prompt:nth-of-type(2) .mark {
  background: #e5eff6;
  color: #286081;
}
.prompt:nth-of-type(3) .mark {
  background: #f7eadc;
  color: #a3551d;
}
.prompt > svg {
  color: var(--muted);
  margin-right: 5px;
}
.prompt:hover > svg {
  color: var(--brand);
  transform: translateX(2px);
}
.prompt small {
  display: block;
  color: var(--muted);
  margin-top: 3px;
  font-size: 13px;
}
.trip .ticket {
  background: white;
  border: 1px solid var(--line);
  border-radius: 14px;
  margin-top: 14px;
  padding: 16px 20px 0;
  overflow: hidden;
}
.ticket > .between:first-child {
  font-size: 13px;
  color: var(--brand);
}
.ticket h3 {
  font-size: 19px;
  margin: 11px 0 0;
}
.ticket .date {
  margin: 13px 0 15px;
  font-size: 14px;
}
.perforation {
  position: relative;
  padding: 11px 0;
  border-top: 1px dashed #cddad7;
  font-size: 13px;
}
.perforation:before,
.perforation:after {
  content: '';
  position: absolute;
  background: var(--canvas);
  border-radius: 100%;
  width: 16px;
  height: 16px;
  top: -9px;
  border: 1px solid var(--line);
}
.perforation:before {
  left: -30px;
}
.perforation:after {
  right: -30px;
}
.compose-wrap {
  flex: none;
}
.compose {
  padding-top: 10px;
}
.composer {
  border: 1px solid #cadbd7;
  border-radius: 19px;
  background: white;
  box-shadow: 0 4px 18px #1a564907;
  padding: 15px 15px 13px 19px;
}
.composer:focus-within {
  border-color: var(--brand);
  box-shadow: 0 0 0 3px #08685f10;
}
.composer textarea {
  outline: none;
  border: 0;
  background: transparent;
  resize: none;
  display: block;
  color: var(--ink);
  width: 100%;
  padding: 0;
  font-size: 15px;
  line-height: 25px;
  min-height: 34px;
}
.composer textarea::placeholder {
  color: #718483;
}
.send {
  height: 36px;
  width: 36px;
  display: grid;
  place-items: center;
  background: var(--brand);
  color: white;
  border-radius: 11px;
}
.send:disabled {
  opacity: 1;
  background: var(--mint);
  color: #548881;
}
.disclaimer {
  font-size: 12px;
  color: var(--muted);
  text-align: center;
  margin: 11px 0 16px;
}
.quick {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  margin-bottom: 10px;
  scrollbar-width: none;
}
.quick button {
  font-size: 13px;
  border: 1px solid var(--line);
  background: white;
  color: var(--brand);
  border-radius: 20px;
  padding: 6px 12px;
  white-space: nowrap;
}
.quick button:hover {
  border-color: var(--brand);
}
.notice {
  margin-bottom: 10px;
}
@media (max-width: 1100px) {
  .thread,
  .compose {
    width: calc(100% - 44px);
  }
  .thread {
    padding-top: 22px;
  }
  .welcome-grid {
    gap: 22px;
  }
}
@media (max-width: 740px) {
  .thread,
  .compose {
    width: calc(100% - 28px);
  }
  .thread {
    padding-top: 15px;
  }
  .panorama {
    min-height: 144px;
    padding: 20px;
    border-radius: 14px;
  }
  .panorama h1 {
    font-size: 24px;
  }
  .panorama p {
    font-size: 14px;
  }
  .welcome-grid {
    grid-template-columns: 1fr;
    gap: 18px;
    margin-top: 20px;
  }
  .prompt {
    padding: 12px 1px;
    gap: 12px;
  }
  .prompt small {
    font-size: 12px;
  }
  .ticket .date {
    font-size: 13px;
  }
  .composer {
    padding: 10px 11px 10px 14px;
    display: flex;
    align-items: end;
    gap: 6px;
    border-radius: 16px;
  }
  .composer textarea {
    font-size: 16px;
    min-height: 31px;
  }
  .composer .small {
    display: none;
  }
  .disclaimer {
    font-size: 10px;
    margin: 8px 0 max(9px, env(safe-area-inset-bottom));
  }
}
@media (max-width: 740px) and (max-height: 820px) {
  .panorama {
    min-height: 118px;
  }
  .welcome-grid {
    margin-top: 15px;
    gap: 12px;
  }
  .prompt {
    padding: 9px 1px;
  }
  .trip .ticket {
    margin-top: 9px;
    padding-top: 11px;
  }
  .ticket .date {
    margin: 9px 0 10px;
  }
}
</style>
