<script setup>
import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { state, useTask, valid, get, api, post, go, mode, confirm, logout, toast } from '../lib/api.js'
const { run, busy, error } = useTask()
const personal = ref(null),
  coupons = ref([])
const statuses = {
  expired: '已过期',
  reserved: '支付中',
  held: '已锁定',
  redeemed: '已核销',
  available: '可使用',
  claimable: '可领取',
}
function saveProfile() {
  run(async () => {
    const { name, home_city, bio } = personal.value
    const result = await api('guest/profile', 'PUT', { name, home_city, bio })
    personal.value = result
    state.user.name = result.name
    toast('已保存个人资料')
  })
}
function claim(id) {
  run(async () => {
    await post('guest/coupons/' + id + '/claim', {})
    coupons.value = await get('guest/coupons')
    toast('可在酒店页选择优惠券')
  })
}
const pref = ref(null),
  current = ref(''),
  next = ref('')
function edit() {
  state.showFavorites = false
  go('trips')
}
function favorites() {
  state.showFavorites = true
  go('trips')
}
function clear() {
  run(async () => {
    if (await confirm('清除旅行偏好？', '不影响已有收藏。')) {
      await api('trips/preferences', 'DELETE')
      pref.value = null
    }
  })
}
function change() {
  run(async () => {
    if (next.value.trim().length < 8) throw new Error('新密码至少 8 位')
    await post('auth/password', { current_password: current.value, new_password: next.value })
    current.value = ''
    next.value = ''
    logout()
    toast('密码已更新，请重新登录')
  })
}
onShow(() => {
  if (valid())
    run(async () => {
      state.user = await get('auth/me')
      await mode()
      pref.value = await get('trips/preferences')
      personal.value = await get('guest/profile')
      coupons.value = await get('guest/coupons')
    })
})
</script>
<template>
  <view class="screen">
    <view class="h1">{{ state.user?.name }}</view><view class="muted"
      >{{ state.user?.username }} · {{ state.user?.role_name }}</view
    >
    <view class="warn" v-if="error">{{ error }}</view>
    <view class="panel"
      ><view class="between"
        ><text class="h2">旅行偏好</text><button class="link" @tap="edit">去规划</button></view
      >
      <view v-if="pref"
        >{{ pref.city }} · {{ pref.days }} 天 · {{ pref.people }} 人 · {{ pref.pace
        }}<view class="muted">{{ pref.interests.join('、') }}</view
        ><button class="link" @tap="clear" :disabled="busy">清除偏好</button></view
      >
      <view v-else class="muted">尚未设置默认偏好</view>
      <button class="sub spacer" @tap="favorites">我的收藏</button></view
    >
    <view class="panel" v-if="personal">
      <view class="h2">个人资料</view>
      <view class="field">昵称</view><input v-model="personal.name" maxlength="32" placeholder="称呼" />
      <view class="field">常住城市</view
      ><input v-model="personal.home_city" maxlength="32" placeholder="选填" /> <view class="field">简介</view
      ><input v-model="personal.bio" maxlength="160" placeholder="选填" />
      <button class="sub spacer" :disabled="busy" @tap="saveProfile">保存资料</button>
    </view>
    <view class="panel">
      <view class="h2">旅行优惠券</view>
      <view class="muted" v-if="!coupons.length">暂无可领或已领取的优惠券。</view>
      <view class="line" v-for="c in coupons" :key="c.id">
        <view>{{ c.name }} · 满 {{ c.threshold }} 减 {{ c.discount }}</view>
        <view class="small">{{ c.city }} {{ c.hotel_name }} · 截至 {{ c.end }}</view>
        <button class="link" v-if="c.status === 'claimable'" :disabled="busy" @tap="claim(c.id)">
          立即领取
        </button>
        <view v-else class="green">{{ statuses[c.status] || c.status }}</view>
      </view>
    </view>
    <view class="panel" v-if="state.user?.can_change_password">
      <view class="h2">修改密码</view>
      <input class="spacer" password v-model="current" placeholder="当前密码" maxlength="128" />
      <input class="spacer" password v-model="next" placeholder="新密码（至少 8 位）" maxlength="128" />
      <button class="spacer" :disabled="busy" @tap="change">更新并重新登录</button>
    </view>
    <view class="small body">{{ state.host }}　{{ state.mode?.model || '本地演示' }}</view>
    <button class="danger spacer" @tap="logout">退出登录</button>
  </view>
</template>
