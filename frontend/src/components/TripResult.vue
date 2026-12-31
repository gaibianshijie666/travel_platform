<script setup>
import { computed, ref, watch, defineAsyncComponent } from 'vue'
import { can, dayAfter, post, notifyError } from '../api/client.js'
const TripMap = defineAsyncComponent(() => import('./TripMap.vue'))
const props = defineProps({
  plan: { type: Object, required: true },
  compact: Boolean,
  archived: Boolean,
  canReplace: { type: Boolean, default: true },
})
const saving = ref(false),
  favorited = ref(false),
  downloading = ref(false)
async function savePlan() {
  if (saving.value || favorited.value) return
  saving.value = true
  const plan = props.plan
  try {
    const { city, start, people, days, budget, pace, interests, avoid } = plan.preferences
    const route = plan.days.map((d) => d.stops.map((p) => p.name))
    await post('/trips/favorites', {
      preferences: { city, start, people, days, budget, pace, interests, avoid },
      route,
    })
    if (props.plan === plan) favorited.value = true
  } catch (e) {
    notifyError(e)
  } finally {
    saving.value = false
  }
}
async function download() {
  if (downloading.value) return
  const plan = props.plan
  downloading.value = true
  try {
    const { tripPdf } = await import('./tripPdf.js')
    const url = URL.createObjectURL(await tripPdf(plan))
    const link = document.createElement('a')
    link.download = '行屿旅行-' + plan.preferences.city + '-' + plan.preferences.start + '.pdf'
    link.href = url
    document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 60000)
  } catch (e) {
    notifyError(e)
  } finally {
    downloading.value = false
  }
}
const emit = defineEmits(['exclude'])
const active = ref(0),
  index = ref(0),
  open = ref(!props.compact)
const day = computed(() => props.plan.days[index.value]),
  prefs = computed(() => props.plan.preferences)
watch(
  () => props.plan,
  (next, prev) => {
    favorited.value = false
    if (
      next.preferences.city !== prev.preferences.city ||
      next.preferences.start !== prev.preferences.start ||
      next.days.length !== prev.days.length
    )
      index.value = 0
    active.value = 0
  },
)
function select(i) {
  index.value = i
  active.value = 0
}
</script>
<template>
  <section class="route-book" :class="{ compact }">
    <header class="between wrap">
      <div>
        <h2>{{ prefs.city }} · {{ prefs.days }} 日行程</h2>
        <p class="muted small">{{ prefs.people }} 人同行　{{ prefs.pace }}节奏　{{ plan.mode }}</p>
      </div>
      <div class="money">
        <span>全程估算</span> <strong>¥{{ plan.cost.toLocaleString() }}</strong>
      </div>
    </header>
    <div class="budget">
      活动 ¥{{ plan.activity }}　餐饮 ¥{{ plan.meals }}　交通 ¥{{ plan.transit }}
      <span v-if="prefs.budget">　预算余量 ¥{{ prefs.budget - plan.cost }}</span>
    </div>
    <div class="tools">
      <button class="link" v-if="!archived" :disabled="saving || favorited" @click="savePlan">
        <Icon :name="favorited ? 'tick' : 'star'" :size="15" />{{
          saving ? '收藏中…' : favorited ? '已收藏' : '收藏行程'
        }}
      </button>
      <button class="link" :disabled="downloading" @click="download">
        <Icon name="doc" :size="15" />{{ downloading ? '正在生成…' : '导出 PDF' }}
      </button>
      <span v-if="favorited" role="status" class="muted small">可在行程规划的「我的收藏」查看</span>
    </div>
    <nav aria-label="行程日期">
      <button v-for="(d, i) in plan.days" :key="d.date" @click="select(i)" :aria-pressed="index === i">
        第 {{ i + 1 }} 天 <small>{{ d.date.slice(5) }}</small>
      </button>
    </nav>
    <div class="spread">
      <div class="agenda">
        <div class="between">
          <strong>{{ day.date }}</strong><span class="small muted"
            >当日 ¥{{ day.cost }} · 直线 {{ day.distance }} km</span
          >
        </div>
        <div v-for="(p, i) in day.stops" :key="p.name" class="point" :class="{ selected: active === i }">
          <p class="transfer" v-if="i">
            直线 {{ p.distance }} km · 转场预留 {{ p.transfer }} 分钟<span v-if="p.break_minutes">
              · 午休 60 分钟</span
            >
          </p>
          <button class="station" @click="active = i" :aria-pressed="active === i">
            <span>{{ i + 1 }}</span><b>{{ p.name }}</b
            ><time>{{ p.arrival }} – {{ p.leave }}</time>
          </button>
          <p class="idea">{{ p.idea }}。</p>
          <p v-if="active === i" class="small muted">{{ p.tip }}。</p>
          <div class="between small">
            <span class="muted">{{ p.tags.join(' / ') }}　¥{{ p.cost }} / 人</span
            ><button class="link" v-if="!compact && canReplace" @click="emit('exclude', p.name)">
              换一站
            </button>
          </div>
        </div>
      </div>
      <div class="map-side">
        <button v-if="compact" class="link" @click="open = !open">
          {{ open ? '收起' : '展开' }}路线地图
        </button>
        <template v-if="open">
          <TripMap :stops="day.stops" :active="active" @focus="active = $event" />
          <p class="small muted">
            时间线为直线距离及估算转场时间，驾车路线以地图为准。<a
              class="link"
              target="_blank"
              rel="noopener noreferrer"
              :href="
                'https://www.openstreetmap.org/?mlat=' +
                day.stops[active].lat +
                '&mlon=' +
                day.stops[active].lon +
                '#map=16/' +
                day.stops[active].lat +
                '/' +
                day.stops[active].lon
              "
              >查看选中地点 ↗</a
            >
          </p>
        </template>
        <router-link
          class="link"
          v-if="can('hotels:book') && day.date >= dayAfter(0) && day.date <= dayAfter(365)"
          :to="{ name: 'hotels', query: { city: prefs.city, day: day.date } }"
          >查 {{ prefs.city }} 当晚酒店 →</router-link
        >
      </div>
    </div>
    <p class="muted small foot">{{ plan.disclaimer }}</p>
  </section>
