<script setup>
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'
import { state, post, request, yuan, refreshActions } from '../api/client.js'
const props = defineProps({ card: Object })
const flow = ref(null),
  busy = ref(false),
  error = ref(''),
  rows = ref([])
const channels = computed(() =>
  props.card?.params.channel ? [props.card.params.channel] : state.mode.payment_channels || [],
)
const labels = { wechat: '微信支付', alipay: state.mode.alipay_sandbox ? '支付宝沙箱' : '支付宝' }
const statuses = {
  creating: '正在创建',
  unknown: '待核实',
  pending: '等待渠道确认',
  success: '已完成',
  closed: '已关闭',
}
const ended = (item) => ['success', 'closed'].includes(item.state)
let timer,
  disposed = false
async function reload() {
  const records = await request('/payments')
  if (props.card) flow.value = records.find((r) => r.action_id === props.card.action_id) || null
  else rows.value = records
}
async function update(channel, item, close = false) {
  if (busy.value || disposed) return
  clearTimeout(timer)
  busy.value = true
  error.value = ''
  try {
    const data = channel
      ? await post('/payments/begin/' + props.card.action_id, { channel })
      : await post('/payments/' + item.ref + (close ? '/close' : '/refresh'), {})
    if (props.card) {
      flow.value = data
      Object.assign(props.card, await request('/chat/actions/' + props.card.action_id))
    } else await reload()
    if (ended(data)) {
      state.revision++
      await refreshActions()
    }
  } catch (e) {
    error.value = e.message + ' 请到交易记录核对处理结果。'
    try {
      await reload()
    } catch {}
  } finally {
    busy.value = false
    if (!disposed && props.card && flow.value?.state === 'pending' && !error.value)
      timer = setTimeout(() => update(null, flow.value), 5000)
  }
}
onMounted(async () => {
  if (props.card?.status === 'created') return
  try {
    await reload()
  } catch (e) {
    error.value = e.message
  }
})
onBeforeUnmount(() => {
  disposed = true
  clearTimeout(timer)
})
</script>
<template>
  <section class="stack">
    <p v-if="error" role="alert" class="notice bad">{{ error }}</p>
    <template v-if="card && !flow">
      <div v-if="channels.length" class="actions">
        <el-button
          v-for="channel in channels"
          :key="channel"
          type="primary"
          :disabled="busy || card.status !== 'created'"
          @click="update(channel)"
          >{{ card.params.refund_id ? '确认原路退款至' : '使用' }}{{ labels[channel] }}</el-button
        >
      </div>
      <p v-else class="notice warm">未配置可用的支付渠道，请联系管理员。</p>
    </template>
    <p class="muted" v-if="!card && !rows.length">暂无渠道交易。模拟订单可在订单页查看。</p>
    <article v-for="item in card ? (flow ? [flow] : []) : rows" :key="item.ref" class="payment">
      <div class="between wrap">
        <strong
          >{{ labels[item.channel] }} · {{ item.kind === 'pay' ? '支付' : '退款' }}
          {{ yuan(item.amount) }}</strong
        ><span>{{ statuses[item.state] }}</span>
      </div>
      <p class="small muted">{{ item.ref }}　{{ item.created_at?.replace('T', ' ') }}</p>
      <template v-if="!ended(item)">
        <img v-if="item.qr" :src="item.qr" alt="收银二维码" />
        <p class="small muted">
          {{ item.qr ? '请在支付应用中确认收款方与金额。' : '交易结果尚未确认，请勿重复提交。'
          }}{{
            item.kind === 'pay'
              ? '付款前占用库存和所选优惠券，渠道确认关闭后才释放。'
              : '退款到账前请勿另行出款。'
          }}
        </p>
        <div class="actions">
          <el-button :disabled="busy" @click="update(null, item)">核对结果</el-button>
          <el-button v-if="item.kind === 'pay'" :disabled="busy" @click="update(null, item, true)"
            >关闭未付交易</el-button
          >
        </div>
      </template>
    </article>
  </section>
</template>
<style scoped>
.payment {
  overflow-wrap: anywhere;
  padding: 14px;
  border-radius: 12px;
  background: var(--quiet);
  display: grid;
  gap: 10px;
}
.payment img {
  width: min(220px, 100%);
  justify-self: center;
}
</style>
