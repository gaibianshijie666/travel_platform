<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { state, request, params } from '../api/client.js'
import ChartPanel from '../components/ChartPanel.vue'
const today = state.mode.today
const query = reactive({
  start: today.slice(0, 8) + '01',
  end: today,
  city: state.user.scope_city || '',
  hotel_id: null,
  metric: 'orders',
  group: 'day',
  comparison: '',
})
const result = ref(null),
  error = ref(''),
  busy = ref(false)
const groups = { day: '按日', month: '按月', city: '按城市', hotel: '按酒店' }
const draft = computed(() => {
  const a = result.value?.analysis
  if (!a) return ''
  const range = a.plan.start + ' 至 ' + a.plan.end
  const area = a.plan.city ? a.scope : '全部城市'
  return range + ' ' + area + '的' + a.metric.name + '，' + a.group_label + '统计' + a.plan.comparison
})
const cities = computed(() => [...new Set(state.destinations.map((d) => d.city))])
const hotels = computed(() => state.destinations.filter((h) => !query.city || query.city === h.city))
const number = (value, unit) =>
  Number(value).toLocaleString('zh-CN', {
    maximumFractionDigits: 2,
    minimumFractionDigits: unit === '元' ? 2 : 0,
  })
let token = 0
async function analyze() {
  const seq = ++token
  busy.value = true
  error.value = ''
  try {
    if (!query.start || !query.end || query.start > query.end) throw new Error('请选择有效的起止日期。')
    const data = await request('/stats/overview?' + params(query))
    if (seq === token) result.value = data
  } catch (e) {
    if (seq === token) error.value = e.message
  } finally {
    if (seq === token) busy.value = false
  }
}
const exporting = ref(false)
async function download() {
  if (!result.value || exporting.value) return
  exporting.value = true
  try {
    const plan = result.value.analysis.plan
    const resp = await request('/stats/export?' + params(plan), { stream: true })
    const url = URL.createObjectURL(await resp.blob())
    const a = document.createElement('a')
    a.download = '经营报表-' + plan.start + '至' + plan.end + '.xlsx'
    a.href = url
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 30000)
  } catch (e) {
    error.value = e.message
  } finally {
    exporting.value = false
  }
}
function lastMonth() {
  const d = new Date(today.slice(0, 8) + '01T12:00:00Z')
  d.setUTCDate(0)
  query.end = d.toISOString().slice(0, 10)
  query.start = query.end.slice(0, 8) + '01'
  analyze()
}
watch(() => state.revision, analyze)
onMounted(analyze)

