<script setup>
import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { state, useTask, valid, get, post, mode, api, toast } from '../lib/api.js'
import { canConfirm } from '../lib/model.js'
import ConfirmAction from '../components/ConfirmAction.vue'
const { busy, error, run } = useTask()
const review = ref(null),
  rating = ref(5),
  content = ref('')
function rate() {
  run(async () => {
    if (!content.value.trim()) throw new Error('请写下入住感受。')
    const path = 'guest/orders/' + detail.value.order.order_id + '/review'
    await api(path, 'POST', 'rating=' + rating.value + '&content=' + encodeURIComponent(content.value.trim()))
    review.value = await get(path)
    toast('已提交审核')
  })
}
const items = ref([]),
  detail = ref(null),
  cards = ref([]),
  page = ref(1),
  total = ref(0),
  amount = ref(''),
  reason = ref(''),
  number = ref('')
async function refresh() {
  const result = await get('business/orders', { page: page.value, size: 10, order_no: number.value.trim() })
  items.value = result.items
  total.value = result.total
  cards.value = await get('business/actions')
  if (detail.value) detail.value = await get('business/orders/' + detail.value.order.order_id)
}
function search(n) {
  page.value = n
  detail.value = null
  run(refresh)
}
function show(id) {
  run(async () => {
    detail.value = await post('business/orders/' + id + '/select', {})
    amount.value = ''
    reason.value = ''
    review.value = null
    content.value = ''
    rating.value = 5
    review.value = await get('guest/orders/' + id + '/review')
    cards.value = await get('business/actions')
    uni.pageScrollTo({ scrollTop: 0, duration: 120 })
  })
}
function preview(kind) {
  run(async () => {
    const change = { kind, order_id: detail.value.order.order_id, reason: reason.value.trim() }
    if (kind === 'apply_refund' && amount.value !== '') {
      if (
        !/^\d+(\.\d{1,2})?$/.test(amount.value) ||
        !(Number(amount.value) > 0 && Number(amount.value) <= detail.value.order.balance)
      )
        throw new Error('请核对退款金额，最多保留两位小数。')
      change.amount = amount.value
    }
    const result = await post('business/actions', change)
    cards.value = [result]
    uni.pageScrollTo({ scrollTop: 0, duration: 100 })
  })
}
function reload() {
  run(refresh)
}
onShow(() => {
  if (valid())
    run(async () => {
      await mode()
      await refresh()
    })
})
</script>
<template>
  <view class="screen">
    <view class="between"
      ><view class="h1">我的订单</view><button class="link" :disabled="busy" @tap="reload">刷新</button></view
    >
    <view class="warn" v-if="!canConfirm(state.mode)">请前往网页端在线付款或办理退款。</view>
    <view class="warn" v-if="error">{{ error }}</view>
    <ConfirmAction v-for="card in cards" :key="card.action_id" :card="card" @done="reload" />
    <view class="panel" v-if="detail">
      <view class="between"
        ><view class="h2">{{ detail.order.hotel_name }}</view
        ><button class="link" @tap="detail = null">收起</button></view
      >
      <view>{{ detail.order.room_name }} · {{ detail.order.depart_date }}</view>
      <view class="small">{{ detail.order.order_no }} · {{ detail.order.status_label }}</view>
      <view class="money">¥{{ detail.order.amount }}</view>
      <view>{{ detail.order.policy.hint }}</view>
      <view v-if="detail.order.blocked" class="warn">{{ detail.order.blocked }}</view>
      <view class="line" v-for="r in detail.refunds" :key="r.refund_id">
        <view class="between"
          ><text>{{ r.status_label }}</text
          ><text>¥{{ r.amount }}</text></view
        >
        <view class="small">{{ r.refund_no }}　{{ r.reason }}</view>
      </view>
      <view v-if="review?.review" class="line"
        >{{ review.review.rating }} 星 · {{ review.review.content
        }}<view class="small">{{ review.review.reason || review.review.reply || '点评已提交' }}</view></view
      >
      <view v-if="review?.eligible" class="line">
        <picker :range="[1, 2, 3, 4, 5]" @change="rating = Number($event.detail.value) + 1"
          ><view class="pick">评分 {{ rating }} 星 ▾</view></picker
        >
        <textarea
          v-model="content"
          maxlength="600"
          class="spacer"
          placeholder="分享入住感受，不要填写个人信息"
        />
        <button class="sub spacer" :disabled="busy" @tap="rate">提交入住点评</button>
      </view>
      <template v-if="detail.order.can_apply && canConfirm(state.mode)">
        <view class="field">退款金额（留空申请可退余额 ¥{{ detail.order.balance }}）</view>
        <input v-model="amount" type="digit" placeholder="部分退款金额" />
        <input class="spacer" v-model="reason" maxlength="200" placeholder="申请原因（选填）" />
        <view class="actions"
          ><button class="danger" :disabled="busy" @tap="preview('cancel_order')">试算取消订单</button
          ><button :disabled="busy" @tap="preview('apply_refund')">试算退款</button></view
        >
      </template>
    </view>
    <view class="row spacer"
      ><input class="grow" v-model="number" maxlength="32" placeholder="输入订单号查询" /><button
        class="sub"
        @tap="search(1)"
        :disabled="busy"
      >
        查询
      </button></view
    >
    <view class="empty" v-if="!busy && !error && !items.length">暂无订单</view>
    <view v-for="r in items" :key="r.order_id" class="panel">
      <view class="between"
        ><view class="h2">{{ r.hotel_name }}</view
        ><text class="green">{{ r.status_label }}</text></view
      >
      <view>{{ r.city }} · {{ r.room_name }}</view>
      <view class="muted">{{ r.depart_date }}　{{ r.order_no }}</view>
      <view class="between line"
        ><text class="money">¥{{ r.amount }}</text
        ><button class="pill" @tap="show(r.order_id)" :disabled="busy">查看详情</button></view
      >
    </view>
    <view v-if="total > 10" class="between"
      ><button class="sub" :disabled="busy || page <= 1" @tap="search(page - 1)">上一页</button
      ><text>第 {{ page }} 页</text
      ><button class="sub" :disabled="busy || page * 10 >= total" @tap="search(page + 1)">
        下一页
      </button></view
    >
  </view>
</template>
