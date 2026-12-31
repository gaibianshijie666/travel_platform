<script setup>
import { ref, reactive } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { get, api, post, state, valid, useTask, confirm, toast } from '../lib/api.js'
import { shift, defaults } from '../lib/model.js'
import Itinerary from '../components/Itinerary.vue'
const { busy, error, run } = useTask()
const form = reactive({
  city: '大理',
  start: '',
  days: 2,
  people: '2',
  budget: '1500',
  pace: '标准',
  interests: ['自然', '人文'],
  notes: '',
})
const paces = ['舒缓', '标准', '紧凑'],
  cities = ref([]),
  tags = ref([]),
  plan = ref(null),
  favorites = ref([]),
  saved = ref(false),
  selected = ref(null)
function toggle(tag) {
  const list = form.interests
  form.interests = list.includes(tag) ? list.filter((x) => x !== tag) : [...list, tag]
}
let listing = 0
async function refresh() {
  const seq = ++listing
  const items = await get('trips/favorites')
  if (seq === listing) favorites.value = items
}
function synced() {
  if (saved.value)
    refresh().catch((e) => {
      error.value = e.message
    })
}
function preferences() {
  const prefs = defaults(form)
  if (!Number.isInteger(prefs.people) || prefs.people < 1 || prefs.people > 12)
    throw new Error('同行人数需为 1–12 人')
  if (prefs.budget != null && (!Number.isInteger(prefs.budget) || prefs.budget < 1 || prefs.budget > 1000000))
    throw new Error('请填写有效的整数预算')
  return prefs
}
function save() {
  run(async () => {
    await api('trips/preferences', 'PUT', preferences())
    toast('已保存默认偏好')
  })
}
function generate() {
  run(async () => {
    plan.value = null
    plan.value = await post('trips/plan', {
      ...preferences(),
      start: form.start,
      notes: form.notes,
      use_ai: true,
    })
  })
}
function show(id) {
  run(async () => {
    selected.value = await get('trips/favorites/' + id)
    uni.pageScrollTo({ scrollTop: 0, duration: 100 })
  })
}
function remove(id) {
  run(async () => {
    if (await confirm('移除收藏？', '将从账号移除此行程。')) {
      await api('trips/favorites/' + id, 'DELETE')
      selected.value = null
      await refresh()
    }
  })
}
function list() {
  saved.value = true
  run(refresh)
}
onShow(() => {
  if (!valid()) return
  run(async () => {
    const options = await get('trips/options')
    cities.value = Object.keys(options.cities)
    tags.value = options.interests
    if (!form.start) {
      if (options.defaults) Object.assign(form, options.defaults)
      form.start = shift(state.mode.today, 1)
    }
    if (state.showFavorites) {
      state.showFavorites = false
      saved.value = true
    }
    if (saved.value) await refresh()
  })
})
</script>
<template>
  <view class="screen">
    <view class="row">
      <button :class="['pill', !saved ? 'on' : '']" @tap="saved = false">安排旅程</button>
      <button :class="['pill', saved ? 'on' : '']" @tap="list">我的收藏</button>
    </view>
    <view v-if="error" class="warn">{{ error }}</view>
    <template v-if="saved">
      <Itinerary v-if="selected" :plan="selected" saved />
      <view v-if="!favorites.length && !busy" class="empty">还没有收藏。先规划一趟旅行吧。</view>
      <view v-for="f in favorites" :key="f.id" class="panel">
        <view class="between"
          ><view class="h2">{{ f.city }} · {{ f.days }} 日游</view
          ><text class="money">¥{{ f.cost }}</text></view
        >
        <view class="muted">{{ f.start }}　{{ f.highlights.join(' · ') }}</view>
        <view class="actions"
          ><button class="danger" :disabled="busy" @tap="remove(f.id)">移除</button
          ><button class="sub" :disabled="busy" @tap="show(f.id)">查看行程</button></view
        >
      </view>
    </template>
    <template v-else>
      <view v-if="state.mode" class="panel">
        <view class="row"
          ><view class="grow"
            ><view class="small">目的地</view
            ><picker :range="cities" @change="form.city = cities[$event.detail.value]"
              ><view class="pick">{{ form.city }} ▾</view></picker
            ></view
          >
          <view class="grow"
            ><view class="small">出发日期</view
            ><picker
              mode="date"
              :start="state.mode.today"
              :end="shift(state.mode.today, 730)"
              :value="form.start"
              @change="form.start = $event.detail.value"
              ><view class="pick">{{ form.start }}</view></picker
            ></view
          ></view
        >
        <view class="row spacer"
          ><view class="grow"
            ><view class="small">天数</view
            ><picker :range="[1, 2, 3, 4]" @change="form.days = Number($event.detail.value) + 1"
              ><view class="pick">{{ form.days }} 天</view></picker
            ></view
          >
          <view class="grow"
            ><view class="small">同行人数</view><input type="number" v-model="form.people" /></view
        ></view>
        <view class="row spacer"
          ><view class="grow"
            ><view class="small">总预算（元）</view
            ><input type="number" placeholder="不限" v-model="form.budget"
          /></view>
          <view class="grow"
            ><view class="small">节奏</view
            ><picker :range="paces" @change="form.pace = paces[$event.detail.value]"
              ><view class="pick">{{ form.pace }} ▾</view></picker
            ></view
          ></view
        >
        <view class="field">感兴趣的体验</view>
        <view class="row"
          ><button
            v-for="tag in tags"
            :key="tag"
            :class="['pill', form.interests.includes(tag) ? 'on' : '']"
            @tap="toggle(tag)"
          >
            {{ tag }}
          </button></view
        >
        <input class="spacer" v-model="form.notes" maxlength="160" placeholder="补充偏好，如喜欢拍日落" />
        <view class="actions"
          ><button class="sub" :disabled="busy" @tap="save">保存偏好</button
          ><button :loading="busy" :disabled="busy" @tap="generate">生成行程</button></view
        >
      </view>
      <Itinerary v-if="plan" :plan="plan" @saved="synced" />
    </template>
  </view>
</template>
