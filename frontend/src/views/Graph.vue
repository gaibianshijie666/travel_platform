<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { request, params } from '../api/client.js'
const route = useRoute(),
  router = useRouter()
const graph = ref(),
  busy = ref(false),
  error = ref(''),
  index = ref(0)
const start = ref('武侯祠'),
  topic = ref(''),
  relation = ref('')
const chosen = computed(() => graph.value?.paths[index.value])
const evidence = computed(() => {
  if (!chosen.value) return []
  return [...new Set([...chosen.value.path.map((p) => p.ref), chosen.value.fact])].map(
    (n) => graph.value.citations[n - 1],
  )
})
let generation = 0
async function load() {
  const run = ++generation
  error.value = ''
  busy.value = true
  start.value = route.query.start || '武侯祠'
  topic.value = route.query.topic || ''
  relation.value = route.query.relation || ''
  try {
    const result = await request(
      '/rag/graph?' + params({ start: start.value, topic: topic.value, relation: relation.value }),
    )
    if (run === generation) {
      index.value = 0
      graph.value = result
    }
  } catch (e) {
    if (run === generation) error.value = e.message
  } finally {
    if (run === generation) busy.value = false
  }
}
function go(place = start.value, reset = false) {
  router.push({
    name: 'graph',
    query: { start: place, topic: reset ? '' : topic.value, relation: reset ? '' : relation.value },
  })
}
watch(() => route.fullPath, load)
onMounted(load)
</script>
<template>
  <div class="page graph-page">
    <div class="page-title">
      <div>
        <h1>从一站，找到下一站</h1>
        <p>沿已发布的游览手记与路线，最多追溯两步。选择地点可查看每一步的出处。</p>
      </div>
      <router-link
        class="link"
        :to="{ name: 'chat', query: { draft: start + '附近有什么适合' + (topic || '拍照') + '的地方？' } }"
        >带入对话 →</router-link
      >
    </div>
    <div v-if="error" class="notice bad" role="alert">
      {{ error }}<button class="link" @click="load">重试</button
      ><button class="link" @click="go('武侯祠', true)">重置条件</button>
    </div>
    <div v-if="graph" class="stack" v-loading="busy">
      <div class="surface controls">
        <label
          >城市<select
            aria-label="图谱城市"
            :value="graph.city"
            @change="go(graph.catalog[$event.target.value][0], true)"
          >
            <option v-for="(_, c) in graph.catalog" :key="c">{{ c }}</option>
          </select></label
        >
        <label
          >起点<select aria-label="图谱起点" v-model="start" @change="go()">
            <option v-for="place in graph.catalog[graph.city]" :key="place">{{ place }}</option>
          </select></label
        >
        <label
          >关系<select aria-label="地点关系" v-model="relation" @change="go()">
            <option value="">全部关系</option>
            <option>附近顺路</option>
            <option>同线下一站</option>
            <option>备选地点</option>
          </select></label
        >
        <label
          >兴趣<select aria-label="图谱兴趣" v-model="topic" @change="go()">
            <option value="">不限兴趣</option>
            <option v-for="tag in graph.themes" :key="tag">{{ tag }}</option>
          </select></label
        >
      </div>
      <section class="surface spread" v-if="chosen && !error">
        <div>
          <div class="between">
            <h2>{{ graph.city }}地点关系</h2>
            <span class="muted small">{{ graph.nodes }} 处地点 · {{ graph.edges }} 条关系</span>
          </div>
          <div class="tree">
            <div class="root">
              <Icon name="pin" :size="20" /><b>{{ graph.start }}</b>
            </div>
            <div class="branches">
              <button
                class="branch"
                type="button"
                v-for="(item, i) in graph.paths"
                :key="item.place"
                :aria-pressed="index === i"
                @click="index = i"
              >
                <span
                  >{{ item.path.length === 2 ? '经' + item.path[0].to + ' · ' : ''
                  }}{{ item.path.at(-1).relation }}</span
                >
                <strong>{{ item.place }}</strong><small>{{ item.tags.join(' / ') }}</small>
              </button>
            </div>
          </div>
        </div>
        <aside>
          <div class="between wrap">
            <h2>{{ chosen.place }}</h2>
            <button class="link" @click="go(chosen.place, true)">设为起点 →</button>
          </div>
          <p class="path">
            {{ graph.start }}
            <span v-for="step in chosen.path" :key="step.to">→ {{ step.to }} [{{ step.ref }}] </span>
          </p>
          <p>{{ chosen.description }} [{{ chosen.fact }}]</p>
          <h3>查看关系依据</h3>
          <details v-for="(cite, i) in evidence" :key="cite.chunk_id" :open="i === 0">
            <summary>[{{ cite.index }}] {{ cite.heading_path }}</summary>
            <p class="small">{{ cite.snippet }}</p>
            <p class="small muted">{{ cite.source }} · v{{ cite.version }} · 第 {{ cite.line }} 行</p>
          </details>
        </aside>
      </section>
      <div class="surface empty" v-else-if="!error">
        暂未找到符合条件的地点。<button class="link" @click="go(start, true)">清除筛选</button>
      </div>
    </div>
  </div>
