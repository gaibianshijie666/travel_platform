<script setup>
import { computed, ref, watch, onMounted, onBeforeUnmount } from 'vue'
import { request, state } from '../api/client.js'
import ElMessageBox from 'element-plus/es/components/message-box/index.mjs'

const tab = ref('参数设置'),
  tabs = ['参数设置', '角色管理', '运行监控']
const roles = ref({ items: [], permissions: {} }),
  health = ref(null),
  auto = ref(false),
  updated = ref('')
const options = ref(null),
  baseline = ref(null),
  editing = ref(null),
  error = ref(''),
  success = ref(''),
  saving = ref(false),
  loading = ref(false),
  dialogError = ref('')
const dirty = computed(() => JSON.stringify(options.value) !== JSON.stringify(baseline.value))
const rights = {
  'orders:own': '本人订单',
  'hotels:book': '模拟预订',
  'documents:write': '知识库管理',
  'audit:read': '操作审计',
  'users:manage': '账号授权',
  'system:manage': '系统管理',
  'merchants:review': '商家审核',
}
const chart = computed(() => {
  const values = health.value?.series || []
  const max = Math.max(...values, 1)
  return values.map((t, i) => [(i * 640) / Math.max(1, values.length - 1), 132 - (t * 124) / max])
})
const uptime = computed(() => {
  const s = health.value?.uptime || 0
  return Math.floor(s / 3600) + ' 小时 ' + (Math.floor(s / 60) % 60) + ' 分 ' + (s % 60) + ' 秒'
})
let sequence = 0,
  timer
