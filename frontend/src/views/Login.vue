<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { state, login } from '../api/client.js'
const router = useRouter()
const account = ref(''),
  password = ref(''),
  busy = ref(''),
  error = ref('')
const demos = [
  ['traveler', '游客', 'bag'],
  ['operator', '运营人员', 'trend'],
  ['admin', '管理员', 'settings'],
]
async function enter(role = '') {
  if (busy.value) return
  error.value = ''
  if (!role && (!account.value.trim() || !password.value)) {
    error.value = '请输入账号和密码。'
    return
  }
  busy.value = role || 'normal'
  try {
    await login(role || account.value.trim(), role ? 'travel123' : password.value)
    await router.replace('/chat')
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = ''
  }
}
</script>
<template>
  <main class="login">
    <section class="poster" aria-label="大理洱海风景插画">
      <div class="brand"><img src="/favicon.svg" alt="" />行屿旅行</div>
      <div class="place"><Icon name="pin" :size="19" />云南 · 大理洱海</div>
    </section>
    <section class="account">
      <div class="login-inner">
        <h1>欢迎回来</h1>
        <p>登录行屿旅行，继续你的旅程</p>
        <form @submit.prevent="enter()" class="login-form">
          <label class="field"
            ><span>账号</span>
            <el-input
              v-model="account"
              name="username"
              autocomplete="username"
              placeholder="请输入账号"
              size="large"
              maxlength="64"
            >
              <template #prefix><Icon name="user" /></template>
            </el-input>
          </label>
          <label class="field"
            ><span>密码</span>
            <el-input
              type="password"
              v-model="password"
              name="password"
              autocomplete="current-password"
              show-password
              placeholder="请输入密码"
              size="large"
              maxlength="128"
            >
              <template #prefix><Icon name="lock" /></template>
            </el-input>
          </label>
          <p v-if="error" role="alert" class="error">{{ error }}</p>
          <el-button
            type="primary"
            native-type="submit"
            :loading="busy === 'normal'"
            :disabled="!!busy"
            size="large"
            >登录</el-button
          >
        </form>
        <div v-if="state.mode?.demo" class="demo">
          <div class="line">选择身份，快速体验</div>
          <div class="identities">
            <button v-for="[id, label, icon] in demos" :key="id" :disabled="!!busy" @click="enter(id)">
              <Icon :name="busy === id ? 'loading' : icon" :class="{ spin: busy === id }" :size="22" />
              {{ label }}
            </button>
          </div>
          <p class="footnote">演示环境使用模拟订单，预订和退款不涉及真实资金。</p>
        </div>
      </div>
    </section>
  </main>
</template>
<style scoped>
.login {
  min-height: 100vh;
  min-height: 100dvh;
  background: #fff;
  display: grid;
  grid-template-columns: 55% 45%;
}
.poster {
  isolation: isolate;
  position: relative;
  background: #97cec9 url('/erhai.png') 85% center / cover;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  align-items: flex-start;
  padding: clamp(30px, 3.3vw, 70px);
}
.poster:before {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, #f2f8ee60, transparent 26%, transparent 76%, #06363973);
  z-index: -1;
}
.poster .brand {
  font-size: 26px;
  gap: 12px;
  letter-spacing: 2px;
  color: #103935;
}
.poster .brand img {
  width: 44px;
  height: 44px;
}
.place {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 15px;
  color: #fff;
  text-shadow: 0 1px 6px #002a26;
  letter-spacing: 1px;
}
.account {
  display: grid;
  place-items: center;
  padding: 54px 10%;
}
.login-inner {
  max-width: 395px;
  width: 100%;
}
h1 {
  font-size: 34px;
  color: var(--pine);
  font-weight: 700;
  letter-spacing: 1px;
}
h1 + p {
  font-size: 15px;
  color: var(--muted);
  margin: 9px 0 35px;
}
.login-form {
  display: flex;
  flex-direction: column;
  gap: 21px;
}
.field {
  gap: 8px;
}
.field > span:first-child {
  font-size: 14px;
}
.login-form .el-button {
  width: 100%;
  font-size: 16px;
  min-height: 49px;
  margin-top: 6px;
}
.login-form :deep(.el-input__wrapper) {
  min-height: 48px;
}
.line {
  display: flex;
  align-items: center;
  gap: 16px;
  justify-content: center;
  font-size: 13px;
  color: var(--muted);
  margin: 32px 0 20px;
}
.line:before,
.line:after {
  content: '';
  height: 1px;
  background: var(--line);
  flex: 1;
}
.identities {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
}
.identities button {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 7px;
  font-weight: 550;
  min-height: 84px;
  border: 1px solid var(--line);
  border-radius: 12px;
  transition:
    background 0.2s,
    border-color 0.2s;
}
.identities button:hover {
  background: var(--mint);
  border-color: var(--brand);
}
.identities .icon {
  color: var(--brand);
}
.footnote {
  font-size: 12px;
  color: var(--muted);
  margin-top: 24px;
  text-align: center;
}
.error {
  font-size: 13px;
  color: var(--red);
  margin: -8px 0;
}
@media (max-width: 1030px) {
  .login {
    grid-template-columns: 48% 52%;
  }
}
@media (max-width: 760px) {
  .login {
    grid-template-columns: 1fr;
    grid-template-rows: clamp(165px, 27vh, 280px) auto;
  }
  .poster {
    background-position: 62% 54%;
    padding: 22px 24px;
  }
  .poster .brand {
    font-size: 20px;
    gap: 8px;
  }
  .poster .brand img {
    width: 34px;
    height: 34px;
  }
  .place {
    font-size: 12px;
    align-self: flex-end;
  }
  .account {
    padding: 28px 24px 32px;
    align-items: start;
  }
  h1 {
    font-size: 26px;
  }
  h1 + p {
    font-size: 14px;
    margin: 7px 0 24px;
  }
  .login-form {
    gap: 16px;
  }
  .line {
    margin: 23px 0 15px;
  }
  .identities {
    gap: 8px;
  }
  .identities button {
    min-height: 74px;
  }
  .footnote {
    margin-top: 16px;
  }
}
</style>
