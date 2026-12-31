import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { canConfirm, favorite, query, requestId, sessionFrames, shift } from '../src/lib/model.js'
const host = 'http://127.0.0.1:18849'
let token = ''
async function call(path, data, method = data ? 'POST' : 'GET') {
  const response = await fetch(host + '/api/' + path, {
    method,
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}) },
    body: data ? JSON.stringify(data) : undefined,
  })
  assert.ok(response.ok, path + ' HTTP ' + response.status)
  return path === 'chat/stream' ? response.text() : response.json()
}
const mode = await call('auth/mode')
assert.ok(canConfirm(mode) && !mode.model && !mode.sms_enabled)
token = (await call('auth/login', { username: 'operator', password: 'travel123' })).access_token
const offer = await call('guest/manage/coupons', {
  name: '移动端试用',
  city: '成都',
  threshold: 30,
  discount: 3,
  quantity: 2,
  start: mode.today,
  end: shift(mode.today, 1),
})
token = (await call('auth/login', { username: 'traveler', password: 'travel123' })).access_token
const prior = (await call('business/orders?order_no=XY1004')).items[0]
const review = 'guest/orders/' + prior.order_id + '/review'
assert.equal((await call(review)).eligible, true)
const response = await fetch(host + '/api/' + review, {
  method: 'POST',
  headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/x-www-form-urlencoded' },
  body: 'rating=5&content=' + encodeURIComponent('旅途愉快'),
})
assert.equal(response.status, 200)
assert.equal((await call(review)).review.status, 'pending')
token = ''
const auth = { username: 'mobile-smoke', password: randomUUID() }
token = (await call('auth/register', { ...auth, name: '手机游客' })).access_token
assert.equal((await call('auth/me')).username, auth.username)
token = (await call('auth/login', auth)).access_token
const edited = await call('guest/profile', { name: '试用游客', home_city: '大理', bio: '周末旅行' }, 'PUT')
assert.equal(edited.home_city, '大理')
const claimed = await call('guest/coupons/' + offer.id + '/claim', {})
assert.ok((await call('guest/coupons')).some((x) => x.claim_id === claimed.id))
const request_id = requestId()
const receipt = sessionFrames(await call('chat/stream', { message: '大理洱海怎么玩', request_id }))
assert.equal(receipt.status, 'completed')
assert.equal((await call('chat/requests/' + request_id)).session_id, receipt.session_id)
const plan = await call('trips/plan', {
  city: '成都',
  days: 2,
  people: 2,
  interests: ['亲子'],
  use_ai: false,
})
const payload = favorite(plan)
const saved = await call('trips/favorites', payload)
assert.equal((await call('trips/favorites', payload)).existing, true)
assert.equal((await call('trips/favorites/' + saved.id)).days.length, 2)
await call('trips/favorites/' + saved.id, null, 'DELETE')
assert.equal((await call('trips/favorites')).length, 0)
const day = shift(mode.today, 24)
const room = (await call(query('business/hotels', { city: '成都', day, free_cancel: true }))).items[0]
const preview = await call('business/actions', {
  kind: 'book_room',
  day,
  room_id: room.room_id,
  coupon_id: claimed.id,
})
assert.equal(Number(preview.params.price), room.price - 3)
const confirm = (card) => call('chat/actions/' + card.action_id + '/confirm', { decision: 'confirm' })
const booking = await confirm(preview)
assert.equal(booking.status, 'succeeded')
assert.ok((await confirm(preview)).replayed)
const order_id = booking.result.order_id
assert.equal((await call('business/orders')).total, 1)
assert.equal(
  (await confirm(await call('business/actions', { kind: 'apply_refund', order_id, amount: '2.50' }))).status,
  'succeeded',
)
assert.equal((await call('business/orders/' + order_id)).refunds[0].amount, 2.5)
const second = await confirm(
  await call('business/actions', { kind: 'book_room', day: shift(day, 1), room_id: room.room_id }),
)
const cancelled = await confirm(
  await call('business/actions', { kind: 'cancel_order', order_id: second.result.order_id }),
)
assert.equal(cancelled.result.order_status, 'cancelled')
const changed = randomUUID()
await call('auth/password', { current_password: auth.password, new_password: changed })
token = (await call('auth/login', { ...auth, password: changed })).access_token
assert.ok(token)
console.log(
  'PASS mobile flows: auth profile coupons review chat receipt trips favorites hotels booking replay refund cancellation password',
)
if (process.env.TRAVEL_CHROMIUM) {
  const { chromium } = await import('playwright-core')
  const browser = await chromium.launch({ executablePath: process.env.TRAVEL_CHROMIUM })
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, locale: 'zh-CN' })
    page.setDefaultTimeout(9500)
    const errors = []
    page.on('pageerror', (e) => errors.push(e.message))
    await page.goto(host + '/h5/')

    await page.locator('uni-input input').nth(0).fill(auth.username)
    await page.locator('uni-input input').nth(1).fill(changed)
    await page
      .locator('uni-button')
      .filter({ hasText: /^登录$/ })
      .first()
      .click()
    await page.getByText('最近对话', { exact: true }).first().waitFor()
    await page.getByText('查看我的订单', { exact: false }).first().click()
    await page.getByText('查看订单', { exact: true }).first().waitFor()
    for (const [tab, content] of [
      ['行程', '生成行程'],
      ['酒店', '查询房型'],
      ['订单', '查看详情'],
      ['我的', '修改密码'],
    ]) {
      await page.locator('uni-tabbar').getByText(tab, { exact: true }).click()
      await page.getByText(content, { exact: true }).first().waitFor()
      if (tab === '行程') {
        await page.getByText('生成行程', { exact: true }).first().click()
        const synced = page.waitForResponse(
          (r) => r.url().endsWith('/api/trips/favorites') && r.request().method() === 'POST',
        )
        await page.getByText('收藏行程', { exact: true }).first().click()
        assert.equal((await synced).status(), 200)
        await page.getByText('我的收藏', { exact: true }).first().click()
        await page.getByText('查看行程', { exact: true }).first().waitFor()
      }
      if (tab === '酒店') {
        await page.getByText('核对预订', { exact: true }).first().click()
        await page.getByText('确认模拟办理', { exact: true }).first().waitFor()
      }
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
    }
    assert.deepEqual(errors, [])
    console.log('PASS mobile H5 Chromium login/chat and four additional tabs')
  } finally {
    await browser.close()
  }
}
