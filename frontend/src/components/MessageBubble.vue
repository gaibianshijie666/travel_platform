<script setup>
import { defineAsyncComponent } from 'vue'
import ActionConfirm from './ActionConfirm.vue'
import ChartPanel from './ChartPanel.vue'
import { can, yuan, prepareAction } from '../api/client.js'
const TripResult = defineAsyncComponent(() => import('./TripResult.vue'))
defineProps({ turn: { type: Object, required: true }, busy: Boolean })
defineEmits(['ask'])
</script>
<template>
  <article class="turn">
    <div class="question">{{ turn.message }}</div>
    <div class="answer">
      <img src="/favicon.svg" alt="行屿" width="31" height="31" />
      <div class="grow">
        <div v-if="!turn.answer && turn.status === 'running'" class="thinking row">
          <Icon name="loading" class="spin" />正在核对资料和条件…
        </div>
        <div class="multitext">{{ turn.answer }}</div>
        <p v-if="turn.note" class="muted small">{{ turn.note }}</p>
        <div v-if="turn.rooms?.length" class="results">
          <div class="result" v-for="(room, i) in turn.rooms" :key="room.room_id">
            <div class="grow">
              <strong>{{ i + 1 }}. {{ room.hotel_name }}</strong> <small>{{ room.room_name }}</small>
              <div class="small muted">{{ room.depart_date }} 入住 · {{ room.policy.hint }}</div>
            </div>
            <strong class="price">{{ yuan(room.price) }}</strong>
            <el-button
              v-if="can('hotels:book')"
              size="small"
              @click="prepareAction({ kind: 'book_room', room_id: room.room_id, day: room.depart_date })"
              >预订</el-button
            >
          </div>
        </div>
        <div v-if="turn.orders?.length && !turn.action" class="results">
          <div class="result" v-for="order in turn.orders" :key="order.order_id">
            <div class="grow">
              <strong>{{ order.city }} · {{ order.hotel_name }}</strong> <small>{{ order.kind_name }}</small>
              <div class="small muted">{{ order.order_no }} · {{ order.depart_date }} 入住</div>
            </div>
            <button
              v-if="turn.orders.length > 1"
              :disabled="busy"
              class="link"
              @click="$emit('ask', '核对订单 ' + order.order_no)"
            >
              查条款
            </button>
            <router-link class="link" :to="{ name: 'orders', query: { id: order.order_id } }"
              >详情<Icon name="arrow" :size="13"
            /></router-link>
          </div>
        </div>
        <TripResult v-if="turn.itinerary" :plan="turn.itinerary" compact />
        <ActionConfirm v-if="turn.action" :card="turn.action" inline />
        <ChartPanel v-if="turn.analysis" :data="turn.analysis" compact /><ChartPanel
          v-for="extra in turn.analysis?.additional"
          :key="extra.plan.metric"
          :data="extra"
          compact
        />
        <router-link
          v-if="turn.graph"
          class="link"
          :to="{
            name: 'graph',
            query: { start: turn.graph.start, topic: turn.graph.topic, relation: turn.graph.relation },
          }"
          ><Icon name="connect" /> 探索{{ turn.graph.start }}的地点关系</router-link
        >
        <div v-if="turn.citations?.length" class="references">
          <template v-for="cite in turn.citations" :key="cite.index">
            <a
              v-if="cite.url && /^https?:\/\//i.test(cite.url)"
              class="web-source"
              :href="cite.url"
              target="_blank"
              rel="noopener noreferrer"
            >
              <strong>{{ cite.document_name }} ↗</strong>
              <span>{{ cite.source }} {{ cite.published }}</span>
            </a>
            <details v-else>
              <summary>
                <span class="num">[{{ cite.index }}]</span> {{ cite.document_name }}
                <span class="muted">v{{ cite.version }}</span>
                <Icon name="down" :size="13" />
              </summary>
              <div class="source">
                <div class="muted small">
                  {{ cite.source }} · {{ cite.heading_path }} · 第 {{ cite.line }} 行
                </div>
                <p class="multitext">{{ cite.snippet }}</p>
                <p v-if="cite.bm25_score != null || cite.rerank_score != null" class="small muted">
                  <span v-if="cite.bm25_score != null">BM25 {{ cite.bm25_score.toFixed(2) }}　</span>
                  <span v-if="cite.rerank_score != null">BGE 精排 {{ cite.rerank_score.toFixed(2) }}</span>
                </p>
              </div>
            </details>
          </template>
        </div>
        <div class="suggestions actions" v-if="turn.suggestions">
          <el-button
            round
            size="small"
            v-for="s in turn.suggestions"
            :key="s"
            :disabled="busy"
            @click="$emit('ask', s)"
            >{{ s }}</el-button
          >
        </div>
        <p class="muted small timing" v-if="turn.first_token_ms != null">
          <span v-if="turn.model_calls?.some((c) => c.ok)"
            >{{
              turn.model_calls?.some((c) => c.model === 'deepseek-v4-pro') ? 'DeepSeek Pro' : 'DeepSeek Flash'
            }}
            · 思考已关闭　</span
          >首字 {{ turn.first_token_ms }} ms
        </p>
      </div>
    </div>
  </article>