</template>
<style scoped>
.tools {
  display: flex;
  gap: 4px 18px;
  align-items: center;
  flex-wrap: wrap;
  margin-top: 7px;
}
.tools button {
  min-height: 34px;
  font-size: 13px;
}
.tools button:disabled {
  cursor: default;
  color: var(--muted);
}

.route-book {
  background: white;
  padding: 24px;
  border-radius: 16px;
  border: 1px solid var(--line);
  min-width: 0;
  container-type: inline-size;
}
.route-book.compact {
  padding: 14px;
  margin-top: 14px;
}
h2 {
  font-size: 21px;
  letter-spacing: 0.04em;
}
.money {
  color: var(--brand);
  font-size: 13px;
}
.money strong {
  font-size: 25px;
  margin-left: 5px;
}
.budget {
  color: #456266;
  margin-top: 9px;
  font-size: 13px;
}
nav {
  display: flex;
  gap: 24px;
  border-bottom: 1px solid var(--line);
  margin: 10px 0 18px;
  overflow: auto;
}
nav button {
  padding: 10px 0;
  white-space: nowrap;
  color: var(--muted);
  border-bottom: 3px solid transparent;
}
nav button[aria-pressed='true'] {
  color: var(--brand);
  font-weight: 700;
  border-color: var(--brand);
}
nav small {
  font-variant-numeric: tabular-nums;
}
.spread {
  display: grid;
  grid-template-columns: minmax(310px, 0.88fr) minmax(0, 1.12fr);
  gap: 28px;
}
.map-side {
  display: flex;
  flex-direction: column;
  gap: 9px;
  min-width: 0;
}
.map-side :deep(.atlas) {
  flex: 1;
}
.agenda {
  min-width: 0;
}
.point {
  position: relative;
  padding: 13px 0 0 36px;
}
.point:before {
  content: '';
  position: absolute;
  left: 12px;
  top: 0;
  bottom: 0;
  border-left: 1px dashed #9bb7af;
}
.point:nth-child(2):before {
  top: 22px;
}
.point:last-child:before {
  bottom: calc(100% - 54px);
}
.station {
  display: flex;
  align-items: center;
  width: 100%;
  gap: 6px;
  text-align: left;
}
.station span {
  position: absolute;
  left: 0;
  text-align: center;
  font-weight: 700;
  background: var(--brand);
  color: white;
  width: 25px;
  height: 25px;
  border-radius: 50%;
}
.selected .station span {
  background: #b64d13;
}
.station time {
  font-variant-numeric: tabular-nums;
  margin-left: auto;
  font-size: 12px;
  white-space: nowrap;
}
.station b {
  font-size: 16px;
}
.idea {
  margin: 4px 0;
  line-height: 1.6;
}
.point .between {
  margin-top: 5px;
}
.transfer {
  font-size: 12px;
  color: var(--muted);
  margin: 0 0 10px;
}
.foot {
  margin-top: 18px;
  border-top: 1px solid var(--line);
  padding-top: 13px;
}
@container (max-width:700px) {
  .spread {
    grid-template-columns: 1fr;
    gap: 15px;
  }
  .map-side {
    grid-row: 1;
  }
  .station b {
    font-size: 14px;
  }
  .station time {
    font-size: 11px;
  }
  nav {
    gap: 16px;
  }
  .point {
    padding-left: 31px;
  }
  .map-side :deep(.atlas) {
    min-height: 255px;
  }
}
@media (max-width: 680px) {
  .route-book {
    padding: 14px;
  }
  .money strong {
    font-size: 20px;
  }
}
</style>
