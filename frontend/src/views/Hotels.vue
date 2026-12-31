<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import GuestReview from '../components/GuestReview.vue'
import { useRoute } from 'vue-router'
import { state, request, params, can, dayAfter, yuan, prepareAction, changing } from '../api/client.js'
const preset = useRoute().query
const filters = reactive({
  city: state.user.scope_city || (typeof preset.city === 'string' ? preset.city : '大理'),
  day:
    typeof preset.day === 'string' && preset.day >= dayAfter(0) && preset.day <= dayAfter(365)
      ? preset.day
      : dayAfter(5),
  max_price: '',
  free_cancel: false,
  keyword: typeof preset.keyword === 'string' ? preset.keyword.slice(0, 128) : '',
  star_level: 0,
})
const busy = ref(false),
  error = ref(''),
  rooms = ref([]),
  searched = ref({})
const cities = computed(() => [...new Set(state.destinations.map((d) => d.city))])
const groups = computed(() => {
  const list = new Map()
  for (const room of rooms.value) {
    if (!list.has(room.hotel_id)) list.set(room.hotel_id, { ...room, options: [] })
    list.get(room.hotel_id).options.push(room)
  }
  return [...list.values()]
})
function disabledDate(value) {
  const today = new Date(state.mode.today + 'T00:00:00')
  return value < today || value > new Date(dayAfter(365) + 'T23:59:59')
}
const coupons = ref([]),
  selected = ref({}),
  couponError = ref(''),
  reviews = ref([]),
  reviewHotel = ref(null),
  reviewLoading = ref(false),
  reviewError = ref('')
function usable(room) {
  return coupons.value.filter(
    (c) =>
      c.status === 'available' &&
      c.city === room.city &&
      (!c.hotel_id || c.hotel_id === room.hotel_id) &&
      room.price >= c.threshold &&
      room.price > c.discount,
  )
}
function chosen(room) {
  return usable(room).find((c) => c.claim_id === selected.value[room.room_id])
}
async function showReviews(h) {
  reviewHotel.value = h
  reviews.value = []
  reviewError.value = ''
  reviewLoading.value = true
  try {
    const entries = await request('/guest/reviews?hotel_id=' + h.hotel_id)
    if (reviewHotel.value?.hotel_id === h.hotel_id) reviews.value = entries
  } catch (e) {
    if (reviewHotel.value?.hotel_id === h.hotel_id) reviewError.value = e.message
  } finally {
    if (reviewHotel.value?.hotel_id === h.hotel_id) reviewLoading.value = false
  }
}
let attempt = 0
async function search() {
  const token = ++attempt
  busy.value = true
  error.value = ''
  try {
    if (!filters.day) throw new Error('请选择入住日期。')
    if (filters.max_price !== '' && !(Number(filters.max_price) > 0))
      throw new Error('请填写有效的每晚预算。')
    const query = { ...filters }
    const [data, vouchers] = await Promise.all([
      request('/business/hotels?' + params(query)),
      can('orders:own') ? request('/guest/coupons').catch(() => null) : [],
    ])
    if (token !== attempt) return
    coupons.value = vouchers || []
    couponError.value = vouchers ? '' : '优惠券暂时无法加载，请重新查找后再用券。'
    selected.value = {}
    if (preset.coupon)
      for (const room of data.items) {
        if (usable(room).some((c) => c.claim_id === Number(preset.coupon)))
          selected.value[room.room_id] = Number(preset.coupon)
      }
    rooms.value = data.items
    searched.value = query
  } catch (e) {
    if (token === attempt) {
      rooms.value = []
      error.value = e.message
    }
  } finally {
    if (token === attempt) busy.value = false
  }
}
watch(() => state.revision, search)
onMounted(async () => {
  try {
    state.destinations = await request('/business/destinations')
    if (!cities.value.includes(filters.city) && cities.value.length && !preset.city)
      filters.city = cities.value[0]
  } catch (e) {
    error.value = e.message
    return
  }
  await search()
})

