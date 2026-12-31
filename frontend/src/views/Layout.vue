<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ElMessage from 'element-plus/es/components/message/index.mjs'
import { pages, titleOf } from '../router/index.js'
import {
  state,
  can,
  logout,
  notifyError,
  refreshWorkspace,
  refreshActions,
  request,
  post,
  changing,
} from '../api/client.js'
import GuestImage from '../components/GuestImage.vue'
import { defineAsyncComponent } from 'vue'
const SmsRecovery = defineAsyncComponent(() => import('../components/SmsRecovery.vue'))
const binding = ref(false)
import ActionConfirm from '../components/ActionConfirm.vue'

const route = useRoute(),
  router = useRouter()
const menu = ref(false),
  inbox = ref(false),
  loading = ref(false)
const nav = computed(() => pages.filter((p) => !p.permission || can(p.permission)))
const mode = computed(() => state.mode.model || '规则演示')
const editPassword = ref(false),
  currentPassword = ref(''),
  newPassword = ref(''),
  repeatPassword = ref(''),
  saving = ref(false),
  passwordError = ref('')
function openPassword() {
  editPassword.value = true
  menu.value = false
}
function resetPasswords() {
  currentPassword.value = newPassword.value = repeatPassword.value = passwordError.value = ''
}
async function changePassword() {
  if (saving.value) return
  if (!currentPassword.value) return (passwordError.value = '请输入当前密码。')
  if (newPassword.value.trim().length < 8) return (passwordError.value = '新密码至少需要 8 个字符。')
  if (newPassword.value !== repeatPassword.value) return (passwordError.value = '两次输入的新密码不一致。')
  saving.value = true
  passwordError.value = ''
  try {
    await post('/auth/password', { current_password: currentPassword.value, new_password: newPassword.value })
    resetPasswords()
    editPassword.value = false
    logout()
    ElMessage.success('密码已修改，请使用新密码登录。')
  } catch (e) {
    passwordError.value = e.message
  } finally {
    saving.value = false
  }
}
const cardOpen = computed({
  get: () => !!state.activeCard,
  set: (val) => {
    if (!val) state.activeCard = null
  },
})
onMounted(() => refreshWorkspace().catch(notifyError))
watch(
  () => route.fullPath,
  () => {
    menu.value = false
    inbox.value = false
  },
)
function newChat() {
  menu.value = false
  router.push({ name: 'chat', query: { new: Date.now() } })
}
async function showInbox() {
  inbox.value = true
  loading.value = true
  try {
    await refreshActions()
  } catch (e) {
    notifyError(e)
  } finally {
    loading.value = false
  }
}
async function openCard(id) {
  try {
    state.activeCard = await request('/chat/actions/' + id)
    inbox.value = false
  } catch (e) {
    notifyError(e)
  }
}
</script>
<template>
  <div class="workspace" @keydown.esc="menu = false">
    <button v-if="menu" aria-label="收起菜单" class="mask" @click="menu = false" />
    <aside class="side" :class="{ shown: menu }">
      <div class="side-top between">
        <router-link class="brand" to="/chat" @click="menu = false"
          ><img alt="" src="/favicon.svg" />行屿旅行</router-link
        >
        <button class="icon-button mobile" aria-label="关闭菜单" @click="menu = false">
          <Icon name="close" />
        </button>
      </div>
      <div class="side-body">
        <button class="new-chat" @click="newChat"><Icon name="plus" :size="19" />新对话</button>
        <nav aria-label="工作区">
          <router-link
            v-for="p in nav"
            :key="p.name"
            :to="{ name: p.name, params: {} }"
            :class="{ selected: route.name === p.name }"
            @click="menu = false"
          >
            <Icon :name="p.icon" :size="19" />{{ titleOf(p) }}
          </router-link>
        </nav>
        <div class="history">
          <h3>最近对话</h3>
          <p v-if="!state.sessions.length" class="muted small">还没有对话记录</p>
          <router-link
            v-for="s in state.sessions"
            :key="s.id"
            :to="'/chat/' + s.id"
            @click="menu = false"
            :class="{ current: route.params.sid == s.id }"
            :title="s.title"
          >
            <Icon name="bubble" :size="15" /><span>{{ s.title }}</span>
          </router-link>
        </div>
      </div>
      <footer class="row">
        <GuestImage
          v-if="state.user?.avatar_url"
          :src="state.user.avatar_url"
          alt="我的头像"
          avatar
          style="width: 32px; height: 32px"
        />
        <span class="avatar" v-else>{{ state.user?.name[0] }}</span>
        <div class="grow">
          <strong class="display-name" :title="state.user?.name">{{ state.user?.name }}</strong>
          <div class="small muted">
            {{ state.user?.role_name }}{{ state.user?.scope_city ? ' · ' + state.user.scope_city : '' }}
          </div>
        </div>
        <el-tooltip v-if="state.user?.can_change_password && can('orders:own')" content="绑定手机">
          <button class="icon-button" aria-label="绑定手机" @click="binding = true">
            <Icon name="connect" />
          </button>
        </el-tooltip>
        <el-tooltip v-if="state.user?.can_change_password" content="修改密码" placement="top">
          <button class="icon-button" aria-label="修改密码" @click="openPassword">
            <Icon name="lock" />
          </button>
        </el-tooltip>
        <el-tooltip content="退出登录" placement="top">
          <button class="icon-button" aria-label="退出登录" @click="logout"><Icon name="logout" /></button>
        </el-tooltip>
      </footer>
    </aside>
    <section class="stage">
      <header class="topbar between">
        <div class="row">
          <button class="icon-button mobile" aria-label="打开菜单" @click="menu = true">
            <Icon name="menu" :size="20" />
          </button>
          <h2>{{ titleOf(route.meta.page) }}</h2>
        </div>
        <div class="row">
          <el-popover placement="bottom-end" :width="265" trigger="click">
            <template #reference
              ><button class="mode" :aria-label="mode">
                <i></i><span class="long-name">{{ mode }}</span
                ><span class="short-name">{{ state.mode.model ? state.mode.model_id : mode }}</span
                ><Icon name="down" :size="12" /></button
            ></template>
            <strong>{{ state.mode.model ? state.mode.model + ' · 思考已关闭' : '规则演示' }}</strong>
            <p>
              {{
                state.mode.model
                  ? '模型辅助意图识别、行程选点和有来源的问答。天气等公开信息可联网搜索。订单、退款和统计由本地业务服务核对。'
                  : '当前按规则识别问题，通过知识库原文回答，不调用在线模型。'
              }}
            </p>
            <p>检索向量 · {{ state.mode.embedding || '暂未获取索引信息' }}</p>
            <p>关键词检索 · BM25</p>
            <p>候选排序 · {{ state.mode.reranker ? 'BGE-Reranker-Base' : 'RRF 融合' }}</p>
            <p>
              {{
                state.mode.payment_mode === 'live'
                  ? '启用渠道支付，请核对金额与订单。'
                  : '订单及资金均为模拟数据。'
              }}
            </p>
          </el-popover>
          <button class="pending-link" aria-label="待确认事项" @click="showInbox">
            <Icon name="bell" :size="20" /><span>待确认</span
            ><b v-if="state.pending.length">{{ state.pending.length }}</b>
          </button>
        </div>
      </header>
      <div v-if="state.mode.notice" class="notice warm" role="status">{{ state.mode.notice }}</div>
      <el-dialog v-model="binding" title="绑定手机" width="420px" append-to-body destroy-on-close>
        <SmsRecovery v-if="binding" bind @done="binding = false" />
      </el-dialog>
      <main class="main" id="main-content">
        <router-view />
      </main>
    </section>
    <el-dialog
      title="修改密码"
      v-model="editPassword"
      width="420px"
      :close-on-click-modal="false"
      :close-on-press-escape="!saving"
      :show-close="!saving"
      destroy-on-close
      @closed="resetPasswords"
    >
      <form class="stack" @submit.prevent="changePassword">
        <p class="small muted">
          修改后所有设备需重新登录，未确认的办理申请将失效。已提交的订单和可见对话保留。
        </p>
        <input type="hidden" autocomplete="username" :value="state.user?.username" />
        <label class="field"
          ><span>当前密码</span
          ><el-input
            v-model="currentPassword"
            show-password
            type="password"
            autocomplete="current-password"
            placeholder="请输入当前密码"
            maxlength="128"
        /></label>
        <label class="field"
          ><span>新密码</span
          ><el-input
            v-model="newPassword"
            show-password
            type="password"
            autocomplete="new-password"
            placeholder="至少 8 个字符"
            maxlength="128"
        /></label>
        <label class="field"
          ><span>确认新密码</span
          ><el-input
            v-model="repeatPassword"
            show-password
            type="password"
            autocomplete="new-password"
            placeholder="再次输入新密码"
            maxlength="128"
        /></label>
        <p v-if="passwordError" class="notice bad" role="alert">{{ passwordError }}</p>
        <el-button type="primary" :loading="saving" native-type="submit">确认修改</el-button>
      </form>
    </el-dialog>
    <el-drawer v-model="inbox" title="待确认事项" size="430px">
      <div v-loading="loading" class="stack">
        <button
          class="pending-item"
          v-for="item in state.pending"
          :key="item.action_id"
          @click="openCard(item.action_id)"
        >
          <div class="between">
            <strong>{{ item.label }}</strong><Icon name="arrow" />
          </div>
          <div>{{ item.params.hotel_name }} · {{ item.params.depart_date }} 入住</div>
          <div class="small muted">
            {{ item.params.order_no || '新预订' }}　{{ item.expires_at.slice(11, 16) }} 前有效
          </div>
        </button>
        <div class="empty" v-if="!state.pending.length && !loading">
          <Icon name="success" :size="38" />
          <h3>没有待确认事项</h3>
          <p>预订或退款试算后，可以在这里继续办理。</p>
        </div>
      </div>
    </el-drawer>
    <el-dialog
      v-model="cardOpen"
      :title="state.activeCard?.status === 'created' ? '核对办理条件' : '办理结果'"
      width="460px"
      :close-on-click-modal="false"
      :close-on-press-escape="!changing"
      :show-close="!changing"
      destroy-on-close
    >
      <ActionConfirm v-if="state.activeCard" :card="state.activeCard" @close="state.activeCard = null" />
    </el-dialog>
  </div>
