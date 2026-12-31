<script setup>
import { ref } from 'vue'
import { useTask, state, mode, get, post, confirm, toast } from '../lib/api.js'
import { canConfirm } from '../lib/model.js'
const props = defineProps({ card: Object })
const emit = defineEmits(['done'])
const { run, error, busy } = useTask()
const closed = ref(''),
  uncertain = ref(false)
function check() {
  run(async () => {
    const card = await get('chat/actions/' + props.card.action_id)
    uncertain.value = false
    if (card.status === 'created') return toast('仍待确认，请核对后再操作')
    closed.value = card.receipt?.message || '已处理，请查看订单状态。'
    emit('done')
  })
}
function decide(choice) {
  run(async () => {
    const card = props.card
    if (choice === 'confirm' && (card.params.live || !canConfirm(await mode())))
      throw new Error('请前往网页端付款或办理退款。')
    if (
      !(await confirm(
        choice === 'confirm' ? '确认模拟办理？' : '撤回申请？',
        card.summary + '\n' + card.params.impact,
      ))
    )
      return
    try {
      const result = await post('chat/actions/' + card.action_id + '/confirm', { decision: choice })
      closed.value = result.message || '已处理，请查看订单状态。'
      toast(closed.value)
      emit('done')
    } catch (e) {
      uncertain.value = true
      throw e
    }
  })
}
</script>
<template>
  <view class="panel">
    <view class="h2">{{ card.label }}</view>
    <view>{{ card.params.hotel_name }} · {{ card.params.room_name }}</view>
    <view class="small">{{ card.params.depart_date }} 入住　{{ card.params.order_no || '' }}</view>
    <view v-if="card.params.coupon_name" class="small"
      >{{ card.params.coupon_name }} · 优惠 ¥{{ card.params.discount }}</view
    >
    <view class="money">¥{{ card.params.refund_amount || card.params.price }}</view>
    <view>{{ card.params.impact }}</view><view class="small">{{ card.params.policy_hint }}</view>
    <view v-if="closed || card.status !== 'created'" class="line">{{
      closed || card.receipt?.message || '该确认卡已关闭'
    }}</view>
    <template v-else>
      <view class="warn" v-if="!canConfirm(state.mode)">请前往网页端在线付款或办理退款。</view>
      <view v-if="uncertain"
        ><button class="sub spacer" @tap="check" :disabled="busy">查询原操作结果</button></view
      >
      <view class="actions" v-else
        ><button class="sub" :disabled="busy" @tap="decide('reject')">撤回</button
        ><button :disabled="busy || card.params.live || !canConfirm(state.mode)" @tap="decide('confirm')">
          确认模拟办理
        </button></view
      >
    </template>
    <view class="warn" v-if="error">{{ error }}</view>
  </view>
</template>
