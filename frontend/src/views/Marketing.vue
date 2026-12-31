<script setup>
import { onMounted, computed, reactive, ref } from 'vue'
import { request, post, state, dayAfter, yuan } from '../api/client.js'
import GuestCoupon from '../components/GuestCoupon.vue'
import GuestReview from '../components/GuestReview.vue'

const scope = state.user.scope_city
const tab = ref('coupons'),
  status = ref('pending'),
  items = ref([]),
  locales = ref([]),
  error = ref(''),
  busy = ref(false),
  working = ref(false)
const dialog = ref(false),
  draft = reactive({}),
  confirmation = ref(null),
  formError = ref('')
const cities = computed(() => [...new Set(locales.value.map((x) => x.city))])
const hotels = computed(() => locales.value.filter((x) => x.city === draft.city))
const labels = { pending: '待审核', approved: '已通过', rejected: '已退回' }
let seq = 0
async function load(next = tab.value) {
  const s = ++seq
  tab.value = next
  busy.value = true
  error.value = ''
  items.value = []
  try {
    const rows = await request(
      next === 'coupons' ? '/guest/manage/coupons' : '/guest/manage/reviews?status=' + status.value,
    )
    if (s === seq) items.value = rows
  } catch (e) {
    if (s === seq) error.value = e.message
  } finally {
    if (s === seq) busy.value = false
  }
}
async function begin() {
  formError.value = ''
  confirmation.value = null
  working.value = true
  try {
    locales.value = await request('/business/destinations')
    if (!locales.value.length) {
      error.value = '授权范围内还没有酒店。'
      return
    }
    Object.assign(draft, {
      name: '',
      city: scope || cities.value[0],
      hotel_id: null,
      threshold: 200,
      discount: 30,
      quantity: 100,
      start: dayAfter(0),
      end: dayAfter(30),
    })
    dialog.value = true
  } catch (e) {
    error.value = e.message
  } finally {
    working.value = false
  }
}
function review() {
  formError.value = ''
  if (!draft.name.trim()) return (formError.value = '请填写券名。')
  if (draft.threshold > 0 && draft.discount >= draft.threshold)
    return (formError.value = '减免金额应小于使用门槛。若不限门槛，请设置为 0。')
  confirmation.value = { ...draft }
}
async function publish() {
  if (working.value || !confirmation.value) return
  working.value = true
  formError.value = ''
  try {
    await post('/guest/manage/coupons', confirmation.value)
    dialog.value = false
    await load('coupons')
  } catch (e) {
    if (!e.status || e.status >= 500) {
      dialog.value = false
      await load('coupons')
      error.value = '未收到完整回执，请先核对活动列表，避免重复发券。'
    } else {
      formError.value = e.message
      confirmation.value = null
    }
  } finally {
    working.value = false
  }
}
async function toggle(item) {
  if (working.value) return
  working.value = true
  try {
    await request('/guest/manage/coupons/' + item.id, { method: 'PUT', body: { active: !item.active } })
    await load()
  } catch (e) {
    error.value = e.message + ' 请刷新核对。'
  } finally {
    working.value = false
  }
}
onMounted(() => load())
function chooseStatus(key) {
  status.value = key
  load()
}
</script>
<template>
  <div class="page marketing">
    <div class="page-title">
      <div>
        <h1>优惠券与评价</h1>
        <p>{{ scope ? '仅管理 ' + scope + ' 的酒店。' : '' }}暂停发放不影响已领取的优惠券。</p>
      </div>
      <el-button v-if="tab === 'coupons'" type="primary" :loading="working" @click="begin"
        ><Icon name="plus" />发布优惠券</el-button
      >
    </div>
    <section class="surface stack">
      <div class="between wrap">
        <nav>
          <button :aria-pressed="tab === 'coupons'" @click="load('coupons')">优惠券管理</button>
          <button :aria-pressed="tab === 'reviews'" @click="load('reviews')">评价审核</button>
        </nav>
        <button class="link" :disabled="busy" @click="load()">
          <Icon name="refresh" :class="{ spin: busy }" :size="16" />刷新
        </button>
      </div>
      <div class="actions" v-if="tab === 'reviews'">
        <button
          class="filter"
          v-for="(name, key) in labels"
          :key="key"
          :aria-pressed="status === key"
          @click="chooseStatus(key)"
        >
          {{ name }}
        </button>
      </div>
      <div role="alert" v-if="error" class="notice bad">{{ error }}</div>
      <div class="stack listing" v-loading="busy">
        <div class="empty" v-if="!items.length && !busy && !error">
          <Icon :name="tab === 'reviews' ? 'chat' : 'orders'" :size="32" />{{
            tab === 'reviews' ? '暂无' + labels[status] + '的评价' : '暂无优惠券活动'
          }}
        </div>
        <template v-if="tab === 'coupons'">
          <GuestCoupon
            v-for="item in items"
            :item="item"
            :key="item.id"
            manage
            :busy="working"
            @toggle="toggle(item)"
          />
        </template>
        <template v-else>
          <GuestReview v-for="item in items" :item="item" :key="item.id" moderate @reload="load()" />
        </template>
      </div>
    </section>
    <el-dialog
      v-model="dialog"
      width="530px"
      :title="confirmation ? '核对优惠券' : '发布优惠券'"
      :close-on-click-modal="false"
      :close-on-press-escape="!working"
      :show-close="!working"
      align-center
    >
      <p v-if="formError" class="notice bad" role="alert">{{ formError }}</p>
      <div class="stack" v-if="confirmation">
        <dl class="detail-grid">
          <dt>券名</dt>
          <dd>{{ draft.name }}</dd>
          <dt>使用范围</dt>
          <dd>{{ draft.city }} · {{ hotels.find((h) => h.id === draft.hotel_id)?.name || '全城酒店' }}</dd>
          <dt>使用条件</dt>
          <dd>满 {{ yuan(draft.threshold) }} 减 {{ yuan(draft.discount) }}</dd>
          <dt>数量</dt>
          <dd>{{ draft.quantity }} 张</dd>
          <dt>有效期</dt>
          <dd>{{ draft.start }} 至 {{ draft.end }}</dd>
        </dl>
        <div class="notice warm">发布后每个游客账号限领一张。金额、门槛及日期不能修改，请核对后再发布。</div>
        <div class="actions">
          <el-button :disabled="working" @click="confirmation = null">返回修改</el-button
          ><el-button type="primary" :loading="working" @click="publish">确认发布</el-button>
        </div>
      </div>
      <form v-else class="stack" @submit.prevent="review">
        <label class="field"
          ><span>券名</span
          ><input
            aria-label="券名"
            v-model.trim="draft.name"
            required
            maxlength="64"
            placeholder="例如 周末出游立减券"
        /></label>
        <div class="pair">
          <label class="field"
            ><span>适用城市</span
            ><select
              v-model="draft.city"
              aria-label="适用城市"
              :disabled="!!scope"
              @change="draft.hotel_id = null"
            >
              <option v-for="c in cities" :key="c">{{ c }}</option>
            </select></label
          >
          <label class="field"
            ><span>适用酒店</span
            ><select v-model="draft.hotel_id" aria-label="适用酒店">
              <option :value="null">全城酒店</option>
              <option v-for="h in hotels" :key="h.id" :value="h.id">{{ h.name }}</option>
            </select></label
          >
        </div>
        <div class="pair">
          <label class="field"
            ><span>使用门槛（元）</span
            ><input
              v-model.number="draft.threshold"
              type="number"
              required
              min="0"
              max="99999999.99"
              step="0.01"
              aria-label="使用门槛"
          /></label>
          <label class="field"
            ><span>减免金额（元）</span
            ><input
              v-model.number="draft.discount"
              type="number"
              required
              min="0.01"
              max="99999999.99"
              step="0.01"
              aria-label="减免金额"
          /></label>
        </div>
        <label class="field"
          ><span>发放数量（张）</span
          ><input
            v-model.number="draft.quantity"
            type="number"
            required
            min="1"
            max="100000"
            step="1"
            aria-label="发放数量"
        /></label>
        <div class="pair dates">
          <label class="field"
            ><span>开始日期</span
            ><input type="date" v-model="draft.start" required :min="dayAfter(0)" aria-label="开始日期"
          /></label>
          <label class="field"
            ><span>结束日期</span
            ><input type="date" v-model="draft.end" required :min="draft.start" aria-label="结束日期"
          /></label>
        </div>
        <p class="small muted">
          领券与使用共用有效期，按北京时间计算，包含首尾两天。门槛填 0 表示不限，优惠后金额必须大于 0。
        </p>
        <el-button type="primary" native-type="submit">核对发放信息</el-button>
      </form>
    </el-dialog>
  </div>
</template>
<style scoped>
.marketing {
  max-width: 1060px;
}
nav {
  display: flex;
  gap: 20px;
}
nav button {
  font-size: 16px;
  padding: 6px 0;
  border-bottom: 3px solid transparent;
  color: var(--muted);
}
nav [aria-pressed='true'] {
  color: var(--brand);
  border-color: currentColor;
  font-weight: 600;
}
.filter {
  border: 1px solid var(--line);
  border-radius: 20px;
  font-size: 13px;
  padding: 5px 15px;
}
.filter[aria-pressed='true'] {
  background: var(--mint);
  color: var(--brand);
  border-color: #8ab9af;
}
.listing {
  min-height: 122px;
}
.pair {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.field input,
.field select {
  height: 40px;
  width: 100%;
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 0 9px;
  background: white;
  color: var(--ink);
}
.notice.bad {
  margin-bottom: 10px;
}
@media (max-width: 560px) {
  .field input,
  .field select {
    font-size: 16px;
  }
  .dates {
    grid-template-columns: minmax(0, 1fr);
  }
  nav button {
    font-size: 14px;
  }
}
</style>
