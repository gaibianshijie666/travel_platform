<script setup>
import { onMounted, ref } from 'vue'
import { post, request } from '../api/client.js'
import GuestReview from './GuestReview.vue'
const props = defineProps({ order: { type: Object, required: true } })
const info = ref(),
  editing = ref(false),
  error = ref(''),
  rating = ref(5),
  content = ref(''),
  upload = ref(),
  busy = ref(false)
const path = '/guest/orders/' + props.order.order_id + '/review'
async function load() {
  error.value = ''
  try {
    info.value = await request(path)
  } catch (e) {
    error.value = e.message
  }
}
function start() {
  rating.value = info.value.review?.rating ?? 5
  content.value = info.value.review?.content || ''
  editing.value = true
}
async function submit() {
  if (busy.value) return
  error.value = ''
  const images = Array.from(upload.value.files)
  if (!content.value.trim()) {
    error.value = '请填写入住体验。'
    return
  }
  if (images.length > 3 || images.some((i) => i.size > 4 * 1024 * 1024)) {
    error.value = '最多 3 张图片，单张不超过 4 MB。'
    return
  }
  const body = new FormData()
  body.append('rating', rating.value)
  body.append('content', content.value.trim())
  for (const image of images) body.append('images', image)
  busy.value = true
  try {
    await post(path, body)
    editing.value = false
    info.value = null
    await load()
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
onMounted(load)
function cancelEdit() {
  editing.value = false
  error.value = ''
}
</script>
<template>
  <section v-if="info?.eligible || info?.review || error" class="feedback stack">
    <div class="between">
      <h3>入住评价</h3>
      <button v-if="info?.eligible && !editing" class="link" @click="start">
        <Icon name="edit" :size="16" />{{ info.review ? '修改评价' : '写评价' }}
      </button>
    </div>
    <div v-if="error" class="notice bad" role="alert">
      {{ error }} <button v-if="!editing" class="link" @click="load">刷新</button>
    </div>
    <GuestReview v-if="!editing && info?.review" :item="info.review" />
    <form class="stack" v-if="editing" @submit.prevent="submit">
      <div class="row">
        <span>入住评分</span
        ><button
          type="button"
          class="star"
          :class="{ lit: rating >= n }"
          v-for="n in 5"
          :key="n"
          @click="rating = n"
          :aria-label="n + ' 星'"
          :aria-pressed="rating === n"
        >
          ★
        </button>
      </div>
      <el-input
        type="textarea"
        :rows="4"
        maxlength="600"
        v-model="content"
        show-word-limit
        aria-label="评价内容"
        placeholder="写下真实的入住感受"
      />
      <label class="field"
        ><span>评价照片（选填）</span
        ><input
          type="file"
          accept="image/png,image/jpeg,image/webp"
          multiple
          ref="upload"
          aria-label="评价照片"
      /></label>
      <p class="muted small">
        最多 3 张，每张不超过 4
        MB。审核通过后匿名公开。请勿上传人物隐私、证件和联系方式。修改时请重新选择照片。
      </p>
      <div class="actions">
        <el-button type="primary" native-type="submit" :loading="busy">提交评价</el-button
        ><el-button :disabled="busy" @click="cancelEdit">取消</el-button>
      </div>
    </form>
  </section>
</template>
<style scoped>
.feedback {
  padding: 15px;
  background: var(--canvas);
  border-radius: 12px;
  gap: 8px;
}
.star {
  font-size: 23px;
  color: #a2b1b1;
}
.star.lit {
  color: #b85e17;
}
input {
  max-width: 100%;
  font-size: 13px;
}
</style>