</template>
<style scoped>
.turn {
  margin-bottom: 32px;
  min-width: 0;
}
.question {
  padding: 12px 18px;
  border-radius: 18px 18px 4px 18px;
  overflow-wrap: anywhere;
  white-space: pre-line;
  background: #e1f1ec;
  color: #123f40;
  width: fit-content;
  max-width: 82%;
  margin: 0 0 22px auto;
  font-size: 15px;
}
.answer {
  display: flex;
  gap: 14px;
  align-items: flex-start;
  font-size: 15px;
}
.answer > .grow {
  padding-top: 1px;
}
.thinking {
  min-height: 32px;
  color: var(--muted);
}
.results {
  margin: 14px 0;
  border: 1px solid var(--line);
  background: white;
  border-radius: 13px;
  overflow: hidden;
}
.result {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 13px 16px;
  border-bottom: 1px solid var(--line);
  font-size: 14px;
}
.result:last-child {
  border: none;
}
.result .price {
  font-size: 15px;
}
.result .small {
  margin-top: 4px;
}
.references {
  margin-top: 12px;
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.web-source {
  display: grid;
  gap: 3px;
  min-width: 0;
  padding: 7px 10px;
  font-size: 12px;
  color: var(--brand);
  background: #e9f2ef;
  border-radius: 6px;
  overflow-wrap: anywhere;
}
.web-source:hover strong {
  text-decoration: underline;
}
details[open] {
  flex: 1 0 100%;
  min-width: 0;
}
summary {
  display: flex;
  align-items: center;
  gap: 5px;
  cursor: pointer;
  color: var(--brand);
  font-size: 12px;
  padding: 5px 9px;
  background: #e9f2ef;
  border-radius: 6px;
  overflow-wrap: anywhere;
}
summary::-webkit-details-marker {
  display: none;
}
details[open] summary .icon {
  transform: rotate(180deg);
}
.source {
  padding: 12px 14px;
  border-radius: 0 0 9px 9px;
  font-size: 13px;
  background: white;
  border: 1px solid var(--line);
  overflow-wrap: anywhere;
}
.source > p {
  margin-top: 5px;
}
.suggestions {
  margin-top: 14px;
}
.timing {
  font-size: 11px;
  margin-top: 10px;
}
@media (max-width: 680px) {
  .answer {
    gap: 9px;
  }
  .answer > img {
    width: 26px;
    height: 26px;
  }
  .result {
    flex-wrap: wrap;
    gap: 6px 12px;
    padding: 12px;
  }
  .result .grow {
    flex-basis: 100%;
  }
  .question {
    max-width: 92%;
  }
  .result .price {
    margin-right: auto;
  }
}
</style>
