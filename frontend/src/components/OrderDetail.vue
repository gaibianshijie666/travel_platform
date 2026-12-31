<script setup>
import GuestOrderReview from './GuestOrderReview.vue'
import { computed, reactive, ref, watch } from 'vue'
import {
  state,
  request,
  post,
  refreshActions,
  prepareAction,
  can,
  yuan,
  stamp,
  changing,
} from '../api/client.js'
const props = defineProps({ id: { type: Number, required: true } })
const emit = defineEmits(['close'])
const detail = ref(null),
  error = ref(''),
  busy = ref(false),
  applying = ref(false)
const form = reactive({ amount: '', reason: '' }),
  formError = ref('')
const row = computed(() => detail.value?.order)
let token = 0
async function load(select = false) {
  const attempt = ++token
  error.value = ''
  applying.value = false
  busy.value = true
  try {
    const path = '/business/orders/' + props.id
    const result = select ? await post(path + '/select') : await request(path)
    if (token !== attempt) return
    detail.value = result
    if (select) await refreshActions()
  } catch (e) {
    error.value = e.message
  } finally {
    if (attempt === token) busy.value = false
  }
}
function begin() {
  form.amount = row.value.balance.toFixed(2)
  form.reason = ''
  formError.value = ''
  applying.value = true
}
async function refund() {
  const amount = Number(form.amount)
  if (
    !Number.isFinite(amount) ||
    amount <= 0 ||
    amount > row.value.balance ||
    !/^\d+(\.\d{1,2})?$/.test(form.amount)
  ) {
    formError.value = '请填写不超过可退余额的正数，最多两位小数。'
    return
  }
  await prepareAction({
    kind: 'apply_refund',
    order_id: props.id,
    amount: form.amount,
    reason: form.reason.trim(),
  })
  if (state.activeCard) applying.value = false
}
function process(kind, item) {
  prepareAction({ kind, order_id: props.id, refund_id: item.refund_id })
}
watch(
  () => props.id,
  () => load(true),
  { immediate: true },
)
watch(
  () => state.revision,
  () => load(),
)
</script>
<template>
  <el-drawer :model-value="true" title="订单详情" size="485px" destroy-on-close @close="emit('close')">
    <div v-loading="busy" class="stack">
      <div v-if="error" class="notice bad">
        <p class="grow">{{ error }}</p>
        <button class="link" @click="load()">重试</button>
      </div>
      <template v-else-if="row">
        <div class="between">
          <span class="muted">{{ row.order_no }}</span><span :class="['chip', row.status]">{{
            row.status_label
          }}</span>
        </div>
        <div>
          <h2>{{ row.city }} · {{ row.hotel_name }}</h2>
          <div class="muted">{{ row.room_name }} · 一间一晚</div>
        </div>
        <dl class="detail-grid">
          <dt>入住日期</dt>
          <dd>{{ row.depart_date }}</dd>
          <dt>入住人</dt>
          <dd>{{ row.contact_name }}　{{ row.contact_phone }}</dd>
          <dt>下单时间</dt>
          <dd>{{ stamp(row.created_at) }}</dd>
          <dt>原支付金额</dt>
          <dd class="price">{{ yuan(row.amount) }}</dd>
          <template v-if="row.can_apply"
            ><dt>剩余可退</dt>
            <dd>{{ yuan(row.balance) }}</dd></template
          >
        </dl>
        <GuestOrderReview
          v-if="
            can('orders:own') &&
            ['completed', 'paid', 'partial_refund'].includes(row.status) &&
            (row.status === 'completed' || row.depart_date < state.mode.today)
          "
          :key="row.order_id"
          :order="row"
        />
        <section class="policy">
          <div class="between">
            <h3>{{ row.policy.policy_name }}</h3>
            <span class="small muted">成交版本 v{{ row.policy.version }}</span>
          </div>
          <p>{{ row.policy.clause }}</p>
          <p class="small muted">来源 · {{ row.policy.source }}</p>
        </section>
        <div class="notice" :class="row.blocked ? 'warm' : 'good'">
          <Icon :name="row.blocked ? 'info' : 'success'" />{{ row.blocked || row.policy.hint }}
        </div>
        <template v-if="detail.refunds.length">
          <h3>退款记录</h3>
          <div v-for="r in detail.refunds" :key="r.refund_id" class="refund stack">
            <div class="between">
              <strong>{{ yuan(r.amount) }}</strong><span :class="['chip', r.status]">{{
                r.status_label
              }}</span>
            </div>
            <p class="muted small">{{ r.refund_no }}　{{ r.reason || '未填写原因' }}</p>
            <ol class="progress">
              <li class="active">
                提交申请 <time>{{ stamp(r.applied_at) }}</time>
              </li>
              <li v-if="r.status !== 'rejected'" :class="{ active: r.processing_at }">
                受理退款 <time>{{ stamp(r.processing_at) }}</time>
              </li>
              <li :class="{ active: r.processed_at }">
                {{ r.status === 'rejected' ? '已驳回' : row.payment_channel ? '渠道退款成功' : '模拟到账' }}
                <time>{{ stamp(r.processed_at) }}</time>
              </li>
            </ol>
            <div v-if="can('refunds:process')" class="actions">
              <template v-if="r.status === 'applied'">
                <el-button :disabled="changing" type="primary" @click="process('start_refund', r)"
                  >受理退款</el-button
                >
                <el-button
                  :disabled="changing"
                  v-if="r.origin !== 'cancel_order'"
                  @click="process('reject_refund', r)"
                  >驳回退款</el-button
                >
              </template>
              <el-button
                :disabled="changing"
                type="primary"
                v-if="r.status === 'processing'"
                @click="process('finish_refund', r)"
                >{{ row.payment_channel ? '提交原路退款' : '记录模拟到账' }}</el-button
              >
            </div>
          </div>
        </template>
        <router-link
          v-if="can('audit:read')"
          class="link"
          :to="{ name: 'audit', query: { order_no: row.order_no } }"
          >查看此订单审计记录 <Icon name="arrow"
        /></router-link>
      </template>
    </div>
    <template #footer>
      <div class="actions">
        <el-button @click="emit('close')">关闭</el-button>
        <template v-if="row?.can_apply && !error">
          <el-button :disabled="busy || changing" @click="begin">申请退款</el-button>
          <el-button
            :disabled="busy || changing"
            type="primary"
            @click="prepareAction({ kind: 'cancel_order', order_id: row.order_id })"
            >取消订单</el-button
          >
        </template>
      </div>
    </template>
  </el-drawer>
  <el-dialog v-model="applying" title="退款试算" width="420px" append-to-body>
    <form class="stack" @submit.prevent="refund">
      <p>当前最多可退 {{ yuan(row?.balance) }}，提交申请后需等运营人员受理。</p>
      <label class="field"
        ><span>申请金额（元）</span><el-input v-model.trim="form.amount" inputmode="decimal" maxlength="12"
      /></label>
      <label class="field"
        ><span>退款原因（选填）</span
        ><el-input type="textarea" v-model="form.reason" maxlength="200" :rows="3"
      /></label>
      <p class="notice bad" v-if="formError">{{ formError }}</p>
      <el-button native-type="submit" type="primary" :loading="changing">核对退款条件</el-button>
    </form>
  </el-dialog>
</template>
<style scoped>
.policy,
.refund {
  background: var(--quiet);
  padding: 14px 16px;
  border-radius: 12px;
}
.policy p {
  font-size: 13px;
  line-height: 1.75;
  margin-top: 7px;
}
.policy .small {
  font-size: 12px;
}
.refund {
  gap: 8px;
  overflow-wrap: anywhere;
}
.progress {
  list-style: none;
  display: grid;
  gap: 7px;
  padding: 0;
  margin: 3px 0;
}
.progress li {
  display: flex;
  align-items: center;
  color: var(--muted);
  gap: 7px;
  font-size: 13px;
}
.progress li:before {
  content: '';
  width: 7px;
  height: 7px;
  border-radius: 100%;
  background: #bccbc9;
}
.progress .active:before {
  background: var(--brand);
}
.progress time {
  margin-left: auto;
}
</style>
