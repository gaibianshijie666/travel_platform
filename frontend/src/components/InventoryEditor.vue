<script setup>
import { computed, ref, reactive } from 'vue'
import { request, state, yuan, dayAfter } from '../api/client.js'

const props = defineProps({
  target: { type: Object, required: true },
  cities: { type: Array, required: true },
})
const emit = defineEmits(['close', 'refresh'])
const { hotel, room, day, type } = props.target
const prefix = props.target.inventoryPath || '/inventory'
const scope = state.user.scope_city
const isHotel = type === 'hotel' || type === 'toggleHotel'
const entity = isHotel ? hotel : room
const calendar = type === 'calendar'
const toggling = type.startsWith('toggle')
const action = entity?.active ? '下架' : '上架'
const label = isHotel ? '酒店' : '房型'
const title = calendar ? '调价调库存' : (toggling ? action : entity ? '编辑' : '新增') + label
const saving = ref(false),
  error = ref(''),
  preview = ref(null)
const form = reactive({
  name: entity?.name || '',
  city: hotel?.city || scope || props.target.city || '',
  address: hotel?.address || '',
  star_level: hotel?.star_level ?? 4,
  score: hotel?.score ?? 4.5,
  tags: hotel?.tags.join('、') || '',
  active: entity?.active ?? true,
  kind: room?.kind || 'standard',
  price: room?.price ?? '',
  stock: room?.stock ?? '',
  start: day,
  end: day,
  priceMode: 'keep',
  stockMode: 'keep',
  specialPrice: room?.day_price ?? '',
  specialStock: room?.day_stock ?? '',
})
const endLimit = dayAfter(365)
const lastAllowed = computed(() =>
  form.start && form.start <= dayAfter(335)
    ? new Date(Date.parse(form.start + 'T00:00:00Z') + 30 * 86400000).toISOString().slice(0, 10)
    : endLimit,
)
const span = computed(() => Math.round((Date.parse(form.end) - Date.parse(form.start)) / 86400000) + 1)
const fields = [
  {
    key: 'price',
    mode: 'priceMode',
    value: 'specialPrice',
    name: '房价',
    unit: '元 / 晚',
    min: 0.01,
    max: 99999999.99,
    step: 0.01,
  },
  {
    key: 'stock',
    mode: 'stockMode',
    value: 'specialStock',
    name: '库存',
    unit: '间 · 含已订',
    min: 0,
    max: 9999,
    step: 1,
  },
]
function datesChanged() {
  if (form.end < form.start || form.end > lastAllowed.value) form.end = form.start
}
function restoreDefaults() {
  form.priceMode = 'clear'
  form.stockMode = 'clear'
  error.value = ''
}
function reject(message) {
  error.value = message
}
function review() {
  if (saving.value) return
  error.value = ''
  let body = {},
    rows = [],
    url,
    method = entity ? 'PUT' : 'POST'
  if (calendar) {
    if (
      !form.start ||
      !form.end ||
      !(span.value > 0 && span.value <= 31) ||
      form.start < state.mode.today ||
      form.end > endLimit
    )
      return reject('请在未来一年内选择连续 1 至 31 天，含首尾两天。')
    if (form.priceMode === 'keep' && form.stockMode === 'keep')
      return reject('请先选择要指定或恢复默认的房价、库存。')
    url = prefix + '/rooms/' + room.id + '/calendar'
    body = { start: form.start, end: form.end, revision: room.revision }
    rows.push([
      '入住日期',
      form.start + (form.end !== form.start ? ' 至 ' + form.end : '') + '（' + span.value + ' 天）',
    ])
    for (const field of fields) {
      const choice = form[field.mode]
      if (choice !== 'keep') body[field.key] = choice === 'clear' ? null : Number(form[field.value])
      const value = field.key === 'price' ? yuan(form[field.value]) : form[field.value] + ' 间'
      const fallback =
        field.key === 'price' ? '恢复基础价，周五六加 ¥30' : '恢复基础库存 ' + room.stock + ' 间'
      rows.push([
        field.name,
        choice === 'keep' ? '保持原设置' : choice === 'clear' ? fallback : '每天指定 ' + value,
      ])
    }
    if (
      form.start <= day &&
      form.end >= day &&
      body.stock !== undefined &&
      (body.stock ?? room.stock) < room.sold
    ) {
      return reject(day + ' 已订 ' + room.sold + ' 间，库存不能低于已订间数。')
    }
  } else {
    if (!form.name.trim()) return reject('请填写' + label + '名称。')
    body = { name: form.name.trim(), active: toggling ? !entity.active : form.active }
    if (entity) body.revision = entity.revision
    if (isHotel) {
      if (!form.city.trim() || !form.address.trim()) return reject('请填写城市和地址。')
      url = prefix + '/hotels' + (hotel ? '/' + hotel.id : '')
      const tags = toggling
        ? hotel.tags
        : [
            ...new Set(
              form.tags
                .split(/[，、,]/)
                .map((t) => t.trim())
                .filter(Boolean),
            ),
          ]
      if (tags.join('、').length > 256) return reject('特色标签合计不能超过 256 字。')
      Object.assign(body, {
        city: form.city.trim(),
        address: form.address.trim(),
        star_level: form.star_level,
        score: form.score,
        tags,
      })
      rows = [
        ['酒店名称', body.name],
        ['所在城市', body.city],
        ['详细地址', body.address],
        ['星级及评分', body.star_level + ' 星 · ' + body.score + ' 分'],
        ['特色标签', tags.join('、') || '无'],
      ]
    } else {
      url = room ? prefix + '/rooms/' + room.id : prefix + '/hotels/' + hotel.id + '/rooms'
      Object.assign(body, { kind: form.kind, price: Number(form.price), stock: form.stock })
      rows = [
        ['房型名称', body.name],
        ['房型类别', body.kind === 'special' ? '特价房' : '普通房'],
        ['基础房价', yuan(body.price)],
        ['基础库存', body.stock + ' 间'],
      ]
    }
    rows.push(['销售状态', body.active ? '上架' : '下架'])
    if (toggling)
      rows = [
        [label + '名称', entity.name],
        ...(isHotel ? [['所在城市', hotel.city]] : []),
        ['销售状态', action],
      ]
  }
  preview.value = { url, body, method, rows }
}
if (toggling) review()
async function submit() {
  if (!preview.value || saving.value) return
  saving.value = true
  error.value = ''
  const { url, body, method } = preview.value
  try {
    const result = await request(url, { method, body, signal: AbortSignal.timeout(30000) })
    emit('refresh', {
      id: result.id,
      name: body.name,
      city: body.city,
      day: body.start,
      message: calendar
        ? '已更新 ' + room.name + ' 的 ' + span.value + ' 天房价库存。'
        : body.name + ' 已' + (toggling ? action : '保存') + '。',
    })
  } catch (e) {
    if (e.name === 'AbortError') return
    if (e.status === 409 || !e.status || e.status >= 500) {
      const message =
        e.status === 409
          ? e.message + ' 请核对最新信息后再操作。'
          : '未收到完整回执，请先核对列表和操作记录。系统不会自动重发。'
      emit('refresh', { uncertain: true, message, name: body.name, city: body.city, day: body.start })
      return
    }
    error.value = e.message
    if (!toggling) preview.value = null
  } finally {
    saving.value = false
  }
}
const impact = computed(() => {
  if (calendar) return '指定值会覆盖所选日期已有的相应设置。已成交订单的价格不变。'
  if (preview.value?.body.active === false)
    return isHotel ? '酒店下架后，所有房型暂停接受新预订，原订单保留。' : '该房型暂停接受新预订，原订单保留。'
  if (!isHotel && !hotel.active) return '所在酒店处于下架状态，酒店上架前此房型不可预订。'
  if (isHotel) return '酒店信息将用于搜索和展示。可售房型由上架状态与当日余量共同决定。'
  return '基础房价与库存用于未单独指定的日期。此次修改不会变更已成交订单价格。'
})
function close() {
  if (!saving.value) emit('close')
}
</script>
<template>
  <el-dialog
    :model-value="true"
    @close="close"
    :title="preview ? '确认' + title : title"
    :close-on-click-modal="false"
    :close-on-press-escape="!saving"
    :show-close="!saving"
    width="548px"
    align-center
  >
    <div class="inventory-editor stack">
      <div v-if="hotel && !isHotel" class="caption">
        <strong>{{ hotel.city }} · {{ hotel.name }}</strong>
        <span v-if="calendar"> / {{ room.name }}</span>
        <p v-if="calendar" class="muted small">
          {{ day }}　{{ yuan(room.day_price) }} / 晚　总库存 {{ room.day_stock }} 间 · 已订 {{ room.sold }} 间
        </p>
      </div>
      <div v-if="error" class="notice bad" role="alert"><Icon name="warn" />{{ error }}</div>
      <template v-if="preview">
        <dl class="detail-grid">
          <template v-for="[key, value] in preview.rows" :key="key"
            ><dt>{{ key }}</dt>
            <dd>{{ value }}</dd></template
          >
        </dl>
        <div class="notice warm"><Icon name="info" />{{ impact }}</div>
        <div class="actions footer">
          <el-button :disabled="saving" @click="toggling ? close() : (preview = null)">{{
            toggling ? '取消' : '返回修改'
          }}</el-button>
          <el-button type="primary" :loading="saving" @click="submit">{{
            toggling ? '确认' + action : '确认保存'
          }}</el-button>
        </div>
      </template>
      <form class="stack" v-else @submit.prevent="review">
        <template v-if="calendar">
          <div class="pair">
            <label class="field"
              ><span>开始日期</span
              ><input
                aria-label="开始日期"
                v-model="form.start"
                @change="datesChanged"
                type="date"
                required
                :min="state.mode.today"
                :max="endLimit"
            /></label>
            <label class="field"
              ><span>结束日期</span
              ><input
                aria-label="结束日期"
                v-model="form.end"
                type="date"
                required
                :min="form.start || state.mode.today"
                :max="lastAllowed"
            /></label>
          </div>
          <div class="between small muted wrap">
            <span
              >含首尾，最多 31 天<span v-if="span > 0"> · 已选 {{ span }} 天</span></span
            >
            <button type="button" class="link" @click="restoreDefaults">房价和库存都恢复默认</button>
          </div>
          <div class="pair" v-for="field in fields" :key="field.key">
            <label class="field"
              ><span>{{ field.name }}操作</span
              ><select :aria-label="field.name + '操作'" v-model="form[field.mode]">
                <option value="keep">保持不变</option>
                <option value="set">指定{{ field.name }}</option>
                <option value="clear">恢复默认</option>
              </select></label
            >
            <label v-if="form[field.mode] === 'set'" class="field"
              ><span>指定{{ field.name }}（{{ field.unit }}）</span
              ><input
                :aria-label="'指定' + field.name"
                v-model.number="form[field.value]"
                type="number"
                required
                :min="field.min"
                :max="field.max"
                :step="field.step"
            /></label>
            <p v-else class="explain muted">
              {{
                form[field.mode] === 'keep'
                  ? '保留每天已有设置'
                  : field.key === 'price'
                    ? '基础价 ' + yuan(room.price) + '，周五六另加 ¥30'
                    : '基础库存 ' + room.stock + ' 间，含已订间数'
              }}
            </p>
          </div>
          <div class="notice">
            <Icon name="info" />指定房价为每晚最终价，周五、周六不再加价。总库存不得少于当天已订间数。
          </div>
        </template>
        <template v-else>
          <template v-if="isHotel">
            <label class="field"
              ><span>酒店名称</span
              ><input
                v-model="form.name"
                aria-label="酒店名称"
                required
                maxlength="128"
                placeholder="输入同城唯一的酒店名称"
            /></label>
            <label class="field"
              ><span>所在城市</span
              ><input
                v-model="form.city"
                aria-label="所在城市"
                :disabled="!!entity || !!scope"
                required
                maxlength="32"
                list="inventory-cities"
                placeholder="输入城市或从现有城市中选取"
            /></label>
            <datalist id="inventory-cities">
              <option v-for="city in cities" :key="city">{{ city }}</option>
            </datalist>
            <label class="field"
              ><span>详细地址</span
              ><input
                v-model="form.address"
                aria-label="详细地址"
                required
                maxlength="256"
                placeholder="所在区县、街道和门牌号"
            /></label>
            <div class="pair">
              <label class="field"
                ><span>星级</span
                ><select v-model.number="form.star_level" aria-label="星级">
                  <option v-for="n in 5" :key="n" :value="n">{{ n }} 星</option>
                </select></label
              >
              <label class="field"
                ><span>评分（0 至 5 分）</span
                ><input
                  type="number"
                  aria-label="评分"
                  v-model.number="form.score"
                  required
                  min="0"
                  max="5"
                  step="0.1"
              /></label>
            </div>
            <label class="field"
              ><span>特色标签</span
              ><input
                v-model="form.tags"
                aria-label="特色标签"
                maxlength="256"
                placeholder="湖景、早餐、地铁，使用顿号或逗号分隔"
            /></label>
          </template>
          <template v-else>
            <label class="field"
              ><span>房型名称</span
              ><input
                v-model="form.name"
                aria-label="房型名称"
                maxlength="64"
                required
                placeholder="例如 湖景双床房"
            /></label>
            <label class="field"
              ><span>房型类别</span
              ><select v-model="form.kind" aria-label="房型类别" :disabled="!!entity">
                <option value="standard">普通房</option>
                <option value="special">特价房</option>
              </select></label
            >
            <div class="pair">
              <label class="field"
                ><span>基础房价（元 / 晚）</span
                ><input
                  type="number"
                  v-model.number="form.price"
                  aria-label="基础房价"
                  min="0.01"
                  max="99999969.99"
                  step="0.01"
                  required
              /></label>
              <label class="field"
                ><span>基础库存（间）</span
                ><input
                  type="number"
                  aria-label="基础库存"
                  v-model.number="form.stock"
                  min="0"
                  max="9999"
                  step="1"
                  required
              /></label>
            </div>
            <div class="notice">
              <Icon name="info" />周五、周六自动加
              ¥30，指定日期的房价与库存优先。房型类别决定适用的退订条款，创建后不可修改。
            </div>
          </template>
          <label class="row active"
            ><input type="checkbox" v-model="form.active" aria-label="上架销售" />上架销售</label
          >
        </template>
        <div class="actions footer">
          <el-button @click="close">取消</el-button
          ><el-button native-type="submit" type="primary">保存</el-button>
        </div>
      </form>
    </div>
  </el-dialog>
