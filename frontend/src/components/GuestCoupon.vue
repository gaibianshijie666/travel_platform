<script setup>
import { computed } from 'vue'
import { state, yuan } from '../api/client.js'
const props = defineProps({ item: { type: Object, required: true }, manage: Boolean, busy: Boolean })
defineEmits(['claim', 'toggle'])
const statusNames = {
  expired: '已过期',
  reserved: '支付中',
  held: '已锁定',
  redeemed: '已核销',
  available: '可使用',
  claimable: '可领取',
}
const status = computed(() => {
  const c = props.item
  if (!props.manage) return statusNames[c.status]
  if (c.end < state.mode.today) return '已结束'
  if (!c.active) return '已停发'
  if (c.start > state.mode.today) return '未开始'
  return c.issued >= c.quantity ? '已领完' : '发放中'
})
</script>
<template>
  <article class="coupon">
    <div class="price-side">
      <strong>{{ yuan(item.discount) }}</strong
      ><span>{{ item.threshold ? '满 ' + item.threshold + ' 元可用' : '无门槛' }}</span>
    </div>
    <div class="detail">
      <div class="row wrap">
        <h3>{{ item.name }}</h3>
        <span class="chip" :class="{ good: ['可领取', '可使用', '发放中'].includes(status) }">{{
          status
        }}</span>
      </div>
      <p>{{ item.city }} · {{ item.hotel_name || '全城酒店' }}</p>
      <p class="muted small">{{ item.start }} 至 {{ item.end }}</p>
      <p class="small muted" v-if="manage">
        已领 {{ item.issued }} / {{ item.quantity }}　已核销 {{ item.redeemed }}
      </p>
    </div>
    <div class="actions">
      <el-button v-if="manage && item.end >= state.mode.today" :disabled="busy" @click="$emit('toggle')">{{
        item.active ? '暂停发放' : '恢复发放'
      }}</el-button>
      <el-button v-if="item.status === 'claimable'" type="primary" :disabled="busy" @click="$emit('claim')"
        >领取</el-button
      >
      <router-link
        v-if="item.status === 'available'"
        class="link"
        :to="{
          name: 'hotels',
          query: { city: item.city, keyword: item.hotel_name || '', coupon: item.claim_id },
        }"
        >去使用 <Icon name="right" :size="16"
      /></router-link>
    </div>
  </article>
</template>
<style scoped>
.coupon {
  display: flex;
  align-items: stretch;
  border: 1px solid #d7e5e1;
  border-radius: 12px;
  overflow: hidden;
  min-width: 0;
  background: white;
}
.price-side {
  display: grid;
  align-content: center;
  justify-content: center;
  text-align: center;
  min-width: 134px;
  color: var(--brand);
  background: #eef8f4;
  padding: 18px 12px;
  border-right: 1px dashed #b3d2c7;
  overflow-wrap: anywhere;
}
.price-side strong {
  font-size: 22px;
  font-variant-numeric: tabular-nums;
}
.price-side span {
  font-size: 12px;
}
.detail {
  flex: 1;
  min-width: 0;
  padding: 16px 20px;
  overflow-wrap: anywhere;
}
.detail p {
  margin-top: 3px;
}
.actions {
  padding-right: 18px;
}
@media (max-width: 680px) {
  .coupon {
    display: grid;
    grid-template-columns: 102px minmax(0, 1fr);
  }
  .price-side {
    min-width: 0;
    grid-row: 1/3;
    padding: 8px;
  }
  .price-side strong {
    font-size: 17px;
  }
  .detail {
    padding: 13px;
    font-size: 13px;
  }
  .actions:not(:empty) {
    padding: 0 12px 12px;
  }
  .actions:empty {
    display: none;
  }
}
</style>