function clearLimits() {
  Object.assign(filters, { max_price: '', free_cancel: false, keyword: '', star_level: 0 })
  search()
}
</script>
<template>
  <div class="page hotels">
    <div class="page-title">
      <div>
        <h1>下一站，住在哪里？</h1>
        <p>选择日期查看每晚房价、可订房量和退订条款。</p>
      </div>
    </div>
    <form class="surface filters" @submit.prevent="search">
      <label class="field"
        ><span>目的地</span
        ><el-select v-model="filters.city" aria-label="目的地">
          <el-option v-for="city in cities" :key="city" :label="city" :value="city" /> </el-select
      ></label>
      <label class="field"
        ><span>入住日期</span>
        <el-date-picker
          v-model="filters.day"
          :clearable="false"
          value-format="YYYY-MM-DD"
          type="date"
          aria-label="入住日期"
          :disabled-date="disabledDate"
        />
      </label>
      <label class="field"
        ><span>每晚预算上限</span
        ><el-input v-model="filters.max_price" inputmode="decimal" maxlength="8" placeholder="不限" clearable
          ><template #prefix>¥</template></el-input
        ></label
      >
      <label class="field"
        ><span>酒店、房型或特色</span
        ><el-input v-model.trim="filters.keyword" placeholder="如 双床房、亲子" maxlength="128" clearable
      /></label>
      <label class="field"
        ><span>最低星级</span
        ><el-select v-model="filters.star_level" aria-label="最低星级">
          <el-option
            v-for="i in [0, 1, 2, 3, 4, 5]"
            :key="i"
            :label="i ? i + ' 星' : '不限'"
            :value="i"
          /> </el-select
      ></label>
      <el-checkbox v-model="filters.free_cancel">免费取消</el-checkbox>
      <el-button native-type="submit" type="primary" :loading="busy"
        ><Icon name="search" />查找酒店</el-button
      >
    </form>
    <div v-if="error" class="notice bad" role="alert">{{ error }}</div>
    <section class="stack" v-loading="busy" v-else>
      <p v-if="couponError" class="notice warm" role="status">{{ couponError }}</p>
      <div class="between wrap">
        <h2>找到 {{ groups.length }} 家酒店</h2>
        <span class="muted">{{ searched.city }}　{{ searched.day }} 入住 · 一间一晚</span>
      </div>
      <div class="empty surface" v-if="!groups.length && !busy">
        <Icon name="hotel" :size="36" />
        <h3>暂时没有符合条件的房型</h3>
        <p>试试其他日期或提高每晚预算。</p>
        <button class="link" @click="clearLimits">清除筛选限制</button>
      </div>
      <article class="surface hotel" v-for="h in groups" :key="h.hotel_id">
        <section class="intro">
          <div class="row">
            <span class="score">{{ h.score.toFixed(1) }}</span>
            <h2>{{ h.hotel_name }}</h2>
          </div>
          <div class="row muted"><Icon name="pin" :size="16" />{{ h.city }} · {{ h.address }}</div>
          <div class="actions">
            <span class="stars" :aria-label="h.star_level + '星'"
              ><Icon name="star" :size="14" v-for="i in h.star_level" :key="i"
            /></span>
            <span v-for="tag in h.tags" :key="tag" class="chip">{{ tag }}</span>
          </div>
          <button class="link" @click="showReviews(h)"><Icon name="chat" :size="15" />查看评价</button>
        </section>
        <section>
          <div v-for="r in h.options" :key="r.room_id" class="option">
            <div class="grow">
              <div class="row wrap">
                <strong>{{ r.room_name }}</strong><small class="muted">余 {{ r.stock }} 间</small>
              </div>
              <el-popover trigger="click" :width="260" placement="bottom-start">
                <template #reference
                  ><button class="rule" :class="{ special: !r.policy.free_cancel }">
                    {{ r.policy.hint }} <Icon name="info" :size="13" /></button
                ></template>
                <strong>{{ r.policy.policy_name }} v{{ r.policy.version }}</strong>
                <p>{{ r.policy.clause }}</p>
              </el-popover>
              <select
                v-if="usable(r).length"
                class="vouchers"
                aria-label="选择优惠券"
                v-model="selected[r.room_id]"
                :disabled="busy || changing"
              >
                <option :value="undefined">不使用优惠券</option>
                <option v-for="c in usable(r)" :key="c.claim_id" :value="c.claim_id">
                  {{ c.name }} · 减 {{ yuan(c.discount) }}
                </option>
              </select>
            </div>
            <div class="price">
              <span v-if="chosen(r)" class="muted small"
                ><s>{{ yuan(r.price) }}</s> 券后 </span
              >{{ yuan(r.price - (chosen(r)?.discount || 0)) }}
            </div>
            <el-button
              v-if="can('hotels:book')"
              :disabled="changing || busy"
              type="primary"
              plain
              @click="
                prepareAction({
                  kind: 'book_room',
                  room_id: r.room_id,
                  day: r.depart_date,
                  coupon_id: chosen(r)?.claim_id,
                })
              "
              >预订</el-button
            >
          </div>
        </section>
      </article>
    </section>
    <el-drawer
      v-if="reviewHotel"
      :model-value="true"
      title="住客评价"
      size="500px"
      @close="reviewHotel = null"
    >
      <div class="stack" v-loading="reviewLoading">
        <h2>{{ reviewHotel.city }} · {{ reviewHotel.hotel_name }}</h2>
        <div v-if="reviewError" class="notice bad">
          {{ reviewError }} <button class="link" @click="showReviews(reviewHotel)">重试</button>
        </div>
        <p v-else-if="!reviewLoading && !reviews.length" class="empty">暂时没有公开评价。</p>
        <GuestReview v-for="item in reviews" :key="item.id" :item="item" />
      </div>
    </el-drawer>
  </div>
