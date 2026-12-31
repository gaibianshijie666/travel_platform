<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch, nextTick } from 'vue'
import { yuan } from '../api/client.js'
const props = defineProps({ data: { type: Object, required: true }, compact: Boolean })
const container = ref()
const chartVisible = computed(() => props.data.chart_type && props.data.rows.length)
const format = (value) =>
  props.data.metric.unit === '元' ? yuan(value) : Number(value).toLocaleString('zh-CN')
function details(row) {
  const p = props.data.plan
  const q = {
    metric: p.metric,
    date_from: p.start,
    date_to: p.end,
    city: p.city,
    hotel_id: p.hotel_id || undefined,
  }
  if (p.group === 'hotel') q.hotel_id = row.hotel_id
  if (p.group === 'city') q.city = row.label
  if (p.group === 'day') q.date_from = q.date_to = row.label
  if (p.group === 'month') {
    const first = row.label + '-01'
    const end = new Date(first + 'T12:00:00Z')
    end.setUTCMonth(end.getUTCMonth() + 1, 0)
    const last = end.toISOString().slice(0, 10)
    q.date_from = first > p.start ? first : p.start
    q.date_to = last < p.end ? last : p.end
  }
  return { name: 'orders', query: q }
}
let chart,
  observer,
  disposed = false,
  runId = 0
async function draw() {
  const key = ++runId
  await nextTick()
  if (!container.value || !chartVisible.value) return
  const { init } = await import('../api/charts.js')
  if (disposed || !container.value || key !== runId) return
  if (!chart) {
    chart = init(container.value)
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(container.value)
  }
  const { chart_type: type, rows, metric, plan } = props.data
  const line = type === 'line'
  const scroll = rows.length > (props.compact ? 5 : 8) && !line
  const labels = rows.map((r) => r.label)
  const color = '#08685f'
  chart.setOption(
    {
      animation: !window.matchMedia('(prefers-reduced-motion: reduce)').matches,
      animationDuration: 300,
      grid: { left: 12, right: 18, top: 25, bottom: scroll ? 53 : 12, containLabel: true },
      tooltip: { trigger: 'axis', renderMode: 'richText', confine: true, valueFormatter: format },
      xAxis: {
        type: 'category',
        data: labels,
        boundaryGap: !line,
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#d3dfdc' } },
        axisLabel: {
          color: '#526668',
          fontSize: 11,
          hideOverlap: true,
          interval: 'auto',
          margin: 15,
          formatter: (label) => (plan.group === 'day' ? label.slice(5) : label.replace(' · ', '\n')),
        },
      },
      yAxis: {
        type: 'value',
        minInterval: ['元', '%'].includes(metric.unit) ? 0.01 : 1,
        axisLabel: { color: '#5f7277', fontSize: 11 },
        splitLine: { lineStyle: { color: '#e5edeb', type: 'dashed' } },
      },
      dataZoom: scroll
        ? [
            {
              type: 'slider',
              startValue: 0,
              endValue: props.compact ? 3 : 6,
              height: 16,
              bottom: 6,
              showDetail: false,
              borderColor: 'transparent',
              fillerColor: '#bfdfd6',
              brushSelect: false,
            },
          ]
        : [],
      series: [
        {
          type,
          name: metric.name,
          data: rows.map((r) => r.value),
          color,
          showSymbol: rows.length < 25,
          areaStyle: line ? { color: '#e0f1ed', opacity: 0.65 } : undefined,
          symbol: 'circle',
          symbolSize: 6,
          barMaxWidth: 44,
          itemStyle: line ? {} : { borderRadius: [5, 5, 0, 0] },
          lineStyle: { width: 2.5 },
        },
      ],
    },
    true,
  )
}
onMounted(draw)
watch(() => props.data, draw)
onBeforeUnmount(() => {
  disposed = true
  observer?.disconnect()
  chart?.dispose()
  chart = null
})
</script>
<template>
  <section class="analysis" :class="{ compact }">
    <div class="between wrap">
      <h3>{{ data.metric.name }} · {{ data.group_label }}</h3>
      <strong class="price"
        >{{ data.no_sample ? '无样本' : format(data.total)
        }}{{ data.no_sample || data.metric.unit === '元' ? '' : data.metric.unit }}</strong
      >
    </div>
    <div class="muted small">{{ data.plan.start }} 至 {{ data.plan.end }}　{{ data.scope }}</div>
    <p class="definition" v-if="data.comparison">
      {{ data.plan.comparison }} · {{ data.comparison.start }} 至 {{ data.comparison.end }} 合计
      {{ data.comparison.total == null ? '无样本' : data.comparison.total + data.metric.unit }}，{{
        data.comparison.change
      }}
    </p>
    <div ref="container" v-show="chartVisible" class="chart" role="img" :aria-label="data.summary"></div>
    <p v-if="!data.rows.length" class="empty">这个范围内暂无记录。</p>
    <p class="definition">
      {{ data.metric.definition }}。{{
        ['users', 'hotels', 'refund_orders'].includes(data.plan.metric)
          ? '各组可能重复，合计已独立去重。'
          : ''
      }}
    </p>
    <details>
      <summary>核对数据与 SQL</summary>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{{ data.group_label }}</th>
              <th>{{ data.metric.name }}（{{ data.metric.unit }}）</th>
              <template v-if="data.comparison && ['city', 'hotel'].includes(data.plan.group)"
                ><th>基期</th>
                <th>变化</th></template
              >
              <th>明细</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in data.rows" :key="r.hotel_id || r.label">
              <td>{{ r.label }}</td>
              <td>{{ format(r.value) }}</td>
              <template v-if="data.comparison && ['city', 'hotel'].includes(data.plan.group)"
                ><td>{{ r.baseline == null ? '—' : format(r.baseline) }}</td>
                <td>{{ r.change }}</td></template
              >
              <td>
                <router-link class="link" v-if="r.value" :to="details(r)">查订单</router-link
                ><span v-else>—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="small muted">
        时间字段 {{ data.metric.date_field }}，北京时间，含首尾两天。趋势图缺少记录的日期按零显示。
      </p>
      <pre>{{ data.sql }}</pre>
      <pre v-if="data.comparison">基期查询 · {{ data.comparison.sql }}</pre>
    </details>
  </section>
</template>
<style scoped>
.analysis {
  min-width: 0;
  font-size: 14px;
}
.compact {
  background: white;
  border: 1px solid var(--line);
  border-radius: 13px;
  margin-top: 14px;
  padding: 15px;
}
.chart {
  width: 100%;
  height: 310px;
}
.compact .chart {
  height: 235px;
}
.definition {
  font-size: 13px;
  color: var(--muted);
  padding: 10px 0;
}
details {
  border-top: 1px solid var(--line);
  padding-top: 10px;
}
summary {
  cursor: pointer;
  color: var(--brand);
  font-size: 13px;
  font-weight: 550;
}
.table-wrap {
  max-height: 280px;
  margin: 10px 0;
}
th,
td {
  padding: 9px 11px;
}
pre {
  padding: 12px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  background: var(--quiet);
  border-radius: 10px;
  margin-bottom: 0;
  color: #325659;
  font-size: 12px;
}
@media (max-width: 680px) {
  .chart {
    height: 240px;
  }
  .compact .chart {
    height: 200px;
  }
  .compact {
    padding: 12px;
  }
}
</style>
