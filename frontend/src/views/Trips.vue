<script setup>
import { computed, nextTick, ref, reactive, onMounted, onBeforeUnmount, toRaw, watch } from 'vue'
import { state, dayAfter, request } from '../api/client.js'
import TripResult from '../components/TripResult.vue'
import TripLibrary from '../components/TripLibrary.vue'
const form = reactive({
  city: '大理',
  start: dayAfter(1),
  days: 2,
  people: 2,
  pace: '标准',
  budget: 1500,
  interests: ['自然', '人文'],
  avoid: [],
  notes: '',
})
const library = ref(false),
  memory = ref(null),
  saving = ref(false),
  clearing = ref(false),
  hint = ref(''),
  editor = ref()
const memorySummary = computed(() => {
  const p = memory.value
  if (!p) return ''
  return [
    p.city,
    p.days + ' 天',
    p.people + ' 人',
    p.pace,
    p.budget ? '¥' + p.budget : '预算不限',
    ...p.interests,
  ].join(' · ')
})
async function changeMemory(clear = false) {
  if (busy.value || saving.value || (!clear && !editor.value.reportValidity())) return
  saving.value = true
  error.value = ''
  hint.value = ''
  try {
    const { city, days, people, pace, budget, interests } = form
    const values = await request(
      '/trips/preferences',
      clear
        ? { method: 'DELETE' }
        : { method: 'PUT', body: { city, days, people, pace, budget: budget || null, interests } },
    )
    memory.value = clear ? null : values
    clearing.value = false
    hint.value = clear ? '已清除默认偏好，原有行程和收藏仍保留。' : '已保存，新会话规划时将使用这些条件。'
  } catch (e) {
    error.value = e.message
  } finally {
    saving.value = false
  }
}
function useMemory() {
  if (!memory.value) return
  Object.assign(form, structuredClone(toRaw(memory.value)), { avoid: [], notes: '' })
  if (!form.start || form.start < dayAfter(0)) form.start = dayAfter(1)
  hint.value = '已带入偏好，请核对出发日期后生成行程。'
  error.value = ''
}
const options = ref(null),
  plan = ref(null),
  busy = ref(false),
  error = ref(''),
  sample = ref(false)
const storage = 'xingyu.trip.' + state.user.id
const previousPlan = ref(null),
  initializing = ref(false),
  resultAnchor = ref(null),
  saved = ref(false)
