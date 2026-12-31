<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'
import ElMessage from 'element-plus/es/components/message/index.mjs'
import { state, request, post } from '../api/client.js'
const props = defineProps({ bind: Boolean })
const emit = defineEmits(['done'])
const username = ref(''),
  phone = ref(''),
  current = ref(''),
  password = ref(''),
  confirm = ref(''),
  code = ref('')
const bound = ref(''),
  busy = ref(false),
  wait = ref(0),
  error = ref(''),
  note = ref('')
let timer
onMounted(async () => {
  if (!props.bind) return
  busy.value = true
  try {
    bound.value = (await request('/sms/bind')).phone
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
})
onBeforeUnmount(() => clearInterval(timer))
function delay() {
  clearInterval(timer)
  const target = Date.now() + 60_000
  wait.value = 60
  timer = setInterval(() => {
    wait.value = Math.max(0, Math.ceil((target - Date.now()) / 1000))
    if (!wait.value) clearInterval(timer)
  }, 1000)
}
async function submit(send) {
  if (busy.value || !state.mode?.sms_enabled || (send && wait.value)) return
  error.value = note.value = ''
  if (!/^1[3-9][0-9]{9}$/.test(phone.value)) return (error.value = '请输入 11 位中国大陆手机号码。')
  if (props.bind && !current.value) return (error.value = '请先输入当前密码。')
  if (!props.bind && !username.value.trim()) return (error.value = '请先填写账号。')
  const values = props.bind ? { current_password: current.value } : { username: username.value.trim() }
  values.phone = phone.value
  if (!send) {
    if (!/^[0-9]{6}$/.test(code.value)) return (error.value = '请输入 6 位短信验证码。')
    values.code = code.value
    if (!props.bind) {
      if (password.value.trim().length < 8) return (error.value = '新密码至少需要 8 个字符。')
      if (password.value !== confirm.value) return (error.value = '两次输入的新密码不一致。')
      values.new_password = password.value
    }
  }
  busy.value = true
  try {
    const result = await post(
      '/sms/' + (props.bind ? 'bind' : 'reset') + '/' + (send ? 'send' : 'confirm'),
      values,
    )
    if (send) {
      note.value = result.message
      delay()
    } else {
      username.value = phone.value = current.value = code.value = password.value = confirm.value = ''
      ElMessage.success(props.bind ? '手机已绑定。' : '已重置密码，请使用新密码登录。')
      emit('done')
    }
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <div v-loading="busy" class="stack">
    <p v-if="bound" role="status" class="notice good">已绑定手机 {{ bound }}</p>
    <p v-else-if="!state.mode?.sms_enabled" role="status" class="notice warm">
      当前环境未启用短信服务，请使用密码登录或联系管理员。
    </p>
    <form v-else class="stack" @submit.prevent="submit(false)">
      <p class="muted small">
        {{
          bind
            ? '输入当前账号密码并验证本人手机。绑定后可凭账号和短信验证码找回密码。'
            : '请输入个人游客账号及已绑定的手机号。重置后其他设备须重新登录，原待确认事项失效。'
        }}
      </p>
      <label v-if="bind" class="field"
        ><span>当前密码</span
        ><el-input
          maxlength="128"
          type="password"
          show-password
          autocomplete="current-password"
          v-model="current"
          placeholder="请输入当前密码"
      /></label>
      <label v-else class="field"
        ><span>账号</span
        ><el-input
          v-model.trim="username"
          autocomplete="username"
          maxlength="64"
          placeholder="请输入个人账号"
      /></label>
      <label class="field"
        ><span>手机号码</span
        ><el-input
          v-model.trim="phone"
          type="tel"
          inputmode="numeric"
          maxlength="11"
          autocomplete="tel-national"
          placeholder="11 位中国大陆手机号"
      /></label>
      <div class="row">
        <label class="field grow"
          ><span>短信验证码</span
          ><el-input
            v-model.trim="code"
            inputmode="numeric"
            autocomplete="one-time-code"
            maxlength="6"
            placeholder="6 位验证码"
        /></label>
        <el-button :disabled="busy || !!wait" class="send" native-type="button" @click="submit(true)">{{
          wait ? wait + ' 秒后重试' : '获取验证码'
        }}</el-button>
      </div>
      <p v-if="note" class="notice good" role="status">{{ note }}</p>
      <template v-if="!bind">
        <label class="field"
          ><span>新密码</span
          ><el-input
            type="password"
            maxlength="128"
            v-model="password"
            autocomplete="new-password"
            show-password
            placeholder="至少 8 个字符"
        /></label>
        <label class="field"
          ><span>确认新密码</span
          ><el-input
            type="password"
            maxlength="128"
            v-model="confirm"
            autocomplete="new-password"
            show-password
            placeholder="再次输入新密码"
        /></label>
      </template>
      <el-button type="primary" :disabled="busy" native-type="submit">{{
        bind ? '确认绑定' : '重置密码'
      }}</el-button>
    </form>
    <p v-if="error" class="notice bad" role="alert">{{ error }}</p>
  </div>
</template>
<style scoped>
.send {
  align-self: flex-end;
}
</style>
