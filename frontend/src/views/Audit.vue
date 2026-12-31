<script setup>
import { reactive, ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { request, params, stamp, yuan } from '../api/client.js'
const route = useRoute()
const form = reactive({ order_no: route.query.order_no || '', date_from: '', date_to: '', page: 1, size: 15 })
const busy = ref(false),
  error = ref(''),
  rows = ref([]),
  total = ref(0)
const events = {
  'chat.reply': '回复对话',
  'action.create': '生成确认卡',
  'action.confirm': '办理成功',
  'action.replay': '重复请求',
  'action.rejected': '撤回办理',
  'action.invalidated': '确认失效',
  'action.expired': '确认过期',
  'document.publish': '发布资料',
  'index.rebuild': '重建索引',
  'user.grant': '账号授权',
  'user.register': '游客注册',
  'user.password': '修改密码',
  'role.save': '维护角色',
  'role.delete': '删除角色',
  'system.configure': '修改系统设置',
  'report.export': '报表导出',
  'payment.begin': '发起渠道交易',
  'coupon.redeem': '优惠券核销',
  'inventory.hotel.create': '新增酒店',
  'inventory.hotel.update': '更新酒店',
  'inventory.room.create': '新增房型',
  'inventory.room.update': '更新房型',
  'inventory.room.calendar': '调整房价库存',
}
const kinds = {
  cancel_order: '取消订单',
  apply_refund: '申请退款',
  start_refund: '受理退款',
  finish_refund: '模拟到账',
  reject_refund: '驳回退款',
  book_room: '预订房间',
}
const labels = {
  paid: '已支付',
  completed: '已完成',
  cancelled: '已取消',
  refunded: '已退款',
  partial_refund: '部分退款',
  applied: '已申请',
  processing: '处理中',
  rejected: '已驳回',
  confirmed: '已确认',
  expired: '过期',
  invalidated: '失效',
}
const results = {
  completed: '已回答',
  ok: '成功',
  failed: '失败',
  invalidated: '失效',
  expired: '过期',
  rejected: '已撤回',
  replayed: '回放原结果',
}
async function load(page = 1) {
  busy.value = true
  form.page = page
  error.value = ''
  try {
    const data = await request('/admin/audit?' + params(form))
    rows.value = data.items
    total.value = data.total
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
function desc(d) {
  const lines = []
  if (d.hotel_id && d.after) {
    lines.push(d.city, d.hotel_name || '酒店 #' + d.hotel_id)
    if (d.room_id) lines.push(d.room_name || '房型 #' + d.room_id)
    const before = d.before || {},
      after = d.after
    if (after.dates) {
      const days = Object.keys(after.dates).sort()
      if (days.length) lines.push(days.length === 1 ? days[0] : days[0] + ' 至 ' + days.at(-1))
      for (const [field, label] of [
        ['price_override', '当日价'],
        ['stock_override', '总库存'],
      ]) {
        const values = [
          ...new Set(
            days
              .filter((day) => before.dates[day][field] !== after.dates[day][field])
              .map((day) => after.dates[day][field]),
          ),
        ]
        if (values.length === 1)
          lines.push(
            label +
              ' ' +
              (values[0] == null
                ? '恢复默认'
                : field === 'price_override'
                  ? yuan(values[0])
                  : values[0] + ' 间'),
          )
      }
    } else {
      const value = (key, x) =>
        key === 'active'
          ? x
            ? '上架'
            : '下架'
          : key === 'price'
            ? yuan(x)
            : Array.isArray(x)
              ? x.join('、') || '无'
              : x
      for (const [key, label] of Object.entries({
        name: '名称',
        address: '地址',
        star_level: '星级',
        score: '评分',
        tags: '标签',
        price: '基础价',
        stock: '库存',
        active: '状态',
      })) {
        if (after[key] === undefined || JSON.stringify(after[key]) === JSON.stringify(before[key])) continue
        if (!d.before && !['active', 'price', 'stock'].includes(key)) continue
        lines.push(label + ' ' + (d.before ? value(key, before[key]) + ' → ' : '') + value(key, after[key]))
      }
    }
  }
  if (d.kind) lines.push(kinds[d.kind], d.hotel_name, yuan(d.amount))
  if (d.order_after) lines.push((labels[d.order_before] || '新建') + ' → ' + labels[d.order_after])
  if (d.refund_after)
    lines.push(
      '退款 ' +
        (labels[d.refund_before] || '无申请') +
        ' → ' +
        (d.refund_after === 'refunded' ? '已到账' : labels[d.refund_after]),
    )
  if (d.refund_no) lines.push(d.refund_no)
  if (d.previous) lines.push('原结果 ' + (labels[d.previous] || d.previous))
  if (d.subject) lines.push(d.subject + ' 权限变化')
  if (d.document_count) lines.push(d.document_count + ' 份文档，' + d.chunk_count + ' 个片段')
  if (d.message) lines.push(d.message)
  if (d.request_id) lines.push('请求编号 ' + d.request_id)
  return lines.join(' · ')
}
onMounted(() => load())

function filterBy(update) {
  Object.assign(form, update)
  load()
}
</script>
<template>
  <div class="page">
    <div class="page-title">
      <div>
        <h1>操作追溯</h1>
        <p>按订单和时间核对确认、执行和重复请求，时间均为北京时间。</p>
      </div>
    </div>
    <form class="surface filters" @submit.prevent="load()">
      <label class="field"
        ><span>订单号</span
        ><el-input placeholder="输入完整订单号" v-model.trim="form.order_no" maxlength="32" clearable
      /></label>
      <label class="field"
        ><span>起始日期</span
        ><el-date-picker type="date" v-model="form.date_from" value-format="YYYY-MM-DD" placeholder="不限"
      /></label>
      <label class="field"
        ><span>结束日期</span
        ><el-date-picker type="date" v-model="form.date_to" value-format="YYYY-MM-DD" placeholder="不限"
      /></label>
      <el-button type="primary" native-type="submit">查询</el-button>
      <el-button @click="filterBy({ order_no: '', date_from: '', date_to: '' })">重置</el-button>
    </form>
    <p v-if="error" role="alert" class="notice bad">{{ error }}</p>
    <div class="surface" v-loading="busy">
      <div v-if="!rows.length" class="empty">
        <Icon name="audit" :size="36" />
        <h3>暂无相关记录</h3>
        <p>可以调整日期或检查订单编号。</p>
      </div>
      <article v-for="row in rows" :key="row.id">
        <div class="between wrap">
          <div class="row wrap">
            <strong>{{ events[row.action] || row.action }}</strong>
            <span :class="['chip', row.result]">{{ results[row.result] || row.result }}</span>
            <small class="muted">{{ row.username }}</small>
          </div>
          <time class="small muted">{{ stamp(row.created_at) }}:{{ row.created_at.slice(17, 19) }}</time>
        </div>
        <p>{{ desc(row.detail) }}</p>
        <div class="actions small muted">
          <button class="link" v-if="row.order_no" @click="filterBy({ order_no: row.order_no })">
            {{ row.order_no }}
          </button>
          <span v-if="row.session_id">会话 #{{ row.session_id }}</span
          ><span v-if="row.action_id">确认卡 #{{ row.action_id }}</span>
          <details>
            <summary>记录详情</summary>
            <pre>{{ JSON.stringify(row.detail, null, 2) }}</pre>
          </details>
        </div>
      </article>
      <div class="pagination">
        <span>共 {{ total }} 条记录</span
        ><el-pagination
          layout="prev, pager, next"
          :pager-count="5"
          :current-page="form.page"
          :page-size="form.size"
          :total="total"
          @current-change="load"
        />
      </div>
    </div>
  </div>
</template>
<style scoped>
article {
  position: relative;
  padding: 16px 0 16px 23px;
  border-bottom: 1px solid var(--line);
}
article:before {
  content: '';
  position: absolute;
  top: 25px;
  left: 2px;
  width: 7px;
  height: 7px;
  background: var(--brand);
  border: 3px solid var(--mint);
  border-radius: 50%;
}
article p {
  font-size: 13px;
  margin: 6px 0;
  overflow-wrap: anywhere;
}
details {
  max-width: 100%;
}
summary {
  cursor: pointer;
  color: var(--brand);
}
pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  background: var(--quiet);
  padding: 12px;
  border-radius: 10px;
}
</style>