const draftKey = storage + '.editing'
const inputs = Object.keys(form)
function read(key) {
  try {
    return JSON.parse(sessionStorage.getItem(key) || 'null')
  } catch {
    return null
  }
}
function write(key, value) {
  try {
    if (value)
      sessionStorage.setItem(
        key,
        JSON.stringify(value, (k, v) => (k === 'notes' ? '' : v)),
      )
    else sessionStorage.removeItem(key)
    return true
  } catch {
    return false
  }
}
function apply(prefs) {
  for (const key of inputs) form[key] = structuredClone(toRaw(prefs[key]))
}
const dirty = computed(
  () =>
    plan.value &&
    inputs.some((k) => JSON.stringify(form[k] || null) !== JSON.stringify(plan.value.preferences[k] || null)),
)
watch(form, () => {
  if (!initializing.value) write(draftKey, dirty.value || !plan.value ? form : null)
})
function reset() {
  if (!plan.value) return
  apply(plan.value.preferences)
  error.value = ''
}
function undo() {
  if (!previousPlan.value) return
  plan.value = previousPlan.value
  previousPlan.value = null
  reset()
  saved.value = write(storage, plan.value)
  sample.value = false
}
let controller
onBeforeUnmount(() => controller?.abort())
async function build(initial = false, exclude = '') {
  if (saving.value || busy.value || (exclude && dirty.value)) return
  hint.value = ''
  error.value = ''
  busy.value = true
  controller = new AbortController()
  try {
    const input = exclude
      ? { ...plan.value.preferences, avoid: [...plan.value.preferences.avoid, exclude] }
      : { ...form, budget: form.budget || null }
    const result = await request('/trips/plan', {
      method: 'POST',
      body: { ...input, use_ai: !initial },
      signal: controller.signal,
    })
    previousPlan.value = exclude ? plan.value : null
    plan.value = result
    sample.value = initial
    if (!initial) {
      apply(result.preferences)
      saved.value = write(storage, result)
      write(draftKey, null)
      await nextTick()
      if (!exclude && window.innerWidth < 740) resultAnchor.value?.scrollIntoView({ block: 'start' })
    }
  } catch (e) {
    if (e.name !== 'AbortError') error.value = e.message
  } finally {
    busy.value = false
  }
}
async function init() {
  if (initializing.value) return
  initializing.value = true
  error.value = ''
  controller = new AbortController()
  const stored = read(storage),
    draft = read(draftKey)
  if (stored?.preferences?.start >= dayAfter(0) && stored.days?.length) {
    apply(stored.preferences)
    plan.value = stored
    saved.value = true
  }
  try {
    options.value = await request('/trips/options', { signal: controller.signal })
    memory.value = options.value.defaults
    if (!plan.value) {
      if (memory.value) Object.assign(form, structuredClone(toRaw(memory.value)))
      await build(true)
    }
    if (draft?.start >= dayAfter(0) && options.value.cities[draft.city] && inputs.every((k) => k in draft))
      apply(draft)
  } catch (e) {
    if (e.name !== 'AbortError') error.value = e.message
  } finally {
    await nextTick()
    initializing.value = false
  }
}
onMounted(init)
</script>
<template>
  <div class="page trips">
    <div class="page-title">
      <div>
        <h1>行程规划</h1>
        <p>选好日期和想看的风景，把每天的行程串起来。</p>
      </div>
      <router-link
        class="link"
        :to="{
          name: 'chat',
          query: {
            draft:
              '帮我规划' +
              form.city +
              form.days +
              '日游，' +
              form.people +
              '人，' +
              form.interests.join('、') +
              '，' +
              form.start +
              '出发，节奏' +
              form.pace +
              (form.budget ? '，总预算' + form.budget + '元' : '预算不限') +
              form.avoid.map((x) => '，不去' + x).join(''),
          },
        }"
        >用对话规划 →</router-link
      >
    </div>
    <div class="tabs" role="group" aria-label="行程工作区">
      <button type="button" :aria-pressed="!library" @click="library = false">规划行程</button>
      <button type="button" :aria-pressed="library" :disabled="busy || saving" @click="library = true">
        我的收藏
      </button>
    </div>
    <TripLibrary v-if="library" />
    <template v-else>
      <form class="surface" ref="editor" v-if="options" @submit.prevent="build()">
        <fieldset :disabled="busy || saving">
          <div class="memory">
            <div class="grow">
              <strong>旅行偏好</strong>
              <p class="small muted">
                {{
                  memory
                    ? memorySummary
                    : '主动保存目的地、天数、人数、总预算、节奏和兴趣，不保存日期与备注。'
                }}
              </p>
            </div>
            <div class="actions" v-if="clearing">
              <span class="small">清除账号的默认偏好？</span>
              <button class="link" type="button" @click="clearing = false">取消</button>
              <button class="link danger" type="button" @click="changeMemory(true)">确认清除</button>
            </div>
            <div class="actions" v-else>
              <button v-if="memory" class="link" type="button" @click="useMemory">使用偏好</button>
              <button class="link" type="button" @click="changeMemory(false)">
                {{ memory ? '更新偏好' : '保存旅行偏好' }}
              </button>
              <button v-if="memory" class="link danger" type="button" @click="clearing = true">
                清除偏好
              </button>
            </div>
          </div>
          <p v-if="hint" role="status" class="memory-hint">{{ hint }}</p>
          <div class="controls">
            <label
              >目的地<select aria-label="目的地" v-model="form.city" @change="form.avoid = []">
                <option v-for="(_, city) in options.cities" :key="city">{{ city }}</option>
              </select></label
            >
            <label
              >出发日期<input
                type="date"
                required
                :min="dayAfter(0)"
                :max="dayAfter(730)"
                v-model="form.start"
            /></label>
            <label
              >天数<select aria-label="天数" v-model.number="form.days">
                <option v-for="n in 4" :key="n" :value="n">{{ n }} 天</option>
              </select></label
            >
            <label>人数<input type="number" min="1" max="12" required v-model.number="form.people" /></label>
            <label
              >总预算（元）<input
                type="number"
                min="1"
                max="1000000"
                placeholder="不限"
                v-model.number="form.budget"
            /></label>
            <label
              >节奏<select v-model="form.pace">
                <option>舒缓</option>
                <option>标准</option>
                <option>紧凑</option>
              </select></label
            >
          </div>
          <div class="interests">
            <button
              type="button"
              v-for="tag in options.interests"
              :key="tag"
              :aria-pressed="form.interests.includes(tag)"
              @click="
                form.interests = form.interests.includes(tag)
                  ? form.interests.filter((x) => x !== tag)
                  : [...form.interests, tag]
              "
            >
              {{ tag }}
            </button>
            <button
              class="skip"
              type="button"
              v-for="place in form.avoid"
              :key="place"
              @click="form.avoid = form.avoid.filter((x) => x !== place)"
            >
              排除 {{ place }} ×
            </button>
          </div>
          <div class="submit">
            <input
              maxlength="160"
              v-model="form.notes"
              aria-label="补充偏好"
              placeholder="补充偏好，例如想看日落，喜欢逛老街"
            /><el-button native-type="submit" type="primary" :loading="busy">{{
              state.mode.model ? 'AI 规划行程' : '生成行程'
            }}</el-button>
          </div>
        </fieldset>
      </form>
      <p v-if="error" class="notice bad" role="alert">
        {{ error }} {{ plan ? '下方仍是上次的行程。' : '' }}
        <button class="link" v-if="!options" @click="init">重新加载</button>
      </p>
      <div class="status muted small" ref="resultAnchor" aria-live="polite">
        <span v-if="busy || initializing"
          ><Icon class="spin" name="loading" :size="14" />
          {{ busy ? '正在核对路线、停留时间和预算…' : '正在加载目的地…' }}</span
        >
        <template v-else-if="dirty"
          ><span>规划条件已修改，生成后更新下方路线。</span
          ><button class="link" @click="reset">还原条件</button></template
        >
        <template v-else-if="previousPlan"
          ><span>已重新安排行程。</span
          ><button class="link" @click="undo"><Icon name="back" :size="14" />撤销换站</button></template
        >
        <span v-else-if="sample">以下是本地示例，修改条件后点击规划按钮。</span>
        <span v-else-if="plan">{{
          saved ? '最近生成的行程已保存在当前标签页。' : '当前浏览器无法保存行程，离开前请记录。'
        }}</span>
      </div>
      <TripResult
        v-if="plan"
        :inert="busy || saving"
        :can-replace="!!options && !dirty && !busy"
        :plan="plan"
        @exclude="build(false, $event)"
      />
    </template>
  </div>
