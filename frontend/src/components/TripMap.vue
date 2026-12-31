<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { request } from '../api/client.js'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
const props = defineProps({ stops: { type: Array, required: true }, active: Number })
const emit = defineEmits(['focus'])
const root = ref(),
  offline = ref(false)
let map,
  layer,
  observer,
  markers = [],
  tiles
const road = ref(null),
  status = ref(''),
  loading = ref(false)
let controller
async function driving() {
  if (loading.value) return
  if (road.value) {
    road.value = null
    paint()
    return
  }
  const active = new AbortController()
  controller = active
  loading.value = true
  status.value = ''
  try {
    const data = await request('/routes/driving', {
      method: 'POST',
      body: { stops: props.stops.map((p) => p.name) },
      signal: active.signal,
    })
    if (controller !== active) return
    road.value = data
    paint()
  } catch (e) {
    if (controller === active && !active.signal.aborted) status.value = e.message + ' 已保留直线示意。'
  } finally {
    if (controller === active) loading.value = false
  }
}
function reset() {
  controller?.abort()
  controller = null
  road.value = null
  loading.value = false
  status.value = ''
  paint()
}
function paint() {
  if (!map) return
  layer.clearLayers()
  const stops = props.stops.map((p) => [p.lat, p.lon])
  const line = road.value?.line || stops
  const bounds = L.latLngBounds([...line, ...stops])
  map.fitBounds(bounds, { padding: [46, 48], maxZoom: 16, animate: false })
  L.polyline(line, { color: '#fff', weight: 8, opacity: 0.92 }).addTo(layer)
  L.polyline(line, { color: '#08685f', weight: 4, dashArray: road.value ? null : '9 7' }).addTo(layer)
  markers = stops.map((x, i) => {
    const label = props.stops[i].name
    const marker = L.marker(x, {
      title: label,
      alt: label,
      icon: L.divIcon({ className: 'waypoint', html: '<span>' + (i + 1) + '</span>', iconSize: [32, 32] }),
    }).addTo(layer)
    marker.on('click', () => emit('focus', i))
    const title = document.createElement('strong')
    title.textContent = label
    marker.bindTooltip(title, { direction: 'top', offset: [0, -15] })
    return marker
  })
  highlight()
}
function highlight() {
  markers.forEach((m, i) => {
    m.getElement().classList.toggle('chosen', i === props.active)
    if (i === props.active) {
      m.setZIndexOffset(1000)
      map.panInside(m.getLatLng(), { padding: [45, 45], animate: false })
      m.openTooltip()
    } else {
      m.setZIndexOffset(0)
      m.closeTooltip()
    }
  })
}
function basemap() {
  offline.value = false
  if (tiles) tiles.remove()
  tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution:
      '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
  })
  tiles.once('tileerror', () => {
    offline.value = true
  })
  tiles.addTo(map)
}
onMounted(() => {
  map = L.map(root.value, { scrollWheelZoom: false, attributionControl: true, zoomControl: false })
  L.control.zoom({ position: 'bottomright', zoomInTitle: '放大', zoomOutTitle: '缩小' }).addTo(map)
  L.control.scale({ imperial: false, position: 'bottomleft' }).addTo(map)
  layer = L.layerGroup().addTo(map)
  paint()
  basemap()
  observer = new ResizeObserver(() => {
    map.invalidateSize()
    paint()
  })
  observer.observe(root.value)
})
watch(() => props.stops, reset)
watch(() => props.active, highlight)
onBeforeUnmount(() => {
  controller?.abort()
  observer?.disconnect()
  map?.remove()
})
</script>
<template>
  <section class="driving" v-if="stops.length > 1">
    <button type="button" @click="driving" :disabled="loading">
      {{ loading ? '正在查路…' : road ? '切换直线示意' : '查询驾车路线' }}
    </button>
    <div aria-live="polite" class="small muted">
      <template v-if="road">
        <strong>{{ road.km }} 公里 · 约 {{ road.minutes }} 分钟</strong>（不含实时路况）
        <div v-for="(leg, i) in road.legs" :key="i">
          {{ i + 1 }} → {{ i + 2 }}　{{ leg.km }} 公里，约 {{ leg.minutes }} 分钟
        </div>
        <span v-if="road.max_walk_m > 100">道路定位点与景点参考点最多相差约 {{ road.max_walk_m }} 米。</span>
      </template>
      <template v-else>{{ status || '虚线表示游览顺序。查询时只向 OSRM 发送景点坐标。' }}</template>
    </div>
  </section>
  <div class="atlas">
    <div class="sheet" ref="root" role="region" aria-label="当日行程地图"></div>
    <button type="button" class="reset" @click="paint">全览路线</button>
    <button type="button" v-if="offline" class="retry" @click="basemap">底图加载不全 · 重试</button>
  </div>
</template>
<style scoped>
.driving {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px 12px;
}
.driving button {
  color: var(--brand);
  padding: 6px 10px;
  border: 1px solid #8fbfb2;
  border-radius: 8px;
  font-size: 13px;
}
.driving button:hover {
  background: var(--mint);
}
.driving .small {
  flex: 1 1 180px;
}
.driving strong {
  color: var(--ink);
}
.atlas {
  position: relative;
  isolation: isolate;
  min-height: 350px;
  border-radius: 13px;
  overflow: hidden;
}
.sheet {
  position: absolute;
  inset: 0;
  background-color: #e6f0eb;
  background-image:
    linear-gradient(#86a49629 1px, transparent 1px), linear-gradient(90deg, #86a49629 1px, transparent 1px);
  background-size: 32px 32px;
  font-family: inherit;
}
.sheet :deep(.waypoint span) {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: var(--brand);
  border: 3px solid white;
  color: white;
  font-weight: 700;
  box-shadow: 0 2px 7px #123f4050;
  font-size: 15px;
}
.sheet :deep(.waypoint.chosen span) {
  background: #b64d13;
  transform: scale(1.12);
}
.reset,
.retry {
  position: absolute;
  z-index: 1001;
  top: 12px;
  right: 12px;
  background: white;
  font-size: 12px;
  padding: 6px 12px;
  border: 1px solid var(--line);
  border-radius: 7px;
  color: var(--brand);
  font-weight: 600;
}
.retry {
  left: 12px;
  right: auto;
  color: var(--orange);
}
@media (max-width: 680px) {
  .atlas {
    min-height: 245px;
  }
}
</style>
