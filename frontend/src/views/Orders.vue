<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { state, can, request, params, yuan, stamp } from '../api/client.js'
import OrderDetail from '../components/OrderDetail.vue'
const route = useRoute(),
  router = useRouter()
const staff = computed(() => can('orders:manage'))
const statuses = {
  paid: '已支付',
  completed: '已完成',
  partial_refund: '部分退款',
  cancelled: '已取消',
  refunded: '已退款',
}
const refundStates = {
  applied: '申请已提交',
  processing: '退款处理中',
  refunded: '已到账',
  rejected: '已驳回',
}
const cities = computed(() => [...new Set(state.destinations.map((d) => d.city))])
const initial = () => ({
  order_no: '',
  city: state.user.scope_city || '',
  status: '',
  refund_status: '',
  date_from: '',
  date_to: '',
  metric: '',
  hotel_id: '',
  page: 1,
  size: 10,
})
const selected = () =>
  Object.fromEntries(
    ['order_no', 'city', 'date_from', 'date_to', 'metric', 'hotel_id']
      .filter((k) => typeof route.query[k] === 'string')
      .map((k) => [k, route.query[k]]),
  )
const filters = reactive({ ...initial(), ...selected() })
const basis = ref('')
const extra = ref(false),
  busy = ref(false),
  error = ref(''),
  items = ref([]),
  total = ref(0)
const detailId = computed(() => Number(route.query.id) || null)
let seq = 0
async function search(page = 1) {
  const key = ++seq
  busy.value = true
  filters.page = page
  error.value = ''
  try {
    const data = await request('/business/orders?' + params(filters))
    if (key !== seq) return
    items.value = data.items
    total.value = data.total
    basis.value = data.basis || ''
  } catch (e) {
    error.value = e.message
  } finally {
    if (key === seq) busy.value = false
  }
}
function reset() {
  Object.assign(filters, initial())
  router.replace('/orders')
  search()
}
function show(row) {
  router.push({ name: 'orders', query: { ...route.query, id: row.order_id } })
}
function close() {
  router.replace({ name: 'orders', query: selected() })
}
onMounted(() => search())
watch(
  () => state.revision,
  () => search(filters.page),
)