</template>
<style scoped>
.tabs {
  align-self: flex-start;
  display: flex;
  gap: 4px;
  background: #e9efed;
  padding: 4px;
  border-radius: 10px;
}
.tabs button {
  color: var(--muted);
  padding: 6px 19px;
  border-radius: 7px;
}
.tabs button[aria-pressed='true'] {
  color: var(--brand);
  font-weight: 600;
  background: white;
  box-shadow: 0 1px 4px #143d3721;
}
.tabs button:disabled {
  opacity: 0.6;
  cursor: wait;
}

.memory {
  display: flex;
  align-items: center;
  gap: 10px 24px;
  flex-wrap: wrap;
  border-bottom: 1px solid var(--line);
  padding-bottom: 12px;
  margin-bottom: 14px;
}
.memory .grow {
  flex: 1 1 300px;
}
.memory .actions {
  gap: 15px;
  flex-wrap: wrap;
}
.memory .link {
  min-height: 34px;
  font-size: 13px;
}
.memory-hint {
  color: var(--brand);
  font-size: 13px;
  margin-bottom: 8px;
}

.trips {
  max-width: 1290px;
}
fieldset {
  padding: 0;
  border: 0;
  margin: 0;
  min-width: 0;
}
.controls {
  display: grid;
  grid-template-columns: 1.1fr 1.65fr 0.9fr 0.85fr 1.3fr 1fr;
  gap: 13px;
}
label {
  display: grid;
  gap: 5px;
  color: var(--muted);
  font-size: 13px;
  min-width: 0;
}
input,
select {
  height: 38px;
  color: var(--ink);
  padding: 0 10px;
  min-width: 0;
  width: 100%;
  background: white;
  border: 1px solid #cddbd7;
  border-radius: 8px;
}
input:focus,
select:focus {
  outline: 2px solid #458e81;
}
.interests,
.submit {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-top: 15px;
}
.interests {
  flex-wrap: wrap;
}
.interests button {
  background: var(--quiet);
  border: 1px solid transparent;
  border-radius: 18px;
  padding: 4px 15px;
  color: var(--muted);
  font-size: 13px;
}
.interests [aria-pressed='true'] {
  color: var(--brand);
  border-color: #8fbfb2;
  background: var(--mint);
  font-weight: 600;
}
.interests .skip {
  background: var(--sand);
  color: var(--orange);
}
.status {
  scroll-margin-top: 14px;
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  margin: -8px 2px;
}
.submit .el-button {
  min-width: 145px;
}
@media (max-width: 1100px) {
  .controls {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 680px) {
  input,
  select {
    font-size: 16px;
    height: 42px;
  }
  .interests button {
    min-height: 36px;
  }
  .controls {
    grid-template-columns: 1fr 1.2fr;
  }
  .submit {
    display: grid;
  }
  .interests {
    gap: 6px;
  }
  .interests button {
    padding: 4px 11px;
  }
  .page-title a {
    white-space: nowrap;
    font-size: 12px;
  }
}
</style>
