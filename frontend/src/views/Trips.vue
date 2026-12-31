<script setup>
import { ref, reactive, onMounted } from 'vue'
import { state, dayAfter, request, post } from '../api/client.js'
import TripResult from '../components/TripResult.vue'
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
const options = ref(null),
  plan = ref(null),
  busy = ref(false),
  error = ref(''),
  sample = ref(false)
const storage = 'xingyu.trip.' + state.user.id
async function build(initial = false, exclude = '') {
  if (busy.value) return
  error.value = ''
  busy.value = true
  try {
    const input = exclude
      ? { ...plan.value.preferences, avoid: [...plan.value.preferences.avoid, exclude] }
      : { ...form, budget: form.budget || null }
    const result = await post('/trips/plan', { ...input, use_ai: !initial })
    plan.value = result
    sample.value = initial
    if (!initial) {
      Object.assign(form, structuredClone(result.preferences))
      try {
        sessionStorage.setItem(storage, JSON.stringify(result))
      } catch {
        /* 浏览器禁用存储时仅保留页面状态 */
      }
    }
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
onMounted(async () => {
  try {
    options.value = await request('/trips/options')
    let saved
    try {
      saved = JSON.parse(sessionStorage.getItem(storage) || 'null')
    } catch {
      saved = null
    }
    if (saved?.preferences?.start >= dayAfter(0)) {
      Object.assign(form, structuredClone(saved.preferences))
      plan.value = saved
    } else await build(true)
  } catch (e) {
    error.value = e.message
  }
})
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
    <form class="surface" v-if="options" @submit.prevent="build()">
      <fieldset :disabled="busy">
        <div class="controls">
          <label
            >目的地<select aria-label="目的地" v-model="form.city" @change="form.avoid = []">
              <option v-for="(_, city) in options.cities" :key="city">{{ city }}</option>
            </select></label
          >
          <label
            >出发日期<input type="date" required :min="dayAfter(0)" :max="dayAfter(730)" v-model="form.start"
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
    <p v-if="error" class="notice bad" role="alert">{{ error }} {{ plan ? '下方仍是上次的行程。' : '' }}</p>
    <div class="status muted small" aria-live="polite">
      {{
        busy
          ? '正在核对路线、停留时间和预算…'
          : sample
            ? '以下是本地示例，修改条件后点击规划按钮。'
            : '最近生成的行程保存在当前浏览器标签页。'
      }}
    </div>
    <TripResult
      v-if="plan"
      :inert="busy"
      :key="JSON.stringify(plan.preferences)"
      :plan="plan"
      @exclude="build(false, $event)"
    />
  </div>
</template>
<style scoped>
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