</template>
<style scoped>
.controls,
.spread,
.tree {
  display: grid;
  gap: 16px;
}
.controls {
  grid-template-columns: 1fr 1.65fr 1fr 1fr;
}
label {
  display: grid;
  gap: 5px;
  font-size: 13px;
  color: var(--muted);
  min-width: 0;
}
select {
  padding: 0 9px;
  height: 38px;
  font: inherit;
  min-width: 0;
  border: 1px solid #cddbd7;
  border-radius: 8px;
  background: white;
  color: var(--ink);
}
.spread {
  grid-template-columns: 1.2fr 1fr;
  gap: 30px;
  min-width: 0;
}
h2 {
  font-size: 18px;
}
.tree {
  margin: 22px 0 4px;
  grid-template-columns: minmax(90px, 1fr) minmax(135px, 1.8fr);
  align-items: center;
  gap: 50px;
}
.root {
  background: var(--brand);
  color: white;
  border-radius: 13px;
  padding: 18px 10px;
  display: grid;
  justify-items: center;
  text-align: center;
  gap: 4px;
  position: relative;
}
.root:after,
.branch:before,
.branch:after {
  content: '';
  position: absolute;
  top: 50%;
  width: 25px;
  height: 1px;
  background: #95bfb5;
}
.root:after {
  right: -25px;
}
.branches {
  display: grid;
  gap: 12px;
}
.branch {
  display: grid;
  gap: 2px;
  text-align: left;
  position: relative;
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 10px 14px;
}
.branch span,
.branch small {
  font-size: 12px;
  color: var(--muted);
}
.branch strong {
  font-size: 16px;
  color: var(--pine);
}
.branch:hover,
.branch[aria-pressed='true'] {
  background: var(--mint);
  border-color: #4d9482;
}
.branch:before {
  left: -26px;
}
.branch:after {
  width: 1px;
  left: -26px;
  top: -8px;
  bottom: -8px;
  height: auto;
}
.branch:first-child:after {
  top: 50%;
}
.branch:last-child:after {
  bottom: 50%;
}
.branch:only-child:after {
  display: none;
}
aside {
  border-left: 1px solid var(--line);
  padding-left: 26px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.path {
  padding: 14px 0;
  color: var(--brand);
  font-size: 13px;
}
h3 {
  font-size: 14px;
  margin: 23px 0 10px;
}
details {
  padding: 13px 0;
  border-top: 1px solid var(--line);
}
summary {
  cursor: pointer;
  color: var(--brand);
}
details p {
  margin-top: 8px;
  line-height: 1.8;
}
@media (max-width: 1050px) {
  .spread {
    grid-template-columns: 1fr;
  }
  aside {
    border: 0;
    border-top: 1px solid var(--line);
    padding: 18px 0 0;
  }
  .controls {
    grid-template-columns: 1fr 1fr;
  }
}
@media (max-width: 540px) {
  .tree {
    grid-template-columns: 90px minmax(0, 1fr);
    gap: 32px;
  }
  .root:after {
    right: -16px;
    width: 16px;
  }
  .branch:before {
    left: -17px;
    width: 16px;
  }
  .branch:after {
    left: -17px;
  }
  .branch {
    padding: 8px;
  }
  .branch strong {
    font-size: 14px;
  }
}
</style>
