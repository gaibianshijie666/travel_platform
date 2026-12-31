<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import { request } from '../api/client.js'
const props = defineProps({ src: { type: String, required: true }, alt: String, avatar: Boolean })
const url = ref(''),
  broken = ref(false),
  show = ref(false)
let controller
function clear() {
  controller?.abort()
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = ''
  show.value = false
}
async function load() {
  clear()
  broken.value = false
  const task = new AbortController()
  controller = task
  try {
    const response = await request(props.src.replace(/^\/api\//, '/'), { stream: true, signal: task.signal })
    const image = await response.blob()
    if (!task.signal.aborted) url.value = URL.createObjectURL(image)
  } catch (e) {
    if (!task.signal.aborted) broken.value = true
  }
}
watch(() => props.src, load, { immediate: true })
onBeforeUnmount(clear)
</script>
<template>
  <button
    class="picture"
    :class="{ round: avatar }"
    :disabled="!url && !broken"
    :aria-label="broken ? '重新加载图片' : '放大' + alt"
    @click="broken ? load() : (show = true)"
  >
    <img v-if="url" :src="url" :alt="alt" /><Icon
      v-else
      :name="broken ? 'refresh' : 'loading'"
      :class="{ spin: !broken }"
    />
  </button>
  <el-dialog v-if="show" v-model="show" append-to-body :title="alt" width="780px" align-center
    ><img class="photo" :src="url" :alt="alt"
  /></el-dialog>
</template>
<style scoped>
.picture {
  height: 86px;
  width: 86px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 10px;
  overflow: hidden;
  background: var(--quiet);
  color: var(--brand);
  cursor: zoom-in;
}
.picture.round {
  border-radius: 50%;
  width: 94px;
  height: 94px;
}
.picture img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  min-width: 0;
  min-height: 0;
}
.photo {
  max-height: 72dvh;
  max-width: 100%;
  margin: auto;
  object-fit: contain;
}
</style>
