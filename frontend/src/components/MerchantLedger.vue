<script setup>
import { ref, onMounted } from 'vue'
import ElMessageBox from 'element-plus/es/components/message-box/index.mjs'
import { request, post, stamp, yuan } from '../api/client.js'
const props = defineProps({ admin: Boolean })
const data = ref(null),
  busy = ref(false),
  error = ref(''),
  notice = ref('')
const statuses = { pending: '待平台登记', recorded: '待商家确认', settled: '已结清' }
async function load() {
  busy.value = true
  error.value = ''
  try {
    data.value = await request(props.admin ? '/merchants/review/settlements' : '/merchants/settlements')
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
async function handle(batch) {
  if (busy.value) return
  let path = '/merchants/settlements',
    body = {}
  const label = Number(batch.amount) < 0 ? '商家应退回平台' : '平台应付商家'
  const total = label + ' ' + yuan(Math.abs(batch.amount))
  try {
    if (!batch.id) {
      await ElMessageBox.confirm(
        '共 ' + batch.items.length + ' 笔流水，' + total + '。提交后请等待平台登记线下结算。',
        '提交对账单',
        { confirmButtonText: '核对无误，提交', cancelButtonText: '返回' },
      )
      body.signature = batch.signature
    } else if (props.admin) {
      const result = await ElMessageBox.prompt(
        total + '。请先核实线下结算已完成。此操作仅登记凭据，不发起转账。',
        '登记线下结算',
        {
          inputPlaceholder: '输入唯一凭据编号',
          inputPattern: /^.{1,80}$/,
          inputErrorMessage: '凭据编号为 1 至 80 个字符',
          confirmButtonText: '确认登记',
          cancelButtonText: '返回',
        },
      )
      body.reference = result.value
      path += '/' + batch.id + '/record'
    } else {
      await ElMessageBox.confirm(total + '。请确认款项和凭据 ' + batch.reference + ' 已核实。', '确认结算', {
        confirmButtonText: '确认已结清',
        cancelButtonText: '返回',
      })
      path += '/' + batch.id + '/confirm'
    }
  } catch {
    return
  }
  busy.value = true
  notice.value = ''
  error.value = ''
  try {
    await post(path, body)
    notice.value = '账单状态已更新。'
    await load()
  } catch (e) {
    error.value = e.message + ' 请刷新核实。'
  } finally {
    busy.value = false
  }
}
onMounted(load)
</script>
<template>
  <div class="stack" v-loading="busy">
    <section class="surface stack">
      <div class="between wrap">
        <h2>结算对账</h2>
        <button class="link" @click="load">刷新账单</button>
      </div>
      <p class="muted small">
        按实际支付记录入账，已到账退款逐笔冲减。正数为平台应付，负数为商家应退。本页只核对与登记线下结算，不发起打款。
      </p>
      <p class="notice bad" v-if="error" role="alert">{{ error }}</p>
      <p class="notice good" v-if="notice" role="status">{{ notice }}</p>
    </section>
    <template v-if="data">
      <p v-if="!data.items.length && !data.outstanding" class="empty">暂无商家提交的对账单。</p>
      <section
        v-for="bill in [data.outstanding, ...data.items].filter(Boolean)"
        :key="bill.id || 'new'"
        class="surface stack"
      >
        <div class="between wrap">
          <h3>{{ bill.id ? '账单 #' + bill.id + ' · ' + bill.name : '待对账流水' }}</h3>
          <span class="chip" :class="{ good: bill.status === 'settled' }">{{
            statuses[bill.status] || '未提交'
          }}</span>
        </div>
        <div class="between wrap">
          <strong class="price">{{ yuan(bill.amount) }}</strong
          ><span class="muted small">{{ bill.items.length }} 笔　{{ stamp(bill.created_at) }}</span>
        </div>
        <div class="muted small" v-if="bill.reference">
          线下凭据 {{ bill.reference }} · {{ stamp(bill.recorded_at) }} 登记
          {{ bill.confirmed_at ? ' · ' + stamp(bill.confirmed_at) + ' 确认' : '' }}
        </div>
        <details v-if="bill.items.length">
          <summary class="link">逐笔核对</summary>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>入账时间</th>
                  <th>酒店编号</th>
                  <th>订单 / 退款单</th>
                  <th>金额</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="line in bill.items" :key="line.event">
                  <td>{{ stamp(line.booked_at) }}</td>
                  <td>#{{ line.hotel_id }}</td>
                  <td>{{ line.order_no }}<br />{{ line.refund_no }}</td>
                  <td>{{ yuan(line.amount) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </details>
        <div
          v-if="
            bill.items.length &&
            (!bill.id || (admin ? bill.status === 'pending' : bill.status === 'recorded'))
          "
          class="actions"
        >
          <el-button type="primary" :disabled="busy" @click="handle(bill)">{{
            !bill.id ? '提交对账单' : admin ? '登记线下结算' : '确认结算'
          }}</el-button>
        </div>
      </section>
    </template>
  </div>
</template>
<style scoped>
summary {
  cursor: pointer;
}
.surface {
  overflow-wrap: anywhere;
}
</style>
