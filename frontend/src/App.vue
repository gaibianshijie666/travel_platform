<script setup>
import zh from 'element-plus/es/locale/lang/zh-cn'
import { state, initialize } from './api/client.js'
</script>
<template>
  <el-config-provider :locale="zh">
    <router-view v-if="state.connected && (state.user || $route.name === 'login')" />
    <main v-if="!state.connected" class="offline">
      <img src="/favicon.svg" alt="" width="54" />
      <h1>暂时无法连接行屿旅行</h1>
      <p>请确认项目服务已启动，然后再试一次。</p>
      <el-button type="primary" @click="initialize">重新连接</el-button>
    </main>
  </el-config-provider>
</template>
