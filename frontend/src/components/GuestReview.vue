<script setup>
import { ref } from 'vue'
import { request, stamp } from '../api/client.js'
import GuestImage from './GuestImage.vue'
const props = defineProps({ item: { type: Object, required: true }, moderate: Boolean })
const emit = defineEmits(['reload'])
const mode = ref(''),
  content = ref(''),
  busy = ref(false),
  error = ref('')
const labels = { pending: '待审核', approved: '已通过', rejected: '已退回' }
function open(next) {
  mode.value = next
  error.value = ''
  content.value = next === 'reply' ? props.item.reply : ''
}
async function submit(action) {
  if (busy.value) return
  if (action !== 'approved' && !content.value.trim()) {
    error.value = '请填写内容后提交。'
    return
  }
  const reply = action === 'reply'
  busy.value = true
  error.value = ''
  try {
    await request('/guest/manage/reviews/' + props.item.id + (reply ? '/reply' : ''), {
      method: 'PUT',
      body: {
        revision: props.item.revision,
        ...(reply
          ? { reply: content.value.trim() }
          : { status: action, reason: action === 'rejected' ? content.value.trim() : '' }),
      },
    })
    emit('reload')
    open('')
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <article class="review">
    <div class="between wrap">
      <strong v-if="item.status">{{ item.city }} · {{ item.hotel_name }}</strong
      ><span v-else>入住旅客</span>
      <span
        v-if="item.status"
        :class="['chip', item.status === 'approved' ? 'good' : item.status === 'pending' ? 'warm' : 'bad']"
        >{{ labels[item.status] }}</span
      >
    </div>
    <div class="row muted small">
      <span class="rating" :aria-label="item.rating + ' 星'"
        >{{ '★'.repeat(item.rating) }}{{ '☆'.repeat(5 - item.rating) }}</span
      >{{ stamp(item.created_at) }}
    </div>
    <p class="multitext">{{ item.content }}</p>
    <div class="actions" v-if="item.images.length">
      <GuestImage
        v-for="(id, i) in item.images"
        :key="id"
        :src="'/guest/images/' + id"
        :alt="'评价照片 ' + (i + 1)"
      />
    </div>
    <p v-if="item.reason" class="notice warm">退回原因　{{ item.reason }}</p>
    <p class="notice" v-if="item.reply">酒店回复　{{ item.reply }}</p>
    <template v-if="moderate">
      <div v-if="error" role="alert" class="notice bad">
        {{ error }} <button class="link" @click="emit('reload')">刷新</button>
      </div>
      <div class="actions" v-if="!mode">
        <el-button v-if="item.status === 'pending'" :disabled="busy" type="primary" @click="open('approved')"
          >通过</el-button
        >
        <el-button v-if="item.status === 'approved'" :disabled="busy" @click="open('reply')">{{
          item.reply ? '修改回复' : '回复'
        }}</el-button>
        <button
          v-if="item.status !== 'rejected'"
          class="link danger"
          :disabled="busy"
          @click="open('rejected')"
        >
          {{ item.status === 'approved' ? '撤下评价' : '退回' }}
        </button>
      </div>
      <form class="stack" v-else @submit.prevent="submit(mode)">
        <p v-if="mode === 'approved'" class="notice warm">
          通过后文字和图片将公开展示，请确认未包含联系方式、证件或其他隐私。
        </p>
        <el-input
          v-else
          v-model="content"
          :aria-label="mode === 'reply' ? '酒店回复' : '退回原因'"
          :placeholder="mode === 'reply' ? '写下公开回复' : '告知旅客需修改的内容'"
          :maxlength="mode === 'reply' ? 400 : 200"
          type="textarea"
          :rows="3"
          show-word-limit
        />
        <div class="actions">
          <el-button type="primary" native-type="submit" :loading="busy">{{
            mode === 'approved' ? '确认通过' : mode === 'reply' ? '提交回复' : '确认退回'
          }}</el-button
          ><el-button :disabled="busy" @click="open('')">取消</el-button>
        </div>
      </form>
    </template>
  </article>
</template>
<style scoped>
.review {
  display: grid;
  gap: 10px;
  overflow-wrap: anywhere;
  grid-template-columns: minmax(0, 1fr);
}
.review + .review {
  border-top: 1px solid var(--line);
  padding-top: 20px;
}
.rating {
  color: #b85e17;
  letter-spacing: 2px;
  font-size: 16px;
}
</style>