</template>
<style scoped>
.inventory-editor {
  color: var(--ink);
  overflow-wrap: anywhere;
}
.caption {
  padding: 12px 14px;
  background: var(--quiet);
  border-radius: 10px;
  font-size: 14px;
}
.caption .muted {
  margin-top: 4px;
}
.pair {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  align-items: end;
}
.explain {
  padding-bottom: 8px;
  font-size: 13px;
}
.field input,
.field select {
  background: white;
  color: var(--ink);
  border: 1px solid #cddbd7;
  border-radius: 9px;
  min-width: 0;
  width: 100%;
  box-sizing: border-box;
  height: 40px;
  padding: 0 11px;
  font: inherit;
}
.field input:disabled,
.field select:disabled {
  background: var(--quiet);
  opacity: 1;
  color: var(--muted);
}
.field input:focus,
.field select:focus {
  outline: 2px solid #4d988b;
  outline-offset: 1px;
}
.active {
  cursor: pointer;
  width: fit-content;
  font-size: 14px;
}
.active input {
  accent-color: var(--brand);
  width: 17px;
  height: 17px;
}
.footer {
  justify-content: flex-end;
  border-top: 1px solid var(--line);
  padding-top: 16px;
}
.detail-grid dd {
  font-weight: 550;
  color: var(--ink);
}
@media (max-width: 600px) {
  .inventory-editor,
  .inventory-editor form {
    gap: 12px;
  }
  .field input,
  .field select {
    font-size: 16px;
    padding: 0 7px;
  }
  .pair {
    gap: 8px;
  }
  .pair:has(input[type='date']) {
    grid-template-columns: minmax(0, 1fr);
  }
  .explain {
    font-size: 12px;
    padding-bottom: 4px;
  }
  .footer {
    padding-top: 12px;
  }
  .footer .el-button {
    flex: 1;
  }
  .footer .el-button + .el-button {
    margin: 0;
  }
}
</style>
