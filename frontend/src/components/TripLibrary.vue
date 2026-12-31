<script setup>
import { ref, onMounted } from 'vue'
import { request } from '../api/client.js'
import TripResult from './TripResult.vue'
const list = ref([]),
  opened = ref(null),
  pending = ref(null),
  error = ref(''),
  busy = ref(false)
async function run(work) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await work()
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
function load() {
  run(async () => {
    list.value = await request('/trips/favorites')
  })
}
onMounted(load)
function open(item) {
  run(async () => {
    opened.value = await request('/trips/favorites/' + item.id)
  })
}
function remove(item) {
  run(async () => {
    await request('/trips/favorites/' + item.id, { method: 'DELETE' })
    list.value = list.value.filter((p) => p.id !== item.id)
    pending.value = null
  })
}
</script>
<template>
  <section aria-label="收藏列表" class="library" :aria-busy="busy">
    <div v-if="error" class="notice bad" role="alert">
      {{ error }} <button class="link" @click="load">刷新列表</button>
    </div>
    <template v-if="opened">
      <button class="link" @click="opened = null"><Icon name="left" :size="15" />返回收藏列表</button>
      <TripResult :plan="opened" :can-replace="false" archived />
    </template>
    <template v-else>
      <p class="muted small" role="status">
        {{ busy ? '正在读取收藏…' : '已收藏 ' + list.length + ' 条行程 · 仅当前账号可见' }}
      </p>
      <div v-if="!busy && !list.length && !error" class="surface empty">
        <Icon name="map" :size="32" />
        <h2>还没有收藏的行程</h2>
        <p>规划好路线后，点击「收藏行程」即可在这里查看。</p>
      </div>
      <article class="surface between wrap" v-for="item in list" :key="item.id">
        <div>
          <h3>{{ item.city }} · {{ item.days }} 日行程</h3>
          <p class="muted small">{{ item.start }} 出发　全程估算 ¥{{ item.cost.toLocaleString() }}</p>
          <p>{{ item.highlights.join(' → ') }}</p>
        </div>
        <div class="actions">
          <template v-if="pending === item.id">
            <span class="small">确定移除此条收藏？</span>
            <button class="link" :disabled="busy" @click="pending = null">取消</button>
            <button class="link danger" :disabled="busy" @click="remove(item)">确认移除</button>
          </template>
          <template v-else>
            <el-button :disabled="busy" @click="open(item)">查看行程</el-button>
            <button class="link danger" :disabled="busy" @click="pending = item.id">移除收藏</button>
          </template>
        </div>
      </article>
    </template>
  </section>
</template>
<style scoped>
.library {
  display: grid;
  min-width: 0;
  gap: 15px;
  grid-template-columns: minmax(0, 1fr);
}
.library article {
  gap: 12px;
}
.library article p {
  margin-top: 5px;
}
.library .actions {
  gap: 14px;
  flex-wrap: wrap;
}
.library .link {
  min-height: 36px;
}
.library article h3 {
  font-size: 18px;
}
.library .empty {
  padding-block: 56px;
  text-align: center;
}
.library .empty :deep(svg) {
  margin: 0 auto 14px;
  color: var(--brand);
}
</style>
