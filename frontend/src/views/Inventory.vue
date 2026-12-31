<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { state, refreshWorkspace, request, params, yuan, dayAfter } from '../api/client.js'
import InventoryEditor from '../components/InventoryEditor.vue'

const props = defineProps({ merchant: Boolean })
const inventoryPath = props.merchant ? '/merchants/inventory' : '/inventory'
const cityScope = state.user.scope_city || ''
const today = state.mode.today,
  lastDay = dayAfter(365)
const filter = reactive({ city: cityScope, keyword: '', status: '', day: today })
const data = ref({ items: [], cities: [], day: today })
const page = ref(1),
  limit = 6,
  busy = ref(false),
  problem = ref(''),
  notice = ref(null),
  edit = ref(null),
  results = ref(null)
let controller
const statuses = {
  selling: '可售',
  low: '仅余 1～2 间',
  sold: '已售罄',
  off: '已下架',
  special: '有指定价或库存',
}
const cities = computed(() => Array.from(new Set([cityScope, ...data.value.cities].filter(Boolean))))
const weekday = computed(() => '日一二三四五六'[new Date(data.value.day + 'T00:00:00Z').getUTCDay()])
const weekend = computed(() => ['五', '六'].includes(weekday.value))
const paused = (h, r) => !h.active || !r.active
function matches(h, r) {
  switch (filter.status) {
    case 'selling':
      return r.available > 0
    case 'low':
      return r.available > 0 && r.available <= 2
    case 'sold':
      return !paused(h, r) && r.available === 0
    case 'off':
      return paused(h, r)
    case 'special':
      return r.stock_override != null || r.price_override != null
    default:
      return true
  }
}
const filtered = computed(() =>
  data.value.items
    .map((h) => ({ ...h, rooms: h.rooms.filter((r) => matches(h, r)) }))
    .filter((h) => !filter.status || h.rooms.length || (filter.status === 'off' && !h.active)),
)
const summary = computed(() =>
  filtered.value
    .flatMap((h) => h.rooms)
    .reduce((t, r) => ({ rooms: t.rooms + 1, sold: t.sold + r.sold, available: t.available + r.available }), {
      rooms: 0,
      sold: 0,
      available: 0,
    }),
)
const visible = computed(() => filtered.value.slice((page.value - 1) * limit, page.value * limit))
function showPage(n) {
  page.value = n
  nextTick(() => results.value?.scrollIntoView({ block: 'start' }))
}
async function load({ focusId, keepPage = false, keepNotice = false } = {}) {
  if (!filter.day || filter.day < today || filter.day > lastDay) {
    problem.value = '请选择今天至一年内的日期。'
    return
  }
  controller?.abort()
  const current = new AbortController()
  controller = current
  const deadline = setTimeout(() => current.abort('timeout'), 20000)
  busy.value = true
  problem.value = ''
  if (!keepNotice) notice.value = null
  const { city, day, keyword } = filter
  try {
    const response = await request(
      inventoryPath + '/hotels?' + params({ city, day, keyword: keyword.trim() }),
      {
        signal: current.signal,
      },
    )
    if (current !== controller) return
    data.value = response
    page.value = keepPage ? Math.min(page.value, Math.max(1, Math.ceil(filtered.value.length / limit))) : 1
    if (focusId) {
      const index = filtered.value.findIndex((h) => h.id === focusId)
      if (index >= 0) {
        page.value = Math.floor(index / limit) + 1
        await nextTick()
        document.getElementById('inventory-hotel-' + focusId)?.scrollIntoView({ block: 'nearest' })
      }
    }
  } catch (e) {
    if (current === controller) problem.value = current.signal.aborted ? '读取房态超时，请重试。' : e.message
  } finally {
    clearTimeout(deadline)
    if (current === controller) busy.value = false
  }
}
function shift(n) {
  filter.day = n
    ? new Date(Date.parse((filter.day || today) + 'T00:00:00Z') + n * 86400000).toISOString().slice(0, 10)
    : today
  load()
}
function reset() {
  Object.assign(filter, { city: cityScope, keyword: '', status: '', day: today })
  load()
}
function open(type, hotel = null, room = null) {
  if (busy.value || edit.value || problem.value) return
  edit.value = { type, hotel, room, day: data.value.day, city: filter.city, inventoryPath }
}
async function readback({ id, name, city, day, message, uncertain }) {
  const { type, hotel } = edit.value
  edit.value = null
  notice.value = { message, uncertain }
  // 只读回查提交的日期与酒店，避免原筛选掩盖结果；冲突时按旧酒店编号定位。
  filter.status = ''
  if (type === 'hotel' && (!hotel || (!uncertain && filter.keyword))) {
    filter.keyword = name
    filter.city = city
  } else if (uncertain && hotel) {
    filter.keyword = ''
    filter.city = hotel.city
  } else if (type === 'room' && filter.keyword) {
    filter.keyword = hotel.name
  }
  if (day) filter.day = day
  state.revision++
  await Promise.all([
    load({ focusId: hotel?.id || id, keepPage: true, keepNotice: true }),
    refreshWorkspace().catch(() => {
      if (notice.value) notice.value.message += ' 目的地列表未能同步，请刷新页面。'
    }),
  ])
}
onMounted(load)
onBeforeUnmount(() => {
  controller?.abort()
  controller = null
})
</script>
<template>
  <div class="inventory" :class="merchant ? 'stack' : 'page'">
    <div class="page-title">
      <div>
        <h1>{{ merchant ? '我的酒店与房态' : '酒店与房态' }}</h1>
        <p>{{ cityScope ? '仅管理' + cityScope + '。' : '' }}按入住日核对房价、已订和可售间数。</p>
      </div>
      <el-button type="primary" :disabled="busy || !!problem" @click="open('hotel')"
        ><Icon name="plus" />新增酒店</el-button
      >
    </div>
    <form class="surface controls" @submit.prevent="load()">
      <label class="field"
        ><span>城市</span
        ><select v-model="filter.city" aria-label="筛选城市" :disabled="!!cityScope || busy" @change="load()">
          <option v-if="!cityScope" value="">全部城市</option>
          <option v-for="city in cities" :key="city" :value="city">{{ city }}</option>
        </select></label
      >
      <label class="field"
        ><span>酒店或房型</span
        ><input
          type="search"
          v-model="filter.keyword"
          :disabled="busy"
          placeholder="名称、地址、特色或房型"
          maxlength="128"
          aria-label="搜索酒店"
      /></label>
      <label class="field"
        ><span>房态</span
        ><select v-model="filter.status" aria-label="房态筛选" :disabled="busy" @change="page = 1">
          <option value="">全部房态</option>
          <option v-for="(text, key) in statuses" :key="key" :value="key">{{ text }}</option>
        </select></label
      >
      <div class="actions">
        <el-button type="primary" native-type="submit" :loading="busy"
          ><Icon name="search" :size="16" />查询</el-button
        ><el-button :disabled="busy" @click="reset">重置</el-button>
      </div>
    </form>
    <div
      v-if="notice"
      class="notice"
      :class="notice.uncertain ? 'warm' : 'good'"
      :role="notice.uncertain ? 'alert' : 'status'"
    >
      <Icon :name="notice.uncertain ? 'warn' : 'success'" /><span class="grow">{{ notice.message }}</span
      ><button aria-label="关闭提示" @click="notice = null"><Icon name="close" :size="16" /></button>
    </div>
    <div class="register surface" ref="results" :aria-busy="busy">
      <div class="toolbar between wrap">
        <div class="actions">
          <div class="picker">
            <button
              aria-label="前一天"
              :disabled="busy || !filter.day || filter.day <= today"
              @click="shift(-1)"
            >
              <Icon name="left" :size="16" />
            </button>
            <input
              type="date"
              :disabled="busy"
              :min="today"
              :max="lastDay"
              required
              v-model="filter.day"
              aria-label="查询日期"
              @change="load()"
            />
            <button
              aria-label="后一天"
              :disabled="busy || !filter.day || filter.day >= lastDay"
              @click="shift(1)"
            >
              <Icon name="arrow" :size="16" />
            </button>
          </div>
          <button class="link" :disabled="busy" @click="shift(0)">今天</button>
          <span v-if="!busy && !problem" class="chip" :class="{ warm: weekend }"
            >周{{ weekday }} · {{ weekend ? '基础价 + ¥30' : '基础价' }}</span
          >
        </div>
        <button class="link" :disabled="busy" @click="load({ keepPage: true })">
          <Icon name="refresh" :class="{ spin: busy }" :size="16" />刷新
        </button>
      </div>
      <div v-if="problem" class="notice bad" role="alert">
        <span class="grow">{{ problem }}</span><button class="link" @click="load({ keepNotice: true })">
          重新读取
        </button>
      </div>
      <div class="body" v-else v-loading="busy" :inert="busy">
        <div class="book-total" aria-live="polite">
          <span
            >共 <b>{{ filtered.length }}</b> 家酒店 · <b>{{ summary.rooms }}</b> 个房型</span
          >
          <span
            >已订 <b>{{ summary.sold }}</b> 间 <span class="divider-inline">/</span> 可售
            <b class="teal">{{ summary.available }}</b> 间</span
          >
        </div>
        <section v-if="!filtered.length && !busy" class="empty">
          <Icon name="hotel" :size="36" />
          <h3>没有匹配的酒店或房型</h3>
          <button class="link" @click="reset">清除筛选条件</button>
        </section>
        <article
          v-for="hotel in visible"
          :id="'inventory-hotel-' + hotel.id"
          :key="hotel.id"
          class="hotel-row"
        >
          <header class="between wrap hotel-header">
            <div class="identity">
              <div class="row wrap">
                <h2>{{ hotel.name }}</h2>
                <span class="chip" :class="hotel.active ? 'good' : ''">{{
                  hotel.active ? '已上架' : '已下架'
                }}</span>
                <span class="muted small"
                  >{{ hotel.star_level }} 星 · 评分 {{ Number(hotel.score).toFixed(1) }}</span
                >
              </div>
              <div class="location muted">
                <Icon name="pin" :size="14" /> {{ hotel.city }} · {{ hotel.address }}
              </div>
              <div v-if="hotel.tags.length" class="tags">
                <span v-for="t in hotel.tags" :key="t">{{ t }}</span>
              </div>
            </div>
            <div class="actions">
              <button class="link" @click="open('hotel', hotel)">编辑酒店</button>
              <button class="link" :class="{ danger: hotel.active }" @click="open('toggleHotel', hotel)">
                {{ hotel.active ? '下架' : '上架' }}
              </button>
              <el-button size="small" plain type="primary" @click="open('room', hotel)"
                ><Icon name="plus" :size="14" />新增房型</el-button
              >
            </div>
          </header>
          <p class="no-rooms muted" v-if="!hotel.rooms.length">暂无房型，新增并上架房型后才能接受预订。</p>
          <div v-for="room in hotel.rooms" :key="room.id" class="room-row">
            <div class="room-name">
              <strong>{{ room.name }}</strong>
              <div class="row small muted">
                <span>{{ room.kind === 'special' ? '特价房' : '普通房' }}</span>
                <span
                  class="chip"
                  :class="
                    paused(hotel, room)
                      ? ''
                      : room.available === 0
                        ? 'bad'
                        : room.available <= 2
                          ? 'warm'
                          : 'good'
                  "
                  >{{
                    !room.active
                      ? '已下架'
                      : !hotel.active
                        ? '酒店已下架'
                        : room.available === 0
                          ? '已售罄'
                          : room.available <= 2
                            ? '余量紧张'
                            : '在售'
                  }}</span
                >
              </div>
            </div>
            <div class="rates">
              <div class="row wrap">
                <span class="price">{{ yuan(room.day_price) }}</span><small
                  class="custom"
                  v-if="room.price_override != null"
                  >指定价</small
                >
              </div>
              <small class="muted">基础价 {{ yuan(room.price) }}</small>
            </div>
            <div class="counts">
              <div class="between num">
                <span
                  >已订 <strong>{{ room.sold }}</strong></span
                ><span :class="{ teal: room.available }"
                  >可售 <strong>{{ room.available }}</strong></span
                >
              </div>
              <div class="meter" aria-hidden="true">
                <i
                  :style="{
                    width: (room.day_stock ? Math.min(100, (room.sold / room.day_stock) * 100) : 0) + '%',
                  }"
                ></i>
              </div>
              <div class="between small muted">
                <span :class="{ custom: room.stock_override != null }"
                  >{{ room.stock_override != null ? '指定库存' : '当日库存' }} {{ room.day_stock }}</span
                ><span>基础 {{ room.stock }}</span>
              </div>
            </div>
            <div class="actions room-actions">
              <button class="link" @click="open('room', hotel, room)">编辑房型</button>
              <button class="link" :class="{ danger: room.active }" @click="open('toggleRoom', hotel, room)">
                {{ room.active ? '下架' : '上架' }}
              </button>
              <el-button size="small" @click="open('calendar', hotel, room)">调价调库存</el-button>
            </div>
          </div>
        </article>
        <div v-if="filtered.length > limit" class="pagination">
          <span>第 {{ page }} / {{ Math.ceil(filtered.length / limit) }} 页</span>
          <el-pagination
            :current-page="page"
            :page-size="limit"
            :total="filtered.length"
            :pager-count="5"
            layout="prev, pager, next"
            @current-change="showPage"
          />
        </div>
      </div>
    </div>
    <InventoryEditor v-if="edit" :target="edit" :cities="cities" @close="edit = null" @refresh="readback" />
  </div>
