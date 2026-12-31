<script setup>
import { ref } from 'vue'
import { notifyError, request } from '../api/client.js'
const props = defineProps({ id: { type: Number, required: true } })
const busy = ref(false)
async function download() {
  if (busy.value) return
  busy.value = true
  try {
    const response = await request('/merchants/' + props.id + '/qualification', { stream: true })
    const blob = await response.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download =
      '营业资质-' +
      props.id +
      '.' +
      ({ 'application/pdf': 'pdf', 'image/png': 'png', 'image/jpeg': 'jpg' }[blob.type] || 'bin')
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 15000)
  } catch (e) {
    notifyError(e)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <button type="button" class="link" :disabled="busy" @click="download">
    {{ busy ? '读取中…' : '下载营业资质' }}
  </button>
</template>
