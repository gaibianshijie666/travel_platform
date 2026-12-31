<script setup>
import PaymentPanel from '../components/PaymentPanel.vue'
</script>
<template>
  <div class="page">
    <div class="page-title">
      <div>
        <h1>交易记录</h1>
        <p>核对本账号最近 100 笔扫码支付与原路退款操作。</p>
      </div>
    </div>
    <PaymentPanel />
  </div>
</template>