</template>
<style scoped>
.vouchers {
  display: block;
  max-width: 100%;
  padding: 6px 8px;
  margin-top: 6px;
  border: 1px solid #bfd6cf;
  border-radius: 7px;
  background: #f4fbf8;
  font-size: 13px;
  color: var(--brand);
}
.price .muted {
  display: block;
  margin-bottom: 3px;
  text-align: right;
}

.hotel {
  display: grid;
  grid-template-columns: minmax(215px, 30%) 1fr;
  align-items: center;
  gap: 22px;
}
.intro {
  display: grid;
  gap: 12px;
}
.score {
  color: white;
  font-size: 16px;
  font-weight: 600;
  padding: 2px 8px;
  background: var(--brand);
  border-radius: 9px 9px 9px 2px;
}
.stars {
  display: flex;
  gap: 1px;
  color: #bc741d;
}
.option {
  display: flex;
  gap: 18px;
  align-items: center;
  padding: 15px 0;
}
.option + .option {
  border-top: 1px solid var(--line);
}
.option strong {
  font-size: 15px;
}
.option .rule {
  display: block;
  text-align: left;
  font-size: 13px;
  margin-top: 5px;
  color: var(--brand);
}
.rule:hover {
  text-decoration: underline;
}
.option .rule.special {
  color: var(--orange);
}
.el-checkbox {
  align-self: flex-end;
  min-height: 38px;
}
@media (max-width: 1050px) {
  .hotel {
    grid-template-columns: 1fr;
    gap: 8px;
  }
  .intro {
    gap: 8px;
  }
  .option {
    padding: 14px 0;
  }
  .option:last-child {
    padding-bottom: 0;
  }
}
@media (max-width: 640px) {
  .option {
    gap: 9px;
    flex-wrap: wrap;
  }
  .option .grow {
    flex-basis: 100%;
  }
  .price {
    margin-right: auto;
  }
  .filters > .el-button {
    margin-left: auto;
  }
  .intro .actions {
    gap: 6px;
  }
}
</style>