function pendingRefunds() {
  Object.assign(filters, initial(), { refund_status: 'applied' })
  router.replace('/orders')
  search()
}
</script>
<template>
  <div class="page">
    <div class="page-title">
      <div>
        <h1>{{ staff ? '酒店订单' : '我的住宿' }}</h1>
        <p>{{ staff ? '按授权范围核对预订和退款进度。' : '按预订时的条款核对退订费用，查看退款进度。' }}</p>
      </div>
      <div class="actions">
        <button v-if="staff" class="link" @click="pendingRefunds"><Icon name="timer" />待受理退款</button>
        <el-button v-else type="primary" @click="router.push('/hotels')"
          ><Icon name="search" />找酒店</el-button
        >
      </div>
    </div>
    <form class="filters surface" @submit.prevent="search()">
      <label class="field"
        ><span>订单号</span
        ><el-input v-model.trim="filters.order_no" placeholder="输入完整订单号" maxlength="32" clearable
      /></label>
      <label class="field"
        ><span>城市</span
        ><el-select
          v-model="filters.city"
          :disabled="!!state.user.scope_city"
          aria-label="订单城市"
          placeholder="全部城市"
          clearable
          @change="filters.hotel_id = ''"
        >
          <el-option v-for="city in cities" :key="city" :label="city" :value="city" /> </el-select
      ></label>
      <label class="field"
        ><span>订单状态</span
        ><el-select v-model="filters.status" aria-label="订单状态" clearable placeholder="全部状态">
          <el-option v-for="(label, key) in statuses" :key="key" :label="label" :value="key" /> </el-select
      ></label>
      <label class="field"
        ><span>退款进度</span
        ><el-select v-model="filters.refund_status" aria-label="退款进度" clearable placeholder="全部进度">
          <el-option
            v-for="(label, key) in refundStates"
            :key="key"
            :label="label"
            :value="key"
          /> </el-select
      ></label>
      <template v-if="extra">
        <label class="field"
          ><span>开始日期</span
          ><el-date-picker
            type="date"
            v-model="filters.date_from"
            value-format="YYYY-MM-DD"
            placeholder="不限"
        /></label>
        <label class="field"
          ><span>结束日期</span
          ><el-date-picker type="date" v-model="filters.date_to" value-format="YYYY-MM-DD" placeholder="不限"
        /></label>
      </template>
      <div class="actions">
        <el-button type="primary" native-type="submit" :loading="busy">查询</el-button>
        <el-button @click="reset">重置</el-button>
        <button type="button" class="link" @click="extra = !extra">
          {{ extra ? '收起' : filters.metric ? '统计日期' : '下单日期'
          }}<Icon :name="extra ? 'send' : 'down'" :size="14" />
        </button>
      </div>
    </form>
    <div v-if="error" role="alert" class="notice bad">{{ error }}</div>
    <div v-else-if="basis" class="notice good">
      <div class="grow">
        {{ filters.date_from }} 至 {{ filters.date_to }}　{{
          state.destinations.find((h) => h.id == filters.hotel_id)?.name
        }}
        {{ basis }}。列表按订单去重，完整流水见订单详情。
      </div>
      <button class="link" @click="reset">清除</button>
    </div>
    <section class="surface" v-loading="busy">
      <div class="between">
        <h2>订单列表</h2>
        <button class="link" @click="search(filters.page)"><Icon name="refresh" :size="16" />刷新</button>
      </div>
      <div v-if="!items.length && !busy" class="empty">
        <Icon name="orders" :size="38" />
        <h3>没有匹配的订单</h3>
        <button class="link" @click="reset">查看全部订单</button>
      </div>
      <template v-else>
        <div class="table-wrap desktop">
          <table>
            <thead>
              <tr>
                <th>订单号 / 下单时间</th>
                <th>酒店 / 房型</th>
                <th>入住日期</th>
                <th>实付金额</th>
                <th>订单状态</th>
                <th>退款进度</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="o in items" :key="o.order_id" @click="show(o)">
                <td class="num">
                  {{ o.order_no }}<small>{{ stamp(o.created_at) }}</small>
                </td>
                <td>
                  {{ o.hotel_name }}<small>{{ o.city }} · {{ o.room_name }}</small>
                </td>
                <td class="num">{{ o.depart_date }}</td>
                <td class="num">{{ yuan(o.amount) }}</td>
                <td>
                  <span :class="['chip', o.status]">{{ o.status_label }}</span>
                </td>
                <td>
                  <span v-if="o.refund_label" :class="['chip', o.refund_status]">{{
                    o.refund_label
                  }}</span><span v-else class="muted">—</span>
                </td>
                <td>
                  <button class="link" :aria-label="'查看订单 ' + o.order_no" @click.stop="show(o)">
                    查看详情
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="mobile">
          <button
            v-for="o in items"
            :key="o.order_id"
            class="order"
            :aria-label="'查看订单 ' + o.order_no"
            @click="show(o)"
          >
            <span class="between"
              ><small class="muted">{{ o.order_no }}</small
              ><span :class="['chip', o.status]">{{ o.status_label }}</span></span
            >
            <span class="between"
              ><strong>{{ o.city }} · {{ o.hotel_name }}</strong
              ><strong>{{ yuan(o.amount) }}</strong></span
            >
            <span class="muted">{{ o.depart_date }} 入住 · {{ o.room_name }}</span>
            <span class="between"
              ><span class="muted small">{{ o.refund_label }}</span
              ><span class="link">查看详情 <Icon name="arrow" :size="13" /></span
            ></span>
          </button>
        </div>
        <div class="pagination">
          <span>共 {{ total }} 笔订单</span>
          <el-pagination
            layout="prev, pager, next"
            :pager-count="5"
            :page-size="filters.size"
            :current-page="filters.page"
            :total="total"
            @current-change="search"
          />
        </div>
      </template>
    </section>
    <OrderDetail v-if="detailId" :id="detailId" @close="close" />
  </div>
</template>
<style scoped>
.filters > .field {
  max-width: unset;
  flex-basis: 145px;
}
.filters .actions {
  gap: 9px;
}
.table-wrap {
  margin-top: 16px;
}
tbody tr {
  cursor: pointer;
}
.mobile {
  display: none;
}
@media (max-width: 1150px) {
  .mobile {
    display: grid;
  }
  .desktop {
    display: none;
  }
  .order {
    display: grid;
    gap: 7px;
    text-align: left;
    padding: 16px 0;
    border-bottom: 1px solid var(--line);
  }
  .order:last-child {
    border-bottom: none;
  }
}
@media (max-width: 680px) {
  .filters > .field {
    flex-basis: calc(50% - 10px);
  }
}
</style>