</template>
<style scoped>
.inventory {
  container-type: inline-size;
  gap: 16px;
}
.controls {
  display: grid;
  grid-template-columns: minmax(115px, 1fr) minmax(165px, 2fr) minmax(152px, 1.15fr) auto;
  gap: 14px;
  align-items: end;
  padding-block: 16px;
}
.controls select,
.controls input,
.picker input {
  font: inherit;
  background: white;
  border: 1px solid #cddbd7;
  color: var(--ink);
  border-radius: 9px;
  padding: 0 10px;
  height: 38px;
  width: 100%;
  min-width: 0;
}
.controls select:disabled {
  background: var(--quiet);
}
.register {
  padding: 0;
  overflow: hidden;
  scroll-margin-top: 14px;
}
.toolbar {
  padding: 18px 22px 14px;
  gap: 12px;
}
.picker {
  display: flex;
  align-items: center;
  border: 1px solid #cddbd7;
  border-radius: 9px;
  overflow: hidden;
}
.picker button {
  width: 36px;
  height: 36px;
  display: grid;
  place-items: center;
  color: var(--brand);
}
.picker button:hover {
  background: var(--quiet);
}
.picker button:focus-visible {
  outline-offset: -3px;
}
.picker input {
  width: 151px;
  max-width: 100%;
  border: none;
  border-inline: 1px solid var(--line);
  height: 36px;
  border-radius: 0;
  font-weight: 600;
}
button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.body {
  min-height: 135px;
}
.book-total,
.hotel-header,
.room-row,
.no-rooms,
.pagination {
  padding-inline: 22px;
}
.book-total {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 4px 18px;
  flex-wrap: wrap;
  padding-bottom: 14px;
  font-size: 13px;
  color: var(--muted);
}
.book-total b {
  color: var(--ink);
  font-size: 16px;
  font-variant-numeric: tabular-nums;
}
.divider-inline {
  padding-inline: 7px;
  color: #9eb1ae;
}
.teal,
.book-total .teal {
  color: var(--brand);
}
.custom {
  color: var(--orange);
}
.hotel-header {
  background: var(--quiet);
  padding-block: 16px;
  gap: 12px;
}
.hotel-header h2 {
  font-size: 17px;
}
.hotel-row {
  scroll-margin-block: 14px;
}
.identity {
  flex: 1 1 340px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.location,
.hotel-row .actions {
  font-size: 13px;
}
.hotel-row .actions {
  gap: 15px;
}
.hotel-row .link {
  min-height: 34px;
}
.location {
  margin-top: 3px;
}
.tags {
  display: flex;
  gap: 4px 12px;
  flex-wrap: wrap;
  font-size: 12px;
  color: #4c6669;
  margin-top: 2px;
}
.room-row {
  display: grid;
  grid-template-columns: minmax(120px, 1.1fr) minmax(125px, 1fr) minmax(164px, 1fr) minmax(230px, 1.5fr);
  align-items: center;
  padding-block: 14px;
  gap: 20px;
}
.room-row + .room-row {
  border-top: 1px solid var(--line);
}
.room-name,
.rates {
  overflow-wrap: anywhere;
}
.room-name .row {
  margin-top: 3px;
  flex-wrap: wrap;
}
.room-name strong {
  font-size: 15px;
}
.rates .price {
  font-size: 17px;
}
.rates .row {
  gap: 3px 8px;
}
.counts {
  font-size: 13px;
}
.meter {
  height: 4px;
  margin-block: 6px;
  border-radius: 4px;
  background: #e2f2ee;
  overflow: hidden;
}
.meter i {
  height: 100%;
  display: block;
  background: var(--brand);
}
.room-actions {
  justify-content: flex-end;
}
.no-rooms {
  padding-block: 18px;
}
.pagination {
  margin: 0;
  padding-block: 14px;
  border-top: 1px solid var(--line);
}
@container (max-width:810px) {
  .controls {
    grid-template-columns: 1fr 1.4fr;
  }
  .room-row {
    grid-template-columns: 1.1fr 1fr 1.1fr;
    gap: 10px 18px;
  }
  .room-actions {
    grid-column: 1/-1;
  }
  .controls .actions {
    justify-content: flex-end;
  }
}
@container (max-width:570px) {
  .controls {
    grid-template-columns: 1fr 1fr;
    padding: 14px;
    gap: 10px;
  }
  .controls .field:nth-child(2) {
    grid-column: 1/-1;
    grid-row: 1;
  }
  .controls .actions {
    grid-column: 1/-1;
  }
  .controls input,
  .controls select {
    font-size: 16px;
    height: 42px;
  }
  .toolbar,
  .book-total,
  .hotel-header,
  .room-row,
  .no-rooms,
  .pagination {
    padding-inline: 14px;
  }
  .toolbar {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 7px 12px;
  }
  .toolbar .actions {
    display: contents;
  }
  .toolbar .picker {
    width: 100%;
  }
  .toolbar .picker input {
    width: 0;
    flex: 1;
    min-width: 0;
    padding-inline: 6px;
  }
  .toolbar > .link {
    grid-column: 2;
    grid-row: 2;
  }
  .toolbar .chip {
    background: transparent;
    padding: 0;
  }
  .toolbar .link {
    min-height: 32px;
    justify-content: center;
  }

  .book-total {
    font-size: 12px;
  }
  .book-total b {
    font-size: 14px;
  }
  .room-row {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  }
  .room-actions,
  .counts {
    grid-column: 1/-1;
  }
  .rates {
    text-align: right;
  }
  .rates .row {
    justify-content: flex-end;
  }
  .hotel-row .actions {
    width: 100%;
    justify-content: space-between;
    gap: 8px;
  }
  .hotel-row .link {
    min-height: 38px;
  }
  .pagination {
    justify-content: center;
  }
}
</style>
