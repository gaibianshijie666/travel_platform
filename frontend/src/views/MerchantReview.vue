<script setup>
import { ref, onMounted, computed } from 'vue'
import { post, request, stamp } from '../api/client.js'
import ElMessageBox from 'element-plus/es/components/message-box/index.mjs'
import MerchantProof from '../components/MerchantProof.vue'
import MerchantLedger from '../components/MerchantLedger.vue'
const rows = ref([]),
  filter = ref('pending'),
  busy = ref(false),
  error = ref(''),
  notice = ref(''),
  ledger = ref(false)
const labels = { pending: '待审核', approved: '已通过', rejected: '已驳回' }
const visible = computed(() => rows.value.filter((m) => !filter.value || filter.value === m.status))
async function load() {
  busy.value = true
  error.value = ''
  try {
    rows.value = (await request('/merchants/review')).items
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
async function decide(m, decision) {
  if (busy.value) return
  let reason = ''
  try {
    if (decision === 'approved')
      await ElMessageBox.confirm(
        '请确认已核对 ' +
          m.name +
          ' 的营业资质。通过后该账号可自行新增酒店、管理库存和处理本人商户订单的退款。',
        '通过入驻申请',
        { confirmButtonText: '确认通过', cancelButtonText: '返回' },
      )
    else
      reason = (
        await ElMessageBox.prompt('填写申请人可见的原因和补充要求。', '驳回入驻申请', {
          inputType: 'textarea',
          inputPattern: /^[\s\S]{1,300}$/,
          inputErrorMessage: '请填写 1 至 300 字原因',
          confirmButtonText: '确认驳回',
          cancelButtonText: '返回',
        })
      ).value
  } catch {
    return
  }
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await post('/merchants/' + m.id + '/review', { decision, revision: m.revision, reason })
    notice.value = m.name + ' ' + labels[decision]
    await load()
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
onMounted(load)
</script>
<template>
  <div class="page">
    <div class="page-title">
      <div>
        <h1>商家审核</h1>
        <p>请核对资质原件和经营主体。资料仅用于审核，勿公开转发。</p>
      </div>
    </div>
    <div class="actions">
      <el-button :type="!ledger ? 'primary' : 'default'" @click="ledger = false">入驻审核</el-button
      ><el-button :type="ledger ? 'primary' : 'default'" @click="ledger = true">结算对账</el-button>
    </div>
    <MerchantLedger v-if="ledger" admin />
    <template v-else>
      <div class="between wrap">
        <select v-model="filter" aria-label="审核状态">
          <option value="">全部申请</option>
          <option v-for="(label, key) in labels" :key="key" :value="key">{{ label }}</option>
        </select>
        <el-button :loading="busy" @click="load">刷新</el-button>
      </div>
      <p class="notice bad" role="alert" v-if="error">{{ error }}</p>
      <p class="notice good" role="status" v-if="notice">{{ notice }}</p>
      <p v-if="!busy && !visible.length && !error" class="empty">暂无符合条件的入驻申请。</p>
      <article v-for="m in visible" :key="m.id" class="surface stack">
        <div class="between wrap">
          <h2>{{ m.name }}</h2>
          <span class="chip" :class="{ good: m.status === 'approved' }">{{ labels[m.status] }}</span>
        </div>
        <div>
          <p>资质编号　{{ m.license_no }}</p>
          <p>联系人　{{ m.contact }}　{{ m.phone }}</p>
        </div>
        <div class="between wrap">
          <span class="small muted"
            >{{ stamp(m.created_at) }} 提交　{{ m.reviewed_at ? stamp(m.reviewed_at) + ' 审核' : '' }}</span
          ><MerchantProof :id="m.id" />
        </div>
        <p class="notice warm" v-if="m.reason">{{ m.reason }}</p>
        <div v-if="m.status === 'pending'" class="actions">
          <el-button type="primary" :disabled="busy" @click="decide(m, 'approved')">通过申请</el-button
          ><el-button :disabled="busy" @click="decide(m, 'rejected')">驳回申请</el-button>
        </div>
      </article>
    </template>
  </div>
</template>
<style scoped>
select {
  padding: 7px 12px;
  min-width: 135px;
  background: white;
  border: 1px solid var(--line);
  border-radius: 8px;
  color: var(--ink);
}
article {
  overflow-wrap: anywhere;
}
</style>