function reset(data) {
  options.value = { ...data }
  baseline.value = { ...data }
}
async function load(force = false) {
  if (saving.value) return
  if (!force && options.value && tab.value === '参数设置') return
  const id = ++sequence
  loading.value = true
  error.value = ''
  const current = tab.value
  try {
    const data = await request(
      '/console/' + { 参数设置: 'options', 角色管理: 'roles', 运行监控: 'health' }[current],
      { signal: AbortSignal.timeout(15000) },
    )
    if (sequence !== id) return
    if (current === '参数设置') reset(data)
    else if (current === '角色管理') roles.value = data
    else {
      health.value = data
      updated.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
    }
  } catch (e) {
    if (sequence === id) error.value = e.message
  } finally {
    if (sequence === id) loading.value = false
  }
}
function select(name) {
  if (saving.value || name === tab.value) return
  ++sequence
  loading.value = false
  success.value = error.value = ''
  tab.value = name
  load()
}
watch([auto, tab], () => {
  clearInterval(timer)
  if (auto.value && tab.value === '运行监控')
    timer = setInterval(() => {
      if (!document.hidden && !loading.value) load()
    }, 10000)
})
onMounted(() => load())
onBeforeUnmount(() => {
  ++sequence
  clearInterval(timer)
})
async function save() {
  if (!dirty.value || saving.value) return
  try {
    await ElMessageBox.confirm('本次修改将影响所有账号。当前已签发的登录凭据保留原有效期。', '核对系统设置', {
      confirmButtonText: '确认生效',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  saving.value = true
  success.value = error.value = ''
  try {
    reset(await request('/console/options', { method: 'PUT', body: options.value }))
    success.value = '设置已保存。'
    state.mode = await request('/auth/mode')
  } catch (e) {
    error.value = e.message + ' 请重新读取后核对。'
  } finally {
    saving.value = false
  }
}
function role(item, remove = false) {
  dialogError.value = ''
  editing.value = {
    existing: !!item,
    remove,
    users: item?.users || 0,
    code: item?.code || '',
    name: item?.name || '',
    permissions: [...(item?.permissions || [])],
  }
}
async function changeRole() {
  if (saving.value) return
  const { code, name, permissions, existing, remove } = editing.value
  if (!remove && !permissions.length) {
    dialogError.value = '至少选择一项权限。'
    return
  }
  if (
    !remove &&
    permissions.includes('refunds:process') &&
    (!permissions.includes('actions:confirm') || !permissions.includes('orders:manage'))
  ) {
    dialogError.value = '退款处理还需勾选订单与评价管理、确认办理。'
    return
  }
  saving.value = true
  dialogError.value = ''
  try {
    await request(
      '/console/roles' + (existing ? '/' + encodeURIComponent(code) : ''),
      remove
        ? { method: 'DELETE' }
        : { method: existing ? 'PUT' : 'POST', body: { code, name, permissions } },
    )
    editing.value = null
    success.value = remove ? '角色已删除。' : '角色已保存。'
  } catch (e) {
    dialogError.value = e.message
  } finally {
    saving.value = false
  }
  if (!editing.value) await load(true)
}
</script>
<template>
  <div class="page system">
    <div class="page-title">
      <div>
        <h1>系统管理</h1>
        <p>维护平台参数与角色权限，查看当前服务进程的状态。</p>
      </div>
      <button v-if="tab !== '参数设置'" class="link" :disabled="saving || loading" @click="load(true)">
        <Icon name="refresh" :class="{ spin: loading }" />刷新
      </button>
    </div>
    <nav class="actions">
      <button
        v-for="name in tabs"
        :key="name"
        :aria-pressed="tab === name"
        :disabled="saving"
        @click="select(name)"
      >
        {{ name }}
      </button>
    </nav>
    <div class="notice bad" role="alert" v-if="error">
      <span class="grow">{{ error }}</span
      ><button class="link" @click="load(true)">重新读取</button>
    </div>
    <p class="notice good" role="status" v-if="success">{{ success }}</p>
    <div v-if="loading && !health" class="muted row" role="status">
      <Icon name="loading" class="spin" />正在读取…
    </div>
    <template v-if="tab === '参数设置'">
      <form v-if="options" @submit.prevent="save">
        <fieldset class="stack" :disabled="saving || loading">
          <section class="surface stack">
            <div class="between">
              <h2>平台参数</h2>
              <span class="muted small">版本 {{ options.revision }}</span>
            </div>
            <label class="field"
              ><span>服务公告</span
              ><textarea
                v-model="options.service_notice"
                aria-label="服务公告"
                placeholder="留空取消展示，请勿填写密钥或隐私信息"
                rows="3"
                maxlength="160"
              ></textarea>
            </label>
            <div class="grid">
              <label class="field"
                ><span>新登录有效期（分钟）</span
                ><input
                  v-model.number="options.jwt_expire_minutes"
                  aria-label="登录有效期"
                  type="number"
                  min="15"
                  max="4320"
                  required
              /></label>
              <label class="row toggle"
                ><input type="checkbox" v-model="options.allow_registration" />允许游客注册</label
              >
            </div>
          </section>
          <section class="surface stack">
            <h2>模型配置</h2>
            <div class="actions toggles">
              <label class="row"><input type="checkbox" v-model="options.model_enabled" />启用在线模型</label
              ><label class="row"><input type="checkbox" v-model="options.web_enabled" />允许联网搜索</label>
            </div>
            <div class="grid">
              <label class="field"
                ><span>对话模型</span
                ><select aria-label="对话模型" v-model="options.llm_model">
                  <option value="deepseek-flash">DeepSeek Flash</option>
                  <option value="deepseek-v4-pro">DeepSeek V4 Pro</option>
                </select></label
              >
              <label class="field"
                ><span>模型超时（秒）</span
                ><input
                  aria-label="模型超时"
                  v-model.number="options.model_timeout"
                  type="number"
                  min="5"
                  max="60"
                  required
              /></label>
              <label class="field"
                ><span>知识库重排</span
                ><select v-model="options.reranker_backend" aria-label="知识库重排">
                  <option value="auto">自动选择</option>
                  <option value="off">关闭</option>
                  <option value="bge-base">BGE Base</option>
                </select></label
              >
            </div>
            <p class="notice">模型密钥仅由服务端配置。联网搜索依赖在线模型，重排效果取决于本机模型文件。</p>
          </section>
          <div class="between wrap">
            <span class="small muted">{{ dirty ? '有尚未保存的修改' : '当前设置与已保存版本一致' }}</span>
            <div class="actions">
              <el-button :disabled="!dirty" @click="reset(baseline)">撤销更改</el-button
              ><el-button native-type="submit" type="primary" :loading="saving" :disabled="!dirty"
                >保存设置</el-button
              >
            </div>
          </div>
        </fieldset>
      </form>
    </template>
    <section v-else-if="tab === '角色管理'" class="surface stack">
      <div class="between">
        <h2>角色与授权</h2>
        <el-button type="primary" @click="role()" :disabled="loading"><Icon name="plus" />新增角色</el-button>
      </div>
      <p class="muted small">系统内置角色只读。删除自定义角色前须先解除所有账号绑定。</p>
      <article class="between wrap role" v-for="r in roles.items" :key="r.code">
        <div class="details">
          <div class="row wrap">
            <h3>{{ r.name }}</h3>
            <span class="muted small">{{ r.code }} · {{ r.users }} 个账号</span
            ><span v-if="r.builtin" class="chip">内置</span>
          </div>
          <div class="actions">
            <span class="chip" v-for="right in r.permissions" :key="right">{{
              roles.permissions[right] || rights[right] || right
            }}</span>
          </div>
        </div>
        <div v-if="!r.builtin" class="actions">
          <button class="link" @click="role(r)">编辑角色</button
          ><button class="link danger" :disabled="!!r.users" @click="role(r, true)">删除角色</button>
        </div>
      </article>
    </section>
    <template v-else>
      <div class="between wrap">
        <h2>当前进程</h2>
        <div class="actions">
          <span class="small muted" v-if="updated">更新于 {{ updated }}</span
          ><label class="row"><input type="checkbox" v-model="auto" />每 10 秒自动刷新</label>
        </div>
      </div>
      <template v-if="health">
        <section class="counters surface">
          <div
            v-for="[label, value] in [
              ['累计请求', health.requests],
              ['累计 5xx', health.errors],
              ['对话处理中', health.running],
              ['P95 耗时', health.p95 == null ? '—' : health.p95 + ' ms'],
            ]"
            :key="label"
          >
            <div class="muted">{{ label }}</div>
            <strong>{{ value }}</strong>
          </div>
        </section>
        <section class="surface stack">
          <div class="between wrap">
            <h3>近期请求耗时</h3>
            <span class="muted small"
              >最近 {{ health.sample }} 次请求中有 {{ health.client_errors }} 次 4xx</span
            >
          </div>
          <svg
            class="plot"
            viewBox="0 0 640 144"
            role="img"
            aria-label="最近请求耗时折线图"
            preserveAspectRatio="none"
          >
            <line v-for="i in [12, 52, 92, 132]" :key="i" x1="0" x2="640" :y1="i" :y2="i" stroke="#dbe8e5" />
            <polyline
              :points="chart.map((pair) => pair.join(',')).join(' ')"
              stroke="#08685f"
              stroke-width="2"
              fill="none"
              vector-effect="non-scaling-stroke"
            />
            <circle v-for="([x, y], i) in chart" :key="i" :cx="x" :cy="y" r="3" fill="#08685f">
              <title>{{ health.series[i] }} ms</title>
            </circle>
          </svg>
          <div class="muted small">
            按时间展示近 {{ chart.length }} 次请求，峰值 {{ Math.max(0, ...health.series) }} ms。P95
            取最近最多 500 次请求，含监控自身查询。
          </div>
        </section>
        <section class="surface stack">
          <h3>依赖与运行环境</h3>
          <dl class="detail-grid">
            <dt>已运行</dt>
            <dd>{{ uptime }}</dd>
            <dt>数据库</dt>
            <dd>{{ health.database }}</dd>
            <dt>向量索引</dt>
            <dd>{{ health.embedding }}</dd>
            <dt>模型密钥</dt>
            <dd>{{ health.configured ? '已配置' : '未配置' }}</dd>
            <dt>支付模式</dt>
            <dd>{{ health.payment }}</dd>
            <dt>短信开关</dt>
            <dd>{{ health.sms ? '启用' : '关闭' }}</dd>
          </dl>
        </section>
      </template>
    </template>
    <el-dialog
      v-if="editing"
      :model-value="true"
      @close="editing = null"
      :title="editing.remove ? '删除角色' : editing.existing ? '编辑角色' : '新增角色'"
      width="480px"
      align-center
      :close-on-click-modal="false"
      :close-on-press-escape="!saving"
      :show-close="!saving"
    >
      <form class="stack" @submit.prevent="changeRole">
        <p role="alert" v-if="dialogError" class="notice bad">{{ dialogError }}</p>
        <p v-if="editing.remove" class="notice warm">
          确定删除「{{ editing.name }}」？删除后将无法继续授予该角色。
        </p>
        <template v-else>
          <label class="field"
            ><span>角色名称</span
            ><input v-model.trim="editing.name" aria-label="角色名称" maxlength="48" required
          /></label>
          <label class="field"
            ><span>角色编码</span
            ><input
              v-model.trim="editing.code"
              aria-label="角色编码"
              pattern="[a-z][a-z0-9_]{2,31}"
              :disabled="editing.existing"
              maxlength="32"
              placeholder="小写字母开头，长度 3 至 32 位"
              required
          /></label>
          <label class="row" v-for="(name, key) in roles.permissions" :key="key"
            ><input type="checkbox" :value="key" v-model="editing.permissions" />{{ name }}</label
          >
          <p class="notice warm" v-if="editing.users">
            权限变更会要求 {{ editing.users }} 个账号重新登录，未确认操作失效。
          </p>
        </template>
        <div class="actions">
          <el-button :disabled="saving" @click="editing = null">取消</el-button
          ><el-button :loading="saving" native-type="submit" type="primary">{{
            editing.remove ? '确认删除' : '保存角色'
          }}</el-button>
        </div>
      </form>
    </el-dialog>
  </div>
</template>
<style scoped>
.system {
  max-width: 1050px;
}
nav {
  border-bottom: 1px solid var(--line);
  gap: 24px;
}
nav button {
  border-bottom: 3px solid transparent;
  padding: 8px 0;
  font-weight: 600;
  color: var(--muted);
}
nav [aria-pressed='true'] {
  border-color: currentColor;
  color: var(--brand);
}
fieldset {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
.grid,
.counters {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 18px;
  align-items: center;
}
.grid:first-child {
  grid-template-columns: 1fr 1fr;
}
.counters {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}
.counters strong {
  font-variant-numeric: tabular-nums;
  color: var(--pine);
  font-size: 23px;
  overflow-wrap: anywhere;
}
.plot {
  width: 100%;
  height: 160px;
}
input[type='checkbox'] {
  width: 17px;
  height: 17px;
  accent-color: var(--brand);
}
.field input,
.field textarea,
.field select {
  border: 1px solid #cbd9d4;
  padding: 8px 10px;
  width: 100%;
  min-width: 0;
  border-radius: 8px;
  background: white;
  color: var(--ink);
  font: inherit;
}
.field textarea {
  resize: vertical;
}
.toggle {
  align-self: end;
  min-height: 40px;
}
.toggles {
  gap: 20px;
}
.role {
  border-top: 1px solid var(--line);
  padding: 14px 0;
  gap: 18px;
}
.role .actions {
  margin-top: 8px;
}
.details {
  min-width: 0;
  overflow-wrap: anywhere;
  flex: 1 1 360px;
}
.role .link:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
@media (max-width: 680px) {
  .grid {
    grid-template-columns: 1fr;
    gap: 12px;
  }
  .counters {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .field input,
  .field textarea,
  .field select {
    font-size: 16px;
  }
}
</style>