function adjust(update) {
  Object.assign(query, update)
  analyze()
}
</script>
<template>
  <div class="page">
    <div class="page-title">
      <div>
        <h1>经营概览</h1>
        <p>点击指标查看分组结果。金额以人民币计，数据来自模拟订单。</p>
      </div>
      <div class="actions">
        <el-button
          type="primary"
          :loading="exporting"
          :disabled="!result || busy || !!error"
          @click="download"
          >导出 Excel</el-button
        ><el-button @click="lastMonth">上月</el-button
        ><el-button @click="adjust({ start: today.slice(0, 8) + '01', end: today })">本月</el-button>
      </div>
    </div>
    <form class="filters surface" @submit.prevent="analyze">
      <label class="field"
        ><span>开始日期</span
        ><el-date-picker
          v-model="query.start"
          type="date"
          :clearable="false"
          value-format="YYYY-MM-DD"
          aria-label="开始日期"
      /></label>
      <label class="field"
        ><span>结束日期</span
        ><el-date-picker
          v-model="query.end"
          type="date"
          :clearable="false"
          value-format="YYYY-MM-DD"
          aria-label="结束日期"
      /></label>
      <label class="field"
        ><span>城市</span
        ><el-select
          v-model="query.city"
          placeholder="全部城市"
          aria-label="城市"
          clearable
          :disabled="!!state.user.scope_city"
          @change="query.hotel_id = null"
        >
          <el-option v-for="city in cities" :value="city" :label="city" :key="city" /> </el-select
      ></label>
      <label class="field wide"
        ><span>酒店</span
        ><el-select v-model="query.hotel_id" placeholder="全部酒店" clearable filterable aria-label="酒店">
          <el-option
            v-for="h in hotels"
            :value="h.id"
            :label="h.city + ' · ' + h.name"
            :key="h.id"
          /> </el-select
      ></label>
      <label class="field"
        ><span>时段对照</span
        ><el-select v-model="query.comparison" aria-label="时段对照"
          ><el-option label="不比较" value="" /><el-option label="同比" value="同比" /><el-option
            label="环比"
            value="环比" /></el-select
      ></label>
      <el-button type="primary" native-type="submit" :loading="busy">查询</el-button>
    </form>
    <p v-if="error" class="notice bad" role="alert">{{ error }}</p>
    <div v-loading="busy" class="stack" v-if="result && !error">
      <div class="metrics">
        <button
          v-for="(m, key) in result.metrics"
          :key="key"
          :class="{ chosen: result.analysis.plan.metric === key }"
          @click="adjust({ metric: key })"
          :aria-pressed="result.analysis.plan.metric === key"
        >
          <span class="between"
            >{{ m.name }}<el-tooltip :content="m.definition"><Icon name="info" :size="14" /></el-tooltip
          ></span>
          <strong>{{ m.no_sample ? '—' : number(m.value, m.unit) }}</strong><small>{{ m.unit }}</small>
        </button>
      </div>
      <section class="surface stack">
        <div class="between wrap">
          <div class="tabs">
            <button
              v-for="(label, key) in groups"
              :key="key"
              :aria-pressed="result.analysis.plan.group === key"
              @click="adjust({ group: key })"
            >
              {{ label }}
            </button>
          </div>
          <router-link class="link" :to="{ name: 'chat', query: { draft } }"
            ><Icon name="chat" />带入对话</router-link
          >
        </div>
        <ChartPanel :data="result.analysis" />
      </section>
    </div>
    <div v-else-if="busy" v-loading="busy" class="empty" />
  </div>
</template>
<style scoped>
.filters > .field {
  max-width: none;
}
.metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.metrics button {
  padding: 18px 20px;
  text-align: left;
  background: white;
  border: 1px solid var(--line);
  border-radius: 13px;
}
.metrics button:hover {
  border-color: #75a59d;
}
.metrics button.chosen {
  background: var(--brand);
  border-color: var(--brand);
  color: white;
}
.metrics span {
  color: var(--muted);
  font-size: 13px;
  margin-bottom: 5px;
}
.metrics strong {
  font-size: clamp(22px, 1.85vw, 30px);
  font-weight: 600;
  line-height: 1.4;
  font-variant-numeric: tabular-nums;
}
.metrics small {
  margin-left: 7px;
  color: var(--muted);
}
.chosen span,
.chosen small {
  color: #def2ee;
}
.tabs {
  display: flex;
  gap: 3px;
  background: var(--quiet);
  padding: 4px;
  border-radius: 10px;
}
.tabs button {
  padding: 5px 15px;
  font-size: 13px;
  color: var(--muted);
  border-radius: 7px;
}
.tabs button[aria-pressed='true'] {
  color: var(--brand);
  font-weight: 600;
  background: white;
  box-shadow: 0 1px 4px #162f3315;
}
@media (max-width: 1090px) {
  .metrics button {
    padding: 13px;
  }
  .metrics {
    gap: 9px;
  }
  .metrics strong {
    font-size: 20px;
  }
}
@media (max-width: 780px) {
  .metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .tabs button {
    padding: 4px 10px;
  }
  .metrics small {
    margin-left: 4px;
  }
  .metrics span {
    font-size: 12px;
  }
}
</style>
