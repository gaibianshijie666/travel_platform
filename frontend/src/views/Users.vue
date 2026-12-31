<script setup>
import { ref, onMounted, reactive, computed } from 'vue'
import ElMessage from 'element-plus/es/components/message/index.mjs'
import { state, request, notifyError } from '../api/client.js'
const data = ref({ items: [], roles: [] }),
  editing = ref(null),
  busy = ref(false),
  error = ref('')
const form = reactive({ role: '', scope_city: '', is_active: true })
const cities = computed(() => [...new Set(state.destinations.map((d) => d.city))])
const names = {
  'orders:own': '本人订单',
  'hotels:book': '模拟预订',
  'system:manage': '系统管理',
  'merchants:review': '商家审批与对账',
  'inventory:manage': '酒店房型与房价库存管理',
  'actions:confirm': '确认本人操作',
  'orders:manage': '订单管理',
  'refunds:process': '处理退款',
  'reports:read': '经营统计',
  'audit:read': '审计记录',
  'documents:write': '维护知识库',
  'users:manage': '权限配置',
}
async function load() {
  busy.value = true
  error.value = ''
  try {
    data.value = await request('/admin/users')
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
function edit(item) {
  editing.value = item
  Object.assign(form, { role: item.role, scope_city: item.scope_city, is_active: item.is_active })
}
async function save() {
  busy.value = true
  try {
    await request('/admin/users/' + editing.value.id, {
      method: 'PUT',
      body: { ...form, scope_city: !['traveler', 'admin'].includes(form.role) ? form.scope_city : '' },
    })
    editing.value = null
    ElMessage.success('账号权限已保存')
    await load()
  } catch (e) {
    notifyError(e)
  } finally {
    busy.value = false
  }
}
onMounted(load)
</script>
<template>
  <div class="page">
    <div class="page-title">
      <div>
        <h1>账号与授权</h1>
        <p>游客只能访问本人的订单，运营人员可限定负责城市。</p>
      </div>
    </div>
    <div v-if="error" class="notice bad">{{ error }} <button class="link" @click="load">重试</button></div>
    <div class="surface stack" v-loading="busy">
      <section v-for="item in data.items" :key="item.id" class="person">
        <div class="grow">
          <div class="row wrap">
            <h3>{{ item.name }}</h3>
            <small class="muted">{{ item.username }}</small><span
              v-if="state.user.id === item.id"
              class="chip good"
              >当前账号</span
            >
          </div>
          <div class="muted small">
            {{ item.role_name }} · {{ item.bound ? '本人订单' : item.scope_city || '全部城市' }}
          </div>
        </div>
        <span :class="['chip', item.is_active ? 'good' : 'bad']">{{
          item.is_active ? '已启用' : '已停用'
        }}</span>
        <button class="link" :disabled="item.id === state.user.id" @click="edit(item)">配置</button>
      </section>
    </div>
    <h2>各角色可用功能</h2>
    <section class="surface stack">
      <div class="row wrap" v-for="r in data.roles" :key="r.code">
        <strong>{{ r.name }}</strong><span class="chip" v-for="p in r.permissions" :key="p">{{
          names[p] || p
        }}</span>
      </div>
    </section>
    <el-dialog :model-value="!!editing" title="配置账号权限" width="440px" @close="editing = null">
      <div class="stack" v-if="editing">
        <strong>{{ editing.name }}（{{ editing.username }}）</strong>
        <label class="field"
          ><span>角色</span
          ><el-select v-model="form.role" :disabled="editing.bound" aria-label="角色">
            <el-option
              v-for="r in data.roles.filter((r) => (r.code === 'traveler') === editing.bound)"
              :key="r.code"
              :label="r.name"
              :value="r.code"
            /> </el-select
        ></label>
        <label v-if="!['traveler', 'admin'].includes(form.role)" class="field"
          ><span>授权城市</span
          ><el-select v-model="form.scope_city" clearable placeholder="全部城市" aria-label="授权城市">
            <el-option v-for="c in cities" :key="c" :label="c" :value="c" /> </el-select
        ></label>
        <div class="row">允许登录 <el-switch v-model="form.is_active" aria-label="允许登录" /></div>
        <div class="notice warm">授权发生变化时，旧登录、会话和待确认操作都会失效。</div>
      </div>
      <template #footer
        ><el-button @click="editing = null">取消</el-button
        ><el-button type="primary" :loading="busy" @click="save">保存权限</el-button></template
      >
    </el-dialog>
  </div>
</template>
<style scoped>
.person {
  display: flex;
  gap: 22px;
  align-items: center;
  border-bottom: 1px solid var(--line);
  padding-bottom: 15px;
}
.person:last-child {
  border: 0;
  padding-bottom: 0;
}
.person .grow {
  line-height: 1.9;
}
strong {
  min-width: 76px;
}
</style>
