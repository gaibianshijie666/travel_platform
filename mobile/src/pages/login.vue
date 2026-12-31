<script setup>
import { ref, onMounted } from 'vue'
import { state, useTask, setHost, mode, login, go } from '../lib/api.js'
const user = ref(''),
  name = ref(''),
  password = ref(''),
  address = ref(state.host),
  editing = ref(false),
  register = ref(false)
const { busy, error, run } = useTask()
function connect() {
  run(async () => {
    setHost(address.value)
    await mode()
    editing.value = false
    if (!state.mode.allow_registration) register.value = false
  })
}
function toggleLogin() {
  register.value = !register.value
  password.value = ''
  error.value = ''
}
function submit() {
  run(async () => {
    if (!state.mode) await mode()
    if (!user.value.trim() || !password.value) throw new Error('请输入账号与密码。')
    if (register.value && (!name.value.trim() || password.value.trim().length < 8))
      throw new Error('请填写昵称及至少 8 位密码。')
    await login(
      {
        username: user.value.trim(),
        password: password.value,
        ...(register.value ? { name: name.value.trim() } : {}),
      },
      register.value,
    )
    password.value = ''
    go('chat')
  })
}
onMounted(() => run(mode))
</script>
<template>
  <view class="screen">
    <view class="banner"
      ><view class="sun"></view><view class="sail"></view><view class="h1">行屿旅行</view
      ><view>从一座城开始，慢慢走。</view></view
    >
    <view class="panel">
      <view class="between"
        ><view class="h2">{{ register ? '创建游客账号' : '欢迎回来' }}</view>
        <button v-if="state.mode?.allow_registration" class="link" @tap="toggleLogin">
          {{ register ? '返回登录' : '注册账号' }}
        </button>
      </view>
      <view class="field">账号</view
      ><input
        v-model="user"
        maxlength="32"
        :placeholder="register ? '4–32 位，字母或数字开头' : '请输入游客账号'"
      />
      <template v-if="register"
        ><view class="field">昵称</view><input v-model="name" maxlength="32" placeholder="怎么称呼你？"
      /></template>
      <view class="field">密码</view
      ><input v-model="password" password maxlength="128" placeholder="请输入密码" @confirm="submit" />
      <button class="spacer" :loading="busy" :disabled="busy || editing" @tap="submit">
        {{ register ? '注册并登录' : '登录' }}
      </button>
    </view>
    <view v-if="state.mode?.notice" class="panel">{{ state.mode.notice }}</view>
    <view v-if="error" class="warn">{{ error }}</view>
    <view class="between"
      ><text class="small">{{
        state.mode?.demo ? '演示环境 · 请勿录入真实信息' : state.mode ? '服务已连接' : '尚未连接'
      }}</text
      ><button class="link" @tap="editing = !editing">服务设置</button></view
    >
    <view v-if="editing" class="panel">
      <view class="small">请输入可信的后端地址，不含 /api。真机不能使用电脑的 127.0.0.1。</view>
      <input class="spacer" v-model="address" maxlength="240" placeholder="https://travel.example.org" />
      <button class="sub spacer" :disabled="busy" @tap="connect">保存并测试连接</button>
    </view>
  </view>
</template>
<style scoped>
.banner {
  position: relative;
  overflow: hidden;
  background: #07594f;
  color: #fff;
  border-radius: 34rpx;
  padding: 58rpx 38rpx 72rpx;
  margin-top: 22rpx;
}
.banner .h1 {
  font-size: 56rpx;
  letter-spacing: 4rpx;
}
.sun {
  position: absolute;
  right: 53rpx;
  top: 40rpx;
  width: 75rpx;
  height: 75rpx;
  background: #f4be74;
  border-radius: 50%;
}
.sail {
  position: absolute;
  right: 88rpx;
  bottom: 60rpx;
  border-bottom: 124rpx solid #e0f5e7;
  border-left: 71rpx solid transparent;
}
.banner:after {
  content: '';
  position: absolute;
  bottom: -50rpx;
  left: 120rpx;
  right: -100rpx;
  height: 110rpx;
  background: #5fac9d;
  border-radius: 50%;
  transform: rotate(-7deg);
}
</style>
