<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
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
function paint() {
  if (!map) return
  layer.clearLayers()
  const line = props.stops.map((p) => [p.lat, p.lon])
  const bounds = L.latLngBounds(line)
  map.fitBounds(bounds, { padding: [46, 48], maxZoom: 16, animate: false })
  L.polyline(line, { color: '#fff', weight: 8, opacity: 0.92 }).addTo(layer)
  L.polyline(line, { color: '#08685f', weight: 4, dashArray: '9 7' }).addTo(layer)
  markers = line.map((x, i) => {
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
watch(() => props.stops, paint)
watch(() => props.active, highlight)
onBeforeUnmount(() => {
  observer?.disconnect()
  map?.remove()
})
</script>
<template>
  <div class="atlas">
    <div class="sheet" ref="root" role="region" aria-label="当日行程地图"></div>
    <button type="button" class="reset" @click="paint">全览路线</button>
    <button type="button" v-if="offline" class="retry" @click="basemap">底图加载不全 · 重试</button>
  </div>
</template>
<style scoped>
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
