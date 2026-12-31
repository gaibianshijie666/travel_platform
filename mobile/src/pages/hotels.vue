<script setup>
import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { state, useTask, valid, get, post, go, mode } from '../lib/api.js'
import { shift, canConfirm } from '../lib/model.js'
import ConfirmAction from '../components/ConfirmAction.vue'
const { run, error, busy } = useTask()
const coupons = ref([]),
  selected = ref(0)
const cities = ref([]),
  city = ref('大理'),
  day = ref(''),
  cap = ref(''),
  free = ref(false),
  keyword = ref(''),
  rooms = ref([]),
  preview = ref(null)
async function search() {
  preview.value = null
  rooms.value = []
  const data = await get('business/hotels', {
    city: city.value,
    day: day.value,
    max_price: cap.value,
    free_cancel: free.value,
    keyword: keyword.value.trim(),
  })
  rooms.value = data.items
}
function book(r) {
  run(async () => {
    const coupon = coupons.value[selected.value]
    if (
      coupon?.claim_id &&
      (coupon.city !== r.city ||
        (coupon.hotel_id && coupon.hotel_id !== r.hotel_id) ||
        coupon.threshold > r.price)
    )
      throw new Error('此券与城市、酒店或房价不符，请更换优惠券。')
    preview.value = await post('business/actions', {
      kind: 'book_room',
      room_id: r.room_id,
      day: r.depart_date,
      coupon_id: coupon?.claim_id || null,
    })
    uni.pageScrollTo({ scrollTop: 0, duration: 120 })
  })
}
function complete() {
  preview.value = null
  go('orders')
}
onShow(() => {
  if (!valid()) return
  run(async () => {
    await mode()
    selected.value = 0
    const wallet = await get('guest/coupons')
    coupons.value = [
      { name: '不使用优惠券' },
      ...wallet
        .filter((c) => c.status === 'available')
        .map((c) => ({ ...c, name: c.city + ' ' + c.name + ' · 满 ' + c.threshold + ' 减 ' + c.discount })),
    ]
    const all = await get('business/destinations')
    cities.value = [...new Set(all.map((h) => h.city))]
    if (state.hotelFilter) {
      city.value = state.hotelFilter.city
      day.value = state.hotelFilter.day
      state.hotelFilter = null
      cap.value = ''
      keyword.value = ''
      free.value = false
    }
    if (!day.value) day.value = shift(state.mode.today, 3)
    await search()
  })
})
</script>
<template>
  <view class="screen">
    <view class="h1">今晚住哪里？</view><view class="small">一间一晚 · 确认前可核对房价和退订条款</view>
    <view v-if="!canConfirm(state.mode)" class="warn">请前往网页端在线付款，移动端不直接收款。</view>
    <ConfirmAction v-if="preview" :key="preview.action_id" :card="preview" @done="complete" />
    <view class="panel" v-if="state.mode">
      <view class="row"
        ><view class="grow"
          ><view class="small">城市</view
          ><picker :range="cities" @change="city = cities[$event.detail.value]"
            ><view class="pick">{{ city }} ▾</view></picker
          ></view
        >
        <view class="grow"
          ><view class="small">入住日</view
          ><picker
            mode="date"
            :value="day"
            :start="state.mode.today"
            :end="shift(state.mode.today, 365)"
            @change="day = $event.detail.value"
            ><view class="pick">{{ day }}</view></picker
          ></view
        >
      </view>
      <input v-model="keyword" class="spacer" maxlength="128" placeholder="酒店名称或特色，例如早餐" />
      <view class="row spacer"
        ><input class="grow" type="number" v-model="cap" placeholder="每晚上限（元）" /><button
          :class="['pill', free ? 'on' : '']"
          @tap="free = !free"
        >
          可免费退
        </button></view
      >
      <picker
        v-if="coupons.length > 1"
        :range="coupons"
        range-key="name"
        @change="selected = Number($event.detail.value)"
        ><view class="pick spacer">{{ coupons[selected].name }} ▾</view></picker
      >
      <button class="spacer" :loading="busy" :disabled="busy" @tap="run(search)">查询房型</button>
    </view>
    <view v-if="error" class="warn">{{ error }}</view>
    <view v-else-if="!rooms.length && !busy" class="empty">暂无符合条件的房型，试试其他日期。</view>
    <view class="panel" v-for="r in rooms" :key="r.room_id">
      <view class="between"
        ><text class="h2">{{ r.hotel_name }}</text
        ><text class="green">{{ r.score }} 分</text></view
      >
      <view class="small">{{ r.city }} · {{ r.address }}　{{ r.tags.join(' / ') }}</view>
      <view class="line">{{ r.room_name }} · {{ r.depart_date }}</view>
      <view class="small">{{ r.policy.hint }}　余 {{ r.stock }} 间</view>
      <view class="between spacer"
        ><text class="money">¥{{ r.price }}</text
        ><button class="pill on" :disabled="busy" @tap="book(r)">核对预订</button></view
      >
    </view>
  </view>
</template>
