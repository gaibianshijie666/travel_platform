<script setup>
import { ref, nextTick } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { valid, ask, get, post, pendingKey, recover, go, useTask, state } from '../lib/api.js'
import ConfirmAction from '../components/ConfirmAction.vue'
import Itinerary from '../components/Itinerary.vue'
const { run, error, busy } = useTask()
const partial = ref('')
const turns = ref([]),
  text = ref(''),
  sessions = ref([]),
  sid = ref(null),
  recent = ref(false),
  pending = ref(''),
  preview = ref(null)
const hints = [
  '规划成都三日游，两人预算 1500 元',
  '找大理 400 元以内的酒店',
  '大理今天天气如何？',
  '查看我的订单',
]
function reset() {
  turns.value = []
  sid.value = null
  recent.value = false
  text.value = ''
  error.value = ''
  preview.value = null
}
async function load(id) {
  const result = await get('chat/sessions/' + id)
  sid.value = id
  turns.value = result.turns
  recent.value = false
  preview.value = null
  await nextTick()
  uni.pageScrollTo({ scrollTop: 999999, duration: 100 })
}
function selectHistory(id) {
  run(() => load(id))
}
function history() {
  if (recent.value) {
    recent.value = false
    return
  }
  run(async () => {
    sessions.value = await get('chat/sessions')
    recent.value = true
  })
}
function submit(q) {
  if (!q.trim() || pending.value) return
  run(async () => {
    text.value = ''
    recent.value = false
    preview.value = null
    try {
      partial.value = ''
      const reply = await ask(q.trim(), sid.value, (value) => {
        partial.value = value
      })
      await load(reply.session_id)
    } catch (e) {
      pending.value = uni.getStorageSync(pendingKey())
      if (!pending.value) text.value = q
      throw e
    } finally {
      partial.value = ''
    }
  })
}
function restore() {
  run(async () => {
    try {
      const t = await recover(pending.value)
      await load(t.session_id)
    } catch (e) {
      if (e.status === 404) uni.removeStorageSync(pendingKey())
      throw e
    } finally {
      pending.value = uni.getStorageSync(pendingKey())
    }
  })
}
function bookingDone() {
  preview.value = null
  go('orders')
}
function quote(room) {
  run(async () => {
    preview.value = await post('business/actions', {
      kind: 'book_room',
      room_id: room.room_id,
      day: room.depart_date,
    })
    await nextTick()
    uni.pageScrollTo({ scrollTop: 999999, duration: 100 })
  })
}
function copy(url) {
  if (/^https?:\/\//i.test(url)) uni.setClipboardData({ data: url })
}
onShow(() => {
  if (!valid() || busy.value) return
  pending.value = uni.getStorageSync(pendingKey())
  if (pending.value) restore()
  else if (sid.value) run(() => load(sid.value))
})
</script>
<template>
  <view class="screen chat">
    <view class="between"
      ><button class="link" @tap="history" :disabled="busy">{{ recent ? '返回对话' : '最近对话' }}</button
      ><button class="pill" @tap="reset" :disabled="busy">＋ 新对话</button></view
    >
    <view v-if="recent" class="panel">
      <view v-if="!sessions.length" class="small">还没有对话</view>
      <button v-for="s in sessions" :key="s.id" class="link line" @tap="selectHistory(s.id)">
        {{ s.title }}
      </button>
    </view>
    <view v-if="!turns.length && !recent">
      <view class="h1 hero">{{ state.user?.name }}，想去哪里走走？</view>
      <view class="muted">{{ state.mode?.model || '本地演示' }} · 选一条提问，或写下旅行计划</view>
      <view class="panel"
        ><button
          class="suggest"
          v-for="suggestion in hints"
          :key="suggestion"
          @tap="submit(suggestion)"
          :disabled="busy"
        >
          {{ suggestion }}　↗
        </button></view
      >
    </view>
    <view v-for="t in turns" :key="t.request_id" class="turn">
      <view class="body bubble">{{ t.message }}</view>
      <view class="green small">行屿助理</view>
      <view class="body">{{ t.answer || '正在处理，可稍后在最近对话查看。' }}</view>
      <view class="small" v-if="t.note">{{ t.note }}</view>
      <view class="line small" v-for="c in t.citations" :key="c.index" @tap="copy(c.url)">
        [{{ c.index }}] {{ c.document_name }} · {{ c.source }} {{ c.url ? '（点按复制链接）' : '' }}
        <view v-if="!c.url">{{ c.snippet }}</view>
      </view>
      <view class="row spacer" v-if="t.suggestions"
        ><button v-for="s in t.suggestions" :key="s" class="pill" :disabled="busy" @tap="submit(s)">
          {{ s }}
        </button></view
      >
      <view v-for="r in t.rooms" :key="r.room_id" class="line">
        <view>{{ r.hotel_name }} · {{ r.room_name }}</view>
        <view class="small">{{ r.depart_date }}　{{ r.policy.hint }}</view>
        <view class="between"
          ><text class="money">¥{{ r.price }}</text
          ><button class="pill" :disabled="busy" @tap="quote(r)">核对预订</button></view
        >
      </view>
      <button v-if="t.orders?.length" class="sub spacer" @tap="go('orders')">查看订单</button>
      <Itinerary v-if="t.itinerary" :plan="t.itinerary" />
      <ConfirmAction v-if="t.action" :card="t.action" @done="selectHistory(sid)" />
    </view>
    <ConfirmAction v-if="preview" :key="preview.action_id" :card="preview" @done="bookingDone" />
    <view v-if="error" class="warn">{{ error }}</view>
    <view v-if="busy" class="muted spacer">{{ partial || '正在核对，请稍候…' }}</view>
    <view class="composer row">
      <button v-if="pending" class="grow" :disabled="busy" @tap="restore">查询原回复</button>
      <template v-else
        ><input
          v-model="text"
          :disabled="busy"
          class="grow"
          confirm-type="send"
          maxlength="1200"
          placeholder="输入城市、预算或订单号"
          @confirm="submit(text)"
        />
        <button :disabled="busy || !text.trim()" @tap="submit(text)">发送</button></template
      >
    </view>
  </view>
</template>
<style scoped>
.chat {
  padding-bottom: 190rpx;
}
.hero {
  margin-top: 70rpx;
  font-size: 54rpx;
  color: #07594f;
}
.suggest {
  text-align: left;
  background: white;
  color: #13564d;
  padding: 24rpx 0;
  border-bottom: 1px solid #e2ede9;
  font-size: 29rpx;
  font-weight: 500;
  border-radius: 0;
}
.turn {
  margin: 36rpx 0;
}
.bubble {
  background: #d6eee6;
  color: #124636;
  margin: 0 0 24rpx auto;
  width: fit-content;
  max-width: 90%;
  padding: 17rpx 26rpx;
  border-radius: 25rpx 25rpx 6rpx 25rpx;
}
.composer {
  position: fixed;
  bottom: var(--window-bottom, 0);
  left: 0;
  right: 0;
  background: #fff;
  padding: 19rpx 26rpx;
  border-top: 1px solid #dae7e2;
  z-index: 10;
}
</style>
