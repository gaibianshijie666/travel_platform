<script>
export default {}
</script>
<style>
page {
  background: #f5f8f6;
  color: #193739;
  font-size: 29rpx;
  line-height: 1.6;
  font-family: -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', sans-serif;
}
.screen {
  padding: 28rpx 32rpx 80rpx;
  max-width: 690px;
  margin: auto;
}
view,
input,
textarea,
button {
  box-sizing: border-box;
}
button {
  font-size: 28rpx;
  line-height: 1.55;
  padding: 20rpx 24rpx;
  background: #006456;
  color: #fff;
  font-weight: 600;
  border-radius: 20rpx;
  margin: 0;
}
button::after {
  border: none;
}
button[disabled] {
  opacity: 0.56;
}
button:active {
  opacity: 0.7;
}
.sub {
  background: #e0f1eb;
  color: #006456;
}
.link {
  background: transparent;
  color: #006456;
  padding: 9rpx 0;
  font-weight: 600;
  font-size: 26rpx;
}
.danger {
  color: #993817;
  background: #fff0e9;
}
.h1 {
  font-size: 46rpx;
  font-weight: 700;
  letter-spacing: 1rpx;
  line-height: 1.35;
  margin: 8rpx 0 12rpx;
}
.h2 {
  font-size: 33rpx;
  font-weight: 650;
  line-height: 1.4;
}
.muted,
.small {
  color: #5b7171;
  font-size: 25rpx;
}
.green {
  color: #006456;
}
.money {
  font-size: 36rpx;
  font-weight: 700;
  color: #a64714;
}
.row,
.between,
.actions {
  display: flex;
  align-items: center;
  gap: 16rpx;
  flex-wrap: wrap;
}
.between {
  justify-content: space-between;
}
.actions {
  margin-top: 22rpx;
}
.actions button,
.grow {
  flex: 1;
  min-width: 0;
}
.panel {
  background: #fff;
  border: 1px solid #dee9e5;
  border-radius: 24rpx;
  padding: 28rpx;
  margin: 22rpx 0;
}
.spacer {
  margin-top: 22rpx;
}
.field {
  color: #4c6566;
  font-size: 26rpx;
  margin: 20rpx 0 9rpx;
}
input,
textarea,
.pick {
  display: block;
  padding: 18rpx 22rpx;
  border-radius: 15rpx;
  background: #f0f5f3;
  color: #193739;
  width: 100%;
  height: 83rpx;
  line-height: 46rpx;
  font-size: 29rpx;
  min-height: 0;
}
textarea {
  height: 160rpx;
}
.pick {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.pill {
  padding: 10rpx 21rpx;
  border-radius: 48rpx;
  background: #e9f1ee;
  color: #3b5b56;
  font-size: 26rpx;
  font-weight: 500;
}
.on {
  background: #006456;
  color: #fff;
}
.line {
  border-top: 1px solid #e6eeeb;
  margin-top: 17rpx;
  padding-top: 17rpx;
}
.warn {
  font-size: 26rpx;
  color: #98431f;
  background: #fff1e5;
  border-radius: 16rpx;
  padding: 18rpx 22rpx;
  margin: 18rpx 0;
  word-break: break-all;
}
.body {
  white-space: pre-wrap;
  word-break: break-word;
}
.empty {
  padding: 45rpx 0;
  color: #536d69;
  text-align: center;
}
</style>
