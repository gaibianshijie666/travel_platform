<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { request, post, params, state, stamp, refreshActions, yuan, notifyError } from '../api/client.js'
import Inventory from './Inventory.vue'
import MerchantLedger from '../components/MerchantLedger.vue'
import MerchantProof from '../components/MerchantProof.vue'
const profile = ref(null),
  shop = computed(() => profile.value?.merchant),
  busy = ref(false),
  error = ref('')
const form = reactive({ name: '', contact: '', phone: '', license_no: '' }),
  file = ref(null)
const tab = ref('经营概览'),
  summary = ref(null),
  orders = ref(null)
const period = reactive({ start: state.mode.today.slice(0, 8) + '01', end: state.mode.today })
const filters = reactive({ order_no: '', status: '', page: 1, size: 15 })
const labels = { applied: '待受理', processing: '退款处理中', refunded: '已到账', rejected: '已驳回' }
async function refresh() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const value = await request('/merchants/me')
    profile.value = value
    if (value.merchant) for (const k in form) form[k] = value.merchant[k]
    if (shop.value?.status === 'approved') await loadTab()
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
async function submit() {
  if (busy.value) return
  error.value = ''
  if (!file.value || file.value.size > 5242880) return (error.value = '请选择不超过 5 MB 的资质文件。')
  const body = new FormData()
  for (const k in form) body.append(k, form[k].trim())
  if (shop.value) body.append('revision', shop.value.revision)
  body.append('file', file.value)
  busy.value = true
  try {
    profile.value.merchant = await post('/merchants/apply', body)
    file.value = null
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
let seq = 0
const reading = ref(false)
async function loadTab(page = 1) {
  const current = ++seq
  error.value = ''
  reading.value = true
  try {
    if (tab.value === '经营概览') {
      const data = await request('/merchants/stats?' + params(period))
      if (seq === current) summary.value = data
    } else if (tab.value === '订单与退款') {
      const data = await request('/merchants/orders?' + params({ ...filters, page }))
      if (seq === current) {
        filters.page = page
        orders.value = data
      }
    }
  } catch (e) {
    if (current === seq) error.value = e.message
  } finally {
    if (current === seq) reading.value = false
  }
}
async function process(row, r, kind) {
  if (busy.value) return
  busy.value = true
  try {
    state.activeCard = await post('/merchants/actions', { order_id: row.order_id, refund_id: r.id, kind })
    await refreshActions()
  } catch (e) {
    notifyError(e)
  } finally {
    busy.value = false
  }
}
onMounted(refresh)
watch(tab, () => loadTab())
watch(
  () => state.revision,
  () => {
    if (shop.value?.status === 'approved' && tab.value === '订单与退款') loadTab(filters.page)
  },
)
</script>
<template>
  <div class="page merchant">
    <div class="page-title">
      <div>
        <h1>{{ shop?.status === 'approved' ? shop.name : '商家中心' }}</h1>
        <p>
          {{
            shop?.status === 'approved'
              ? '商家工作台 · 仅展示本商家名下的酒店和订单'
              : '个人账号申请入驻，由平台审核营业资质。'
          }}
        </p>
      </div>
      <el-button v-if="shop?.status !== 'approved'" :loading="busy" @click="refresh">刷新审核状态</el-button>
    </div>
    <p v-if="error" role="alert" class="notice bad">{{ error }}</p>
    <p v-if="profile && !profile.eligible" class="notice warm">
      共享演示账号不能申请入驻。请退出登录，注册个人游客账号后申请。
    </p>
    <template v-else-if="profile">
      <template v-if="shop?.status !== 'approved'">
        <section v-if="shop" class="surface stack">
          <div class="between wrap">
            <h2>{{ shop.name }}</h2>
            <span class="chip">{{ shop.status === 'pending' ? '等待审核' : '请补充资料' }}</span>
          </div>
          <p v-if="shop.reason" class="notice warm">{{ shop.reason }}</p>
          <p>{{ shop.license_no }} · {{ shop.contact }} · {{ shop.phone }}</p>
          <div class="between wrap">
            <small class="muted">{{ stamp(shop.created_at) }} 提交</small><MerchantProof :id="shop.id" />
          </div>
        </section>
        <form
          class="surface stack application"
          v-if="!shop || shop.status === 'rejected'"
          @submit.prevent="submit"
        >
          <h2>{{ shop ? '重新提交资料' : '申请商家入驻' }}</h2>
          <p class="notice warm" v-if="state.mode.demo">
            当前为演示环境，请使用模拟资料和样例文件，勿上传真实证照或联系方式。
          </p>
          <label class="field"
            ><span>商家名称</span
            ><input
              required
              minlength="2"
              maxlength="120"
              v-model.trim="form.name"
              placeholder="填写营业主体名称"
          /></label>
          <label class="field"
            ><span>资质编号</span
            ><input
              required
              v-model.trim="form.license_no"
              maxlength="40"
              minlength="6"
              placeholder="6 至 40 位字母、数字或短横线"
          /></label>
          <div class="filters">
            <label class="field"
              ><span>联系人</span><input required v-model.trim="form.contact" maxlength="50"
            /></label>
            <label class="field"
              ><span>联系电话</span
              ><input required type="tel" v-model.trim="form.phone" minlength="7" maxlength="23"
            /></label>
          </div>
          <label class="field"
            ><span>营业资质文件</span
            ><input
              required
              type="file"
              accept=".jpg,.jpeg,.png,.pdf"
              @change="file = $event.target.files[0]"
          /></label>
          <p class="muted small">
            仅本人和授权审核员可下载。支持 JPG、PNG 或 10 页以内的未加密 PDF，文件不超过 5 MB。
          </p>
          <el-button type="primary" :loading="busy" native-type="submit">提交入驻申请</el-button>
        </form>
      </template>
      <template v-else>
        <nav class="actions wrap">
          <el-button
            v-for="name in ['经营概览', '酒店与房态', '订单与退款', '结算对账']"
            :key="name"
            :type="tab === name ? 'primary' : 'default'"
            :aria-pressed="tab === name"
            @click="tab = name"
            >{{ name }}</el-button
          >
        </nav>
        <Inventory v-if="tab === '酒店与房态'" merchant />
        <MerchantLedger v-else-if="tab === '结算对账'" />
        <template v-else-if="tab === '经营概览'">
          <form class="surface filters" @submit.prevent="loadTab()">
            <label class="field"
              ><span>开始日期</span><input type="date" required v-model="period.start"
            /></label>
            <label class="field"
              ><span>结束日期</span><input type="date" required v-model="period.end"
            /></label>
            <el-button type="primary" native-type="submit" :loading="reading">查询统计</el-button>
          </form>
          <section v-loading="reading" v-if="summary && !error" class="surface stack">
            <div class="kpis">
              <div
                v-for="(label, k) in {
                  orders: '已支付订单',
                  revenue: '支付金额',
                  refunds: '到账退款笔数',
                  refunded: '退款到账金额',
                  net: '收支净额',
                }"
                :key="k"
              >
                <p class="muted small">{{ label }}</p>
                <strong>{{ ['orders', 'refunds'].includes(k) ? summary[k] : yuan(summary[k]) }}</strong>
              </div>
            </div>
            <p class="muted small">按支付和退款到账时间分别统计。结算对账以全量未结流水为准。</p>
            <div v-if="!summary.items.length" class="empty">
              还没有酒店。<button class="link" @click="tab = '酒店与房态'">新增第一家酒店</button>
            </div>
            <div v-else class="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>酒店</th>
                    <th>订单数</th>
                    <th>支付金额</th>
                    <th>退款笔数</th>
                    <th>退款金额</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="h in summary.items" :key="h.id">
                    <td>#{{ h.id }} {{ h.city }} · {{ h.name }}</td>
                    <td>{{ h.orders }}</td>
                    <td>{{ yuan(h.revenue) }}</td>
                    <td>{{ h.refunds }}</td>
                    <td>{{ yuan(h.refunded) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>
        </template>
        <template v-else>
          <form class="surface filters" @submit.prevent="loadTab()">
            <label class="field"
              ><span>订单号</span><input v-model="filters.order_no" maxlength="32" placeholder="输入订单号"
            /></label>
            <label class="field"
              ><span>退款状态</span
              ><select v-model="filters.status">
                <option value="">全部订单</option>
                <option v-for="(label, k) in labels" :key="k" :value="k">{{ label }}</option>
              </select></label
            >
            <el-button type="primary" native-type="submit" :loading="reading">查询订单</el-button>
          </form>
          <div class="stack" v-if="orders && !error" v-loading="reading">
            <p class="empty" v-if="!orders.total">暂无符合条件的订单。</p>
            <section class="surface stack" v-for="o in orders.items" :key="o.order_id">
              <div class="between wrap">
                <h3>{{ o.hotel_name }} · {{ o.room_name }}</h3>
                <span class="chip">{{ o.status_label }}</span>
              </div>
              <div class="between wrap">
                <span>{{ o.order_no }}　{{ o.depart_date }} 入住</span
                ><strong class="price">{{ yuan(o.amount) }}</strong>
              </div>
              <div class="refund" v-for="r in o.refunds" :key="r.id">
                <strong>{{ r.refund_no }} · {{ yuan(r.amount) }} · {{ r.status_label }}</strong>
                <p class="small muted">{{ stamp(r.applied_at) }}　{{ r.reason }}</p>
                <p v-if="o.self_booked" class="small muted">本人订单由平台处理退款。</p>
                <div class="actions" v-else-if="r.status === 'applied'">
                  <el-button type="primary" :disabled="busy" @click="process(o, r, 'start_refund')"
                    >受理退款</el-button
                  >
                  <el-button
                    v-if="r.origin !== 'cancel_order'"
                    :disabled="busy"
                    @click="process(o, r, 'reject_refund')"
                    >驳回退款</el-button
                  >
                </div>
                <el-button
                  v-else-if="r.status === 'processing'"
                  :disabled="busy"
                  @click="process(o, r, 'finish_refund')"
                  >核对退款到账</el-button
                >
              </div>
            </section>
            <el-pagination
              v-if="orders.total > filters.size"
              layout="prev,pager,next"
              :current-page="filters.page"
              :total="orders.total"
              :page-size="filters.size"
              @current-change="loadTab"
            />
          </div>
        </template>
      </template>
    </template>
  </div>
</template>
<style scoped>
.merchant {
  overflow-wrap: anywhere;
}
.application {
  max-width: 650px;
}
.application .field {
  max-width: none;
}
input,
select {
  border: 1px solid #cddbd7;
  border-radius: 9px;
  padding: 8px 12px;
  min-width: 0;
  width: 100%;
  background: white;
  color: var(--ink);
}
.kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  gap: 20px;
}
.kpis strong {
  font-size: 21px;
  color: var(--brand);
}
.refund {
  border-top: 1px solid var(--line);
  padding-top: 14px;
}
.refund p {
  margin: 5px 0 10px;
}
nav .el-button {
  margin: 0;
}
</style>
