<script setup>
import { onMounted, ref, reactive, computed } from 'vue'
import ElMessage from 'element-plus/es/components/message/index.mjs'
import ElMessageBox from 'element-plus/es/components/message-box/index.mjs'
import { request, params, post, state, stamp } from '../api/client.js'
const query = reactive({ keyword: '', page: 1, size: 12 })
const data = ref({ items: [], total: 0, index: null })
const busy = ref(false),
  working = ref(false),
  open = ref(false),
  error = ref(''),
  uploadError = ref(''),
  preview = ref(null),
  file = ref(null)
const empty = () => ({
  name: '',
  source: '',
  city: '',
  hotel_id: null,
  room_kind: '',
  valid_from: state.mode.today,
  valid_to: '',
  policy_code: '',
})
const form = reactive(empty())
const cities = computed(() => [...new Set(state.destinations.map((h) => h.city))])
const hotels = computed(() => state.destinations.filter((h) => !form.city || form.city === h.city))
const kinds = { standard: '普通房', special: '特价房' }
const hotelName = (id) => state.destinations.find((h) => h.id === id)?.name
let seq = 0
async function load(page = 1) {
  const key = ++seq
  busy.value = true
  query.page = page
  error.value = ''
  try {
    const result = await request('/documents?' + params(query))
    if (key === seq) data.value = result
  } catch (e) {
    error.value = e.message
  } finally {
    if (key === seq) busy.value = false
  }
}
async function rebuild() {
  try {
    await ElMessageBox.confirm(
      '系统会先校对全部版本和片段，校验通过后才切换索引。期间可继续查询已发布版本。',
      '重建全部索引',
      { confirmButtonText: '开始重建', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  working.value = true
  error.value = ''
  try {
    const result = await post('/documents/rebuild')
    ElMessage.success('重建完成，共 ' + result.chunk_count + ' 个片段，用时 ' + result.elapsed_ms + ' ms')
    await load(query.page)
  } catch (e) {
    error.value = e.message
  } finally {
    working.value = false
  }
}
async function show(id) {
  try {
    preview.value = await request('/documents/' + id)
  } catch (e) {
    error.value = e.message
  }
}
function begin() {
  file.value = null
  uploadError.value = ''
  Object.assign(form, empty())
  open.value = true
}
function templateChange(value) {
  form.room_kind = value === 'strict' ? 'special' : value ? 'standard' : ''
}
function chooseFile(event) {
  const selected = event.target.files[0]
  file.value = null
  uploadError.value = ''
  if (!selected) return
  const ext = selected.name.split('.').pop().toLowerCase()
  if (!['docx', 'pdf', 'md'].includes(ext)) uploadError.value = '仅支持 .docx、.pdf 和 .md 文件。'
  else if (!selected.size) uploadError.value = '文件为空，请重新选择。'
  else if (selected.size > (ext === 'md' ? 256 * 1024 : 8 * 1024 * 1024))
    uploadError.value = ext === 'md' ? 'Markdown 请控制在 256 KB 内。' : '文件超过 8 MB，请拆分上传。'
  else file.value = selected
}
async function upload() {
  if (working.value) return
  if (!file.value) {
    uploadError.value ||= '请先选择文档。'
    return
  }
  if (!form.source.trim()) {
    uploadError.value = '请填写资料来源。'
    return
  }
  const body = new FormData()
  body.set('file', file.value)
  Object.entries(form).forEach(([key, value]) => {
    if (value) body.set(key, value)
  })
  working.value = true
  uploadError.value = ''
  try {
    const result = await post('/documents', body)
    ElMessage.success(
      '已发布《' + result.name + '》v' + result.version + '，共 ' + result.document_chunks + ' 个片段',
    )
    open.value = false
    query.keyword = ''
    await load()
  } catch (e) {
    uploadError.value = e.message
  } finally {
    working.value = false
  }
}
onMounted(() => load())
</script>
<template>
  <div class="page">
    <div class="page-title">
      <div>
        <h1>旅行资料库</h1>
        <p>维护攻略与退订规则。更新后的条款只适用于新预订。</p>
      </div>
      <div class="actions">
        <el-button :loading="working" @click="rebuild"><Icon name="refresh" />重建索引</el-button>
        <el-button type="primary" :disabled="working" @click="begin"
          ><Icon name="upload" />上传文档</el-button
        >
      </div>
    </div>
    <div class="surface index row wrap" v-if="data.index">
      <span class="chip good"><Icon name="success" :size="15" />索引可用</span>
      <strong>{{ data.index.chunk_count }} 个片段</strong>
      <span
        >{{ data.index.store === 'chroma' ? 'ChromaDB' : '数据库向量' }} ·
        {{ data.index.embedding || '向量信息暂不可用' }}</span
      >
      <span class="muted"
        >索引 {{ data.index.generation.slice(0, 8) }}　更新于 {{ stamp(data.index.updated_at) }}</span
      >
    </div>
    <div class="notice bad" role="alert" v-if="error">{{ error }}</div>
    <section class="surface stack" v-loading="busy">
      <form class="between wrap" @submit.prevent="load()">
        <h2>文档与版本</h2>
        <div class="row">
          <el-input
            v-model.trim="query.keyword"
            placeholder="搜索文档标题"
            clearable
            @clear="load()"
          /><el-button native-type="submit">查询</el-button>
        </div>
      </form>
      <div v-if="!data.items.length" class="empty">暂无匹配文档，请更换检索词。</div>
      <div class="docs">
        <button v-for="d in data.items" :key="d.id" class="doc" @click="show(d.id)">
          <Icon name="doc" :size="21" />
          <span class="grow">
            <span class="row wrap"
              ><strong>{{ d.name }}</strong
              ><small>v{{ d.version }}</small
              ><span :class="['chip', d.active ? 'good' : '']">{{
                d.active ? '生效中' : d.valid_from > state.mode.today ? '待生效' : '历史版本'
              }}</span></span
            >
            <span class="small muted"
              >{{ d.source }} · {{ d.city || '全部城市' }} {{ hotelName(d.hotel_id) }}
              {{ kinds[d.room_kind] }} · {{ d.chunk_count }} 个片段</span
            >
          </span>
          <span class="small muted dates">{{ d.valid_from }} 至 {{ d.valid_to || '长期' }}</span>
          <Icon name="arrow" :size="16" />
        </button>
      </div>
      <div class="pagination">
        <span>共 {{ data.total }} 份文档</span
        ><el-pagination
          layout="prev, pager, next"
          :pager-count="5"
          :current-page="query.page"
          :page-size="query.size"
          :total="data.total"
          @current-change="load"
        />
      </div>
    </section>
    <el-drawer :model-value="!!preview" title="入库正文" size="580px" @close="preview = null">
      <div class="stack" v-if="preview">
        <h2>{{ preview.name }} v{{ preview.version }}</h2>
        <span class="muted"
          >{{ preview.source }} · {{ preview.valid_from }} 至 {{ preview.valid_to || '长期' }}</span
        >
        <ol class="original">
          <li v-for="(line, i) in preview.body.split('\n')" :key="i">{{ line || ' ' }}</li>
        </ol>
      </div>
    </el-drawer>
    <el-dialog
      title="发布旅行资料"
      width="568px"
      v-model="open"
      destroy-on-close
      :close-on-click-modal="false"
      :close-on-press-escape="!working"
      :show-close="!working"
    >
      <form class="stack" @submit.prevent="upload">
        <label class="field"
          ><span>Markdown、Word 或文字版 PDF</span>
          <input type="file" accept=".md,.docx,.pdf" :disabled="working" @change="chooseFile" />
        </label>
        <p class="small muted">
          UTF-8 的 .md 最大 256 KB，.docx 和 .pdf 最大 8 MB，PDF 最多 100 页。只提取正文及 Word
          表格，扫描件请先做 OCR。正文上限 256 KB、512 个片段。
        </p>
        <label class="field"
          ><span>用途</span>
          <el-select
            v-model="form.policy_code"
            placeholder="普通知识资料"
            aria-label="文档用途"
            @change="templateChange"
          >
            <el-option label="普通知识资料" value="" />
            <el-option label="普通房退订规则 · 入住前一天 18 点截止" value="flex18" />
            <el-option label="普通房退订规则 · 入住前一天 12 点截止" value="flex12" />
            <el-option label="特价房退订规则 · 不可退" value="strict" />
          </el-select>
        </label>
        <label v-if="!form.policy_code" class="field"
          ><span>标题</span
          ><el-input
            v-model.trim="form.name"
            maxlength="150"
            placeholder="留空取文件名，同名同范围将创建新版本"
        /></label>
        <label class="field"
          ><span>来源</span
          ><el-input v-model.trim="form.source" maxlength="200" placeholder="例如 酒店服务手册"
        /></label>
        <div class="grid">
          <label class="field"
            ><span>适用城市</span
            ><el-select
              v-model="form.city"
              clearable
              placeholder="全部城市"
              @change="form.hotel_id = null"
              aria-label="适用城市"
              ><el-option v-for="c in cities" :key="c" :label="c" :value="c" /></el-select
          ></label>
          <label class="field"
            ><span>适用酒店</span
            ><el-select v-model="form.hotel_id" clearable placeholder="全部酒店" aria-label="适用酒店"
              ><el-option
                v-for="h in hotels"
                :key="h.id"
                :label="h.city + ' · ' + h.name"
                :value="h.id" /></el-select
          ></label>
          <label v-if="!form.policy_code" class="field"
            ><span>适用房型</span
            ><el-select v-model="form.room_kind" clearable placeholder="全部房型" aria-label="适用房型"
              ><el-option v-for="(label, key) in kinds" :key="key" :label="label" :value="key" /></el-select
          ></label>
        </div>
        <div class="grid">
          <label class="field"
            ><span>生效日期</span
            ><el-date-picker
              v-model="form.valid_from"
              value-format="YYYY-MM-DD"
              type="date"
              :clearable="false"
          /></label>
          <label class="field"
            ><span>失效日期（含当日）</span
            ><el-date-picker
              v-model="form.valid_to"
              value-format="YYYY-MM-DD"
              type="date"
              placeholder="长期有效"
          /></label>
        </div>
        <p class="notice warm" v-if="form.policy_code">
          退订条件由选定模板生成。上传的原文作为补充说明，不能覆盖系统的计费规则。
        </p>
        <p class="notice bad" role="alert" v-if="uploadError">{{ uploadError }}</p>
        <el-button native-type="submit" type="primary" :loading="working">{{
          working ? '正在提取正文并建立索引…' : '校验并发布'
        }}</el-button>
      </form>
    </el-dialog>
  </div>
</template>
<style scoped>
.index {
  gap: 12px 22px;
  font-size: 13px;
}
.doc {
  display: flex;
  width: 100%;
  gap: 15px;
  align-items: center;
  text-align: left;
  border-bottom: 1px solid var(--line);
  padding: 12px 5px;
  overflow-wrap: anywhere;
}
.doc:hover {
  background: var(--quiet);
}
.doc > .icon {
  color: var(--brand);
}
.doc .grow {
  display: grid;
  gap: 4px;
}
.grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
input[type='file'] {
  border: 1px dashed #aecac4;
  padding: 12px;
  border-radius: 9px;
  width: 100%;
}
input::file-selector-button {
  color: var(--brand);
  background: var(--mint);
  border: 0;
  padding: 8px 13px;
  border-radius: 7px;
  cursor: pointer;
  margin-right: 12px;
}
.original {
  padding-left: 34px;
  line-height: 1.9;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.original li::marker {
  color: var(--muted);
  font-size: 12px;
}
@media (max-width: 680px) {
  .dates {
    display: none;
  }
  .doc {
    gap: 7px;
  }
  .doc > .icon:first-child {
    display: none;
  }
}
</style>