</template>
<style scoped>
.display-name {
  display: block;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.workspace {
  display: grid;
  grid-template-columns: 238px minmax(0, 1fr);
  height: 100vh;
  height: 100dvh;
  overflow: hidden;
}
.side {
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: #fff;
  border-right: 1px solid var(--line);
  overflow: hidden;
}
.side-top {
  padding: 25px 22px 24px;
}
.side-body {
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow-y: auto;
  flex: 1;
  padding: 0 16px 18px;
  scrollbar-width: thin;
}
.new-chat {
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 11px;
  background: var(--brand);
  font-weight: 550;
  gap: 8px;
  min-height: 43px;
  color: white;
  font-size: 15px;
  margin-bottom: 20px;
}
.new-chat:hover {
  background: var(--brand-dark);
}
nav,
.history {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
nav a,
.history a {
  border-radius: 9px;
  color: #43585f;
  display: flex;
  align-items: center;
  padding: 11px 14px;
  gap: 12px;
  line-height: 1.55;
}
nav a {
  font-size: 15px;
}
nav a:hover,
.history a:hover,
.history a.current {
  background: var(--quiet);
  color: var(--brand);
}
nav a.selected {
  color: var(--brand);
  font-weight: 600;
  background: var(--mint);
}
.history {
  padding-top: 22px;
  border-top: 1px solid var(--line);
  margin-top: 22px;
}
.history h3,
.history p {
  padding: 0 12px 8px;
  color: var(--muted);
  font-size: 12px;
  font-weight: 400;
}
.history a {
  padding: 8px 11px;
  color: #57686e;
  font-size: 13px;
  gap: 9px;
}
.history span {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
footer {
  margin: 0 16px;
  padding: 17px 4px;
  border-top: 1px solid var(--line);
  gap: 4px;
}
footer .icon-button {
  flex: none;
  width: 29px;
  height: 34px;
  padding: 4px;
}
footer .grow {
  padding-left: 4px;
  min-width: 0;
}
footer .small {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.avatar {
  width: 37px;
  height: 37px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--mint);
  color: var(--brand);
  font-weight: 600;
}
.stage {
  height: 100%;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}
.topbar {
  background: white;
  height: 68px;
  flex: none;
  border-bottom: 1px solid var(--line);
  padding: 0 34px;
}
.topbar h2 {
  font-size: 18px;
}
.mode,
.pending-link {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--muted);
  gap: 7px;
  font-size: 13px;
  min-height: 34px;
  padding: 4px 9px;
  border-radius: 8px;
}
.mode:hover,
.pending-link:hover {
  background: var(--quiet);
  color: var(--brand);
}
.mode i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #289375;
}
.mode span {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mode .short-name {
  display: none;
}
.pending-link {
  position: relative;
  margin-left: 8px;
  color: #385459;
}
.pending-link:before {
  position: absolute;
  content: '';
  left: -9px;
  width: 1px;
  height: 16px;
  background: var(--line);
}
.pending-link b {
  background: var(--orange);
  color: #fff;
  border-radius: 99px;
  min-width: 18px;
  padding: 0 4px;
  font-size: 11px;
}
.main {
  flex: 1;
  min-height: 0;
  overflow: auto;
  scrollbar-width: thin;
}
.pending-item {
  padding: 16px;
  border-radius: 12px;
  border: 1px solid var(--line);
  text-align: left;
  display: grid;
  gap: 6px;
}
.pending-item:hover {
  border-color: var(--brand);
}
.mobile,
.mask {
  display: none;
}
@media (max-width: 1100px) {
  .workspace {
    grid-template-columns: 206px minmax(0, 1fr);
  }
  .side-body {
    padding: 0 12px 14px;
  }
  .topbar {
    padding: 0 23px;
  }
}
@media (max-width: 880px) {
  .workspace {
    display: block;
  }
  .mobile {
    display: flex;
  }
  .mask {
    display: block;
    position: fixed;
    inset: 0;
    z-index: 500;
    background: #142f3360;
  }
  .side {
    display: none;
  }
  .side.shown {
    display: flex;
    position: fixed;
    inset: 0 auto 0 0;
    z-index: 501;
    width: min(84vw, 290px);
  }
  .topbar {
    height: 57px;
    padding: 0 12px 0 8px;
  }
  .topbar h2 {
    font-size: 16px;
  }
  .topbar .row {
    gap: 3px;
  }
  .mode {
    font-size: 12px;
    padding: 3px 7px;
    max-width: min(170px, 44vw);
  }
  .mode .short-name {
    display: inline;
  }
  .mode .long-name {
    display: none;
  }
  .pending-link span {
    display: none;
  }
  .pending-link:before {
    left: -4px;
  }
  .pending-link b {
    position: absolute;
    top: 0;
    right: -5px;
  }
}
</style>
