<script setup>
import { computed, ref, reactive, onMounted } from 'vue'
import { state, request, post } from '../api/client.js'
import GuestImage from '../components/GuestImage.vue'
import GuestReview from '../components/GuestReview.vue'
import GuestCoupon from '../components/GuestCoupon.vue'
const person = ref(null),
  draft = reactive({ name: '', home_city: '', bio: '' }),
  editing = ref(false),
  file = ref()
const tab = ref('center'),
  coupons = ref([]),
  reviews = ref([]),
  error = ref(''),
  message = ref(''),
  busy = ref(false)
const visible = computed(() =>
  coupons.value.filter((c) => (tab.value === 'center' ? c.status === 'claimable' : c.status !== 'claimable')),
)
const available = computed(() => coupons.value.filter((c) => c.status === 'available').length)
async function run(work) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    await work()
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
function apply(data) {
  person.value = data
  Object.assign(state.user, { name: data.name, avatar_url: data.avatar_url })
}
function edit() {
  Object.assign(draft, { name: person.value.name, home_city: person.value.home_city, bio: person.value.bio })
  editing.value = true
}
function save() {
  run(async () => {
    apply(await request('/guest/profile', { method: 'PUT', body: { ...draft } }))
    editing.value = false
    message.value = '资料已更新。'
  })
}
function upload(remove = false) {
  const selected = file.value?.files?.[0]
  if (!remove && !selected) return
  const body = new FormData()
  if (!remove) {
    file.value.value = ''
    if (selected.size > 4 * 1024 * 1024) {
      error.value = '头像不能超过 4 MB。'
      return
    }
    body.append('file', selected)
  }
  run(async () => {
    apply(await request('/guest/avatar', remove ? { method: 'DELETE' } : { method: 'PUT', body }))
    message.value = remove ? '头像已移除。' : '头像已更新。'
  })
}
function refresh() {
  run(async () => {
    const data = await request('/guest/profile')
    apply(data)
    ;[coupons.value, reviews.value] = await Promise.all([
      request('/guest/coupons'),
      request('/guest/my-reviews'),
    ])
  })
}
function claim(c) {
  run(async () => {
    await post('/guest/coupons/' + c.id + '/claim', {})
    coupons.value = await request('/guest/coupons')
    tab.value = 'mine'
    message.value = '已领取，预订时可选用本券。'
  })
}
onMounted(refresh)
</script>
<template>
  <div class="profile page">
    <div class="page-title">
      <div>
        <h1>个人中心</h1>
        <p>管理个人资料、优惠券和入住评价。</p>
      </div>
      <button class="link" :disabled="busy" @click="refresh">
        <Icon name="refresh" :class="{ spin: busy }" />刷新
      </button>
    </div>
    <div v-if="error" role="alert" class="notice bad">{{ error }} 请刷新后核对。</div>
    <div v-else-if="message" role="status" class="notice good"><Icon name="success" />{{ message }}</div>
    <section v-if="person" class="surface stack">
      <div class="identity">
        <GuestImage
          v-if="person.avatar_url"
          avatar
          :key="person.avatar_url"
          :src="person.avatar_url"
          alt="我的头像"
        />
        <div v-else class="initial">{{ person.name.slice(0, 1) }}</div>
        <div class="grow">
          <h2>{{ person.name }}</h2>
          <p class="muted small">游客账号　{{ person.username }}</p>
          <p class="row" v-if="person.home_city"><Icon name="pin" :size="15" />{{ person.home_city }}</p>
          <p v-if="person.bio">{{ person.bio }}</p>
        </div>
        <div class="actions">
          <input
            ref="file"
            hidden
            type="file"
            aria-label="头像文件"
            accept="image/png,image/jpeg,image/webp"
            @change="upload()"
          />
          <el-button :disabled="busy" @click="file.click()"
            ><Icon name="upload" :size="16" />上传头像</el-button
          >
          <el-button v-if="!editing" type="primary" :disabled="busy" @click="edit">编辑资料</el-button>
          <button class="link danger" v-if="person.avatar_url" :disabled="busy" @click="upload(true)">
            移除头像
          </button>
        </div>
      </div>
      <p class="small muted">
        头像支持 JPG、PNG 和 WebP，单张不超过 4 MB。演示账号由多人共用，请勿填写真实个人信息。
      </p>
      <form v-if="editing" class="stack" @submit.prevent="save">
        <div class="actions">
          <label class="field grow"
            ><span>昵称</span><el-input v-model="draft.name" maxlength="32" aria-label="昵称" required
          /></label>
          <label class="field grow"
            ><span>常住城市（选填）</span
            ><el-input v-model="draft.home_city" maxlength="32" aria-label="常住城市"
          /></label>
        </div>
        <label class="field"
          ><span>个人简介（选填）</span
          ><el-input
            v-model="draft.bio"
            type="textarea"
            :rows="2"
            maxlength="160"
            show-word-limit
            aria-label="个人简介"
        /></label>
        <div class="actions">
          <el-button type="primary" native-type="submit" :loading="busy">保存资料</el-button
          ><el-button :disabled="busy" @click="editing = false">取消</el-button>
        </div>
      </form>
    </section>
    <section class="surface stack" v-loading="busy">
      <nav aria-label="我的权益">
        <button :aria-pressed="tab === 'center'" @click="tab = 'center'">领券中心</button>
        <button :aria-pressed="tab === 'mine'" @click="tab = 'mine'">
          我的优惠券 <small>{{ available }}</small>
        </button>
        <button :aria-pressed="tab === 'reviews'" @click="tab = 'reviews'">我的评价</button>
      </nav>
      <template v-if="tab === 'reviews'">
        <p v-if="!reviews.length" class="empty">暂无入住评价。离店后可在订单详情中提交评价。</p>
        <GuestReview v-for="item in reviews" :key="item.id" :item="item" />
      </template>
      <template v-else>
        <p class="muted small">
          每人每种限领一张，仅限有效期内下单使用。一单限一张，实付需大于零。支付后优惠券不退回。
        </p>
        <div class="empty" v-if="!visible.length">
          <Icon name="orders" :size="34" />{{
            tab === 'center' ? '暂时没有可领取的优惠券' : '还没有领过优惠券'
          }}
        </div>
        <GuestCoupon v-for="c in visible" :key="c.id" :item="c" :busy="busy" @claim="claim(c)" />
      </template>
    </section>
  </div>
</template>
<style scoped>
.profile {
  max-width: 1070px;
}
.identity {
  display: flex;
  align-items: center;
  gap: 18px;
  flex-wrap: wrap;
  overflow-wrap: anywhere;
}
.identity .grow {
  flex: 1 1 200px;
}
.identity .grow p {
  margin-top: 4px;
}
.initial {
  width: 94px;
  height: 94px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  font-size: 36px;
  background: #dfefeb;
  color: var(--brand);
}
nav {
  display: flex;
  gap: 22px;
  border-bottom: 1px solid var(--line);
}
nav button {
  padding: 7px 0 11px;
  color: var(--muted);
  border-bottom: 3px solid transparent;
}
nav [aria-pressed='true'] {
  font-weight: 600;
  color: var(--brand);
  border-color: currentColor;
}
nav small {
  font-weight: 700;
}
@media (max-width: 680px) {
  .identity {
    gap: 12px;
  }
  .identity .grow {
    flex-basis: 130px;
  }
  .identity .actions {
    gap: 8px;
  }
  nav {
    gap: 13px;
  }
  nav button {
    font-size: 13px;
  }
}
</style>
