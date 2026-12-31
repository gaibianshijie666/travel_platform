<script setup>
import { ref, computed } from 'vue'
import { hotel, toast, post, useTask } from '../lib/api.js'
import { favorite } from '../lib/model.js'
const props = defineProps({ plan: Object, saved: Boolean })
const emit = defineEmits(['saved'])
const idx = ref(0),
  day = computed(() => props.plan.days[idx.value] || props.plan.days[0])
const { busy, error, run } = useTask()
function save() {
  run(async () => {
    const result = await post('trips/favorites', favorite(props.plan))
    toast(result.existing ? '已在收藏中' : '已收藏行程')
    emit('saved')
  })
}
</script>
<template>
  <view class="panel">
    <view class="between"
      ><view class="h2">{{ plan.preferences.city }} · {{ plan.days.length }} 日游</view
      ><text class="money">¥{{ plan.cost }}</text></view
    >
    <view class="small"
      >{{ plan.preferences.people }} 人 · {{ plan.mode }}　活动 {{ plan.activity }}　餐饮
      {{ plan.meals }}　交通 {{ plan.transit }}</view
    >
    <view class="row spacer"
      ><button
        v-for="(d, i) in plan.days"
        :key="d.date"
        :class="['pill', idx === i ? 'on' : '']"
        @tap="idx = i"
      >
        第 {{ i + 1 }} 天
      </button></view
    >
    <view class="spacer green">{{ day.date }}　直线 {{ day.distance }} km</view>
    <view v-for="(point, i) in day.stops" :key="point.name" class="line">
      <view class="small" v-if="i"
        >转场约 {{ point.transfer }} 分钟{{ point.break_minutes ? ' · 含另计午休' : '' }}</view
      >
      <view class="between"
        ><view class="h2">{{ i + 1 }}. {{ point.name }}</view
        ><text class="small">{{ point.arrival }}–{{ point.leave }}</text></view
      >
      <view>{{ point.idea }}。</view><view class="small">{{ point.tip }}。</view>
    </view>
    <view class="line small">{{ plan.disclaimer }}</view>
    <view class="actions"
      ><button class="sub" @tap="hotel(plan.preferences.city, day.date)">查当晚酒店</button
      ><button v-if="!saved" :disabled="busy" @tap="save">收藏行程</button></view
    >
    <view class="warn" v-if="error">{{ error }}</view>
  </view>
</template>
