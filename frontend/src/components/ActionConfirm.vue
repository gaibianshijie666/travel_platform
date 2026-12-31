<script setup>
import PaymentPanel from './PaymentPanel.vue'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { decide, changing, state, yuan, stamp, request, notifyError } from '../api/client.js'
const props = defineProps({ card: { type: Object, required: true }, inline: Boolean })
const emit = defineEmits(['close'])
const p = computed(() => props.card.params)
const pending = computed(() => props.card.status === 'created')
const label = {
  processing: '渠道处理中',
  confirmed: '已确认',
  rejected: '已撤回',
  expired: '已过期',
  invalidated: '已失效',
}
const current = ref(Date.now())
const seconds = computed(() =>
  Math.max(0, Math.ceil((Date.parse(props.card.expires_at + '+08:00') - current.value) / 1000)),
)
let clock
onMounted(() => {
  if (pending.value)
    clock = setInterval(() => {
      current.value = Date.now()
      if (!pending.value || seconds.value === 0) {
        clearInterval(clock)
        if (pending.value)
          request('/chat/actions/' + props.card.action_id)
            .then((data) => Object.assign(props.card, data))
            .catch(notifyError)
      }
    }, 1000)
})
onUnmounted(() => clearInterval(clock))

function closeCard() {
  state.activeCard = null
  emit('close')
}
</script>
<template>
  <section class="action-review stack" :class="{ inline }">
    <div class="between">
      <h3>{{ card.label }}</h3>
      <span class="chip" :class="card.status">{{ pending ? '待确认' : label[card.status] }}</span>
    </div>
    <div>
      <strong>{{ p.city }} · {{ p.hotel_name }}</strong>
      <div class="muted">{{ p.room_name }}　{{ p.depart_date }} 入住</div>
    </div>
    <dl class="detail-grid">
      <template v-if="p.order_no"
        ><dt>订单号</dt>
        <dd>{{ p.order_no }}</dd></template
      >
      <template v-if="p.refund_no"
        ><dt>退款单号</dt>
        <dd>{{ p.refund_no }}</dd></template
      >
      <dt>适用条款</dt>
      <dd>{{ p.policy_name }} v{{ p.version }}</dd>
      <template v-if="p.coupon_id"
        ><dt>原价</dt>
        <dd>{{ yuan(p.original_price) }}</dd>
        <dt>优惠券</dt>
        <dd>{{ p.coupon_name }} −{{ yuan(p.discount) }}</dd></template
      >
      <dt>{{ p.refund_amount ? '本次退款' : p.live ? '应付金额' : '模拟支付' }}</dt>
      <dd class="price">{{ yuan(p.refund_amount || p.price) }}</dd>
      <template v-if="p.reason"
        ><dt>原因</dt>
        <dd>{{ p.reason }}</dd></template
      >
    </dl>
    <p class="muted terms">{{ p.policy_hint }}</p>
    <template v-if="p.live && (pending || card.status === 'processing')">
      <div class="notice warm">{{ p.impact }}</div>
      <PaymentPanel :card="card" />
      <el-button v-if="pending" :disabled="changing" @click="decide(card, 'reject')">撤回</el-button>
    </template>
    <template v-else-if="pending">
      <div class="notice warm"><Icon name="warn" />{{ p.impact }}</div>
      <p class="small muted">有效至 {{ stamp(card.expires_at) }}（北京时间）</p>
      <div class="actions">
        <el-button :disabled="changing" @click="decide(card, 'reject')">撤回</el-button>
        <el-button type="primary" :loading="changing" :disabled="!seconds" @click="decide(card, 'confirm')">{{
          seconds ? (card.action_type === 'finish_refund' ? card.label : '确认' + card.label) : '确认已过期'
        }}</el-button>
      </div>
    </template>
    <template v-else>
      <div
        role="status"
        class="notice"
        :class="{ good: card.status === 'confirmed', warm: card.status === 'invalidated' }"
      >
        <Icon :name="card.status === 'confirmed' ? 'success' : 'info'" />
        <div>
          {{ card.receipt?.message || '该确认卡已失效。' }}
          <p v-if="card.receipt?.result?.refund_no" class="small">
            退款单号 {{ card.receipt.result.refund_no }}
          </p>
        </div>
      </div>
      <div class="actions">
        <el-button v-if="!inline" @click="emit('close')">关闭</el-button>
        <router-link
          v-if="!p.merchant && (card.receipt?.result?.order_id || p.order_id)"
          class="link"
          :to="{ name: 'orders', query: { id: card.receipt?.result?.order_id || p.order_id } }"
          @click="closeCard"
          >查看订单详情 <Icon name="right" :size="16"
        /></router-link>
      </div>
    </template>
  </section>
</template>
<style scoped>
.action-review {
  color: var(--ink);
  font-size: 14px;
  gap: 14px;
}
.inline {
  padding: 18px;
  border: 1px solid #b7d8d0;
  border-radius: 14px;
  background: white;
  max-width: 480px;
  margin-top: 16px;
}
.action-review h3 {
  font-size: 17px;
}
.detail-grid {
  gap: 8px;
}
.terms {
  font-size: 13px;
}
.actions {
  justify-content: flex-end;
}
</style>
