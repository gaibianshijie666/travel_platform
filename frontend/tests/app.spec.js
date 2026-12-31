import { test, expect } from '@playwright/test'

const errors = new WeakMap()
test.beforeEach(async ({ page }) => {
  const list = []
  errors.set(page, list)
  page.on('pageerror', (e) => list.push(e.message))
  page.on('console', (e) => {
    if (e.type() === 'error') list.push(e.text())
  })
  await page.goto('/#/login')
})
test.afterEach(async ({ page }) => {
  expect(errors.get(page)).toEqual([])
})

const click = (root, name) => root.getByText(name, { exact: true }).first().click()
const modal = (page) => page.locator('.el-dialog:visible')
const drawer = (page) => page.locator('.el-drawer:visible')
async function login(page, role) {
  await page.locator('.identities').getByText(role, { exact: true }).click()
  await expect(page.locator('.panorama')).toBeVisible()
}
async function logout(page) {
  if (page.viewportSize().width <= 880) await page.getByLabel('打开菜单').click()
  await page.getByLabel('退出登录').click()
  await expect(page.locator('.login')).toBeVisible()
}
async function ask(page, text) {
  const before = await page.locator('article.turn').count()
  const editor = page.getByLabel('输入消息')
  const loaded = page.waitForResponse((r) => r.url().includes('/api/chat/sessions/') && r.status() === 200)
  await editor.fill(text)
  await editor.press('Enter')
  await loaded
  await expect(page.locator('article.turn')).toHaveCount(before + 1)
  await expect(page.locator('article.turn').last().locator('.timing')).toBeVisible()
  return page.locator('article.turn').last()
}
async function review(page, label) {
  await modal(page).getByRole('button', { name: label, exact: true }).click()
  await expect(modal(page).locator('.notice.good')).toBeVisible()
  await click(modal(page), '关闭')
  await expect(modal(page)).toHaveCount(0)
}

test('多轮订单问答保留引文，改选订单使原确认卡失效', async ({ page }) => {
  await login(page, '游客')
  const first = await ask(page, '订单 XY1001 能免费取消吗？')
  await expect(first).toContainText('368.00')
  await first.locator('summary').click()
  await expect(first).toContainText('特价房除外')
  const card = await ask(page, '帮我取消订单')
  await expect(card.locator('.action-review')).toContainText('待确认')
  await page.reload()
  await expect(page.locator('.action-review')).toContainText('待确认')
  const special = await ask(page, '改看 XY1002，能退吗？')
  await expect(special).toContainText('不可取消')
  await expect(page.locator('.action-review')).toContainText('已失效')
  await expect(page.locator('.action-review')).not.toContainText('确认取消订单')
  await logout(page)
})

test('预约、确认、退款申请、受理、到账、审计可逐步核对', async ({ page }) => {
  await login(page, '游客')
  await click(page.locator('nav'), '找酒店')
  await page.getByRole('button', { name: '预订', exact: true }).first().click()
  await expect(modal(page)).toContainText('不会产生实际扣款')
  await click(modal(page), '确认模拟预订')
  await expect(modal(page)).toContainText('模拟预订成功')
  await click(modal(page), '查看订单详情')
  await expect(drawer(page).locator('.policy')).toBeVisible()
  const orderNo = (await drawer(page).innerText()).match(/XY\d{13}/)[0]
  await click(drawer(page), '申请退款')
  await page.getByLabel('申请金额（元）').fill('36.50')
  await click(modal(page), '核对退款条件')
  await review(page, '确认申请退款')
  await expect(drawer(page)).toContainText('申请已提交')
  await click(drawer(page), '关闭')
  await logout(page)
  await login(page, '运营人员')
  await click(page.locator('nav'), '订单管理')
  await page.getByPlaceholder('输入完整订单号').fill(orderNo)
  await click(page.locator('.filters'), '查询')
  await page
    .getByLabel('查看订单 ' + orderNo)
    .filter({ visible: true })
    .first()
    .click()
  await click(drawer(page), '受理退款')
  await review(page, '确认受理退款')
  await expect(drawer(page)).toContainText('退款处理中')
  await click(drawer(page), '记录模拟到账')
  await review(page, '确认模拟到账')
  await expect(drawer(page)).toContainText('部分退款')
  await expect(drawer(page)).toContainText('已到账')
  await click(drawer(page), '关闭')
  await logout(page)
  await login(page, '管理员')
  await click(page.locator('nav'), '操作审计')
  await page.getByPlaceholder('输入完整订单号').fill(orderNo)
  await click(page.locator('.filters'), '查询')
  await expect(page.locator('article').filter({ hasText: '办理成功' })).toHaveCount(4)
})

test('统计图表、数据表及订单明细沿用同一口径', async ({ page }) => {
  await login(page, '运营人员')
  await click(page.locator('nav'), '经营看板')
  await page.locator('.metrics').getByText('退款到账金额', { exact: true }).click()
  await click(page.locator('.tabs'), '按酒店')
  await expect(page.locator('canvas')).toBeVisible()
  await expect(page.locator('.analysis h3')).toContainText('退款到账金额 · 按酒店')
  await click(page, '核对数据与 SQL')
  await expect(page.locator('pre')).toContainText('processed_at')
  await page.locator('.analysis').getByText('查订单').first().click()
  await expect(page.locator('.notice.good')).toContainText('按到账时间')
  await expect(page.locator('.desktop tbody tr').first()).toBeVisible()
  await page.goBack()
  await click(page, '带入对话')
  await expect(page.getByLabel('输入消息')).toHaveValue(/统计/)
})

test('问数歧义澄清以及时间追问', async ({ page }) => {
  await login(page, '运营人员')
  const question = await ask(page, '上月退款最多的酒店')
  await expect(question).toContainText('退款订单数')
  const result = await ask(page, '按退款到账金额')
  await expect(result.locator('canvas')).toBeVisible()
  const previous = await ask(page, '再往前一个月呢')
  await expect(previous).toContainText('按酒店')
  await expect(previous).toContainText('退款到账金额')
})

test('知识库发布和重建后能展开并核对原文', async ({ page }) => {
  await login(page, '管理员')
  await click(page.locator('nav'), '知识库')
  await click(page, '上传文档')
  await page.locator('input[type=file]').setInputFiles({
    name: '古城散步.md',
    mimeType: 'text/markdown',
    buffer: Buffer.from('# 古城散步\n## 夜游安排\n沿城墙向东步行。'),
  })
  await page.getByPlaceholder('例如 酒店服务手册').fill('测试手册')
  await click(page, '校验并发布')
  await expect(modal(page)).toHaveCount(0)
  await click(page, '重建索引')
  await click(page, '开始重建')
  await expect(page.getByText(/重建完成/)).toBeVisible()
  await click(page, '古城散步')
  await expect(drawer(page)).toContainText('沿城墙向东步行')
})

test('游客小屏可操作，窄屏切换账号不报错', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await login(page, '游客')
  const results = await ask(page, '大理 400 元以内的酒店')
  await expect(results.locator('.result').first()).toBeVisible()
  await ask(page, '只要可以免费取消的')
  await page.getByLabel('打开菜单').click()
  await click(page.locator('nav'), '我的订单')
  await page.getByLabel('查看订单 XY1002').filter({ visible: true }).first().click()
  await expect(drawer(page)).toContainText('不可取消')
  await expect(drawer(page).getByText('申请退款', { exact: true })).toHaveCount(0)
  await click(drawer(page), '关闭')
  await expect(page.locator('.main')).toBeVisible()
  expect(await page.locator('.main').evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  await logout(page)
  await login(page, '管理员')
  await page.getByLabel('打开菜单').click()
  await click(page.locator('nav'), '账号权限')
  await expect(page.getByText('林夏', { exact: true })).toBeVisible()
  await logout(page)
})

test('按偏好规划，切换日期与地点，重排和小屏地图', async ({ page }) => {
  if (!process.env.TRAVEL_LIVE_MAP)
    await page.route('https://tile.openstreetmap.org/**', (route) =>
      route.fulfill({
        status: 200,
        contentType: 'image/png',
        body: Buffer.from(
          'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
          'base64',
        ),
      }),
    )
  await login(page, '游客')
  await click(page.locator('nav'), '行程规划')
  await expect(page.locator('.waypoint').first()).toBeVisible()
  await page.getByRole('combobox', { name: /目的地/ }).selectOption({ label: '成都' })
  await page.getByRole('combobox', { name: /天数/ }).selectOption({ label: '3 天' })
  await page.getByRole('button', { name: '亲子', exact: true }).click()
  await click(page, '生成行程')
  await expect(page.locator('.route-book h2')).toContainText('成都 · 3 日行程')
  await page.getByRole('button', { name: /第 2 天/ }).click()
  await page.locator('.station').nth(1).click()
  await expect(page.locator('.waypoint.chosen')).toHaveText('2')
  if (process.env.TRAVEL_LIVE_MAP) {
    await page.waitForTimeout(2400)
    console.log('tiles', await page.locator('.leaflet-tile-loaded').count())
    await page.screenshot({
      path: process.env.TRAVEL_P2_SCREEN ? '../.local/p2-trip.png' : '../.local/trip-desktop.png',
    })
  }
  const first = await page.locator('.station b').first().innerText()
  await click(page, '换一站')
  await expect(page.getByText('排除 ' + first + ' ×')).toBeVisible()
  await expect(page.getByRole('button', { name: /第 2 天/ })).toHaveAttribute('aria-pressed', 'true')
  await click(page, '撤销换站')
  await expect(page.locator('.station b').first()).toHaveText(first)
  await page.getByLabel('人数').fill('3')
  await expect(page.getByText(/规划条件已修改/)).toBeVisible()
  await expect(page.getByText('换一站')).toHaveCount(0)
  await click(page, '还原条件')
  await expect(page.getByLabel('人数')).toHaveValue('2')
  await page.setViewportSize({ width: 375, height: 812 })
  await expect(page.locator('.sheet')).toBeVisible()
  expect(await page.locator('.main').evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  if (process.env.TRAVEL_LIVE_MAP) {
    await page.locator('.sheet').scrollIntoViewIfNeeded()
    await page.waitForTimeout(1500)
    await page.screenshot({
      path: process.env.TRAVEL_P2_SCREEN ? '../.local/p2-mobile.png' : '../.local/trip-mobile.png',
    })
  }
  await page.reload()
  await expect(page.locator('.route-book h2')).toContainText('成都 · 3 日行程')
  await page.locator('.map-side a').last().click()
  await expect(page).toHaveURL(/hotels.*day=/)
})

test('行程对话与多指标同比', async ({ page }) => {
  await login(page, '游客')
  const trip = await ask(page, '大理三日游，2人预算1500元')
  await expect(trip.locator('.route-book h2')).toContainText('大理 · 3 日行程')
  const adjusted = await ask(page, '改成两天，轻松一点')
  await expect(adjusted.locator('.route-book')).toContainText('舒缓')
  await logout(page)
  await login(page, '运营人员')
  const response = await ask(page, '上月各城市的退款率和复购率同比')
  await expect(response.locator('.analysis')).toHaveCount(2)
  await expect(response.locator('.analysis').last()).toContainText('复购率')
  await expect(response.locator('.analysis').first()).toContainText('同比')
})

test('草稿按账号和会话隔离，快捷提问不清空未发文本', async ({ page }) => {
  await page.setViewportSize({ width: 1360, height: 780 })
  await login(page, '游客')
  const composer = page.getByLabel('输入消息')
  await ask(page, '你好')
  const sid = page.url()
  await composer.fill('明天出发，上午看洱海')
  await page.reload()
  await expect(composer).toHaveValue('明天出发，上午看洱海')
  await expect(page.getByText('已恢复草稿')).toBeVisible()
  await click(page.locator('.quick'), '查看我的订单')
  await expect(page.locator('article.turn')).toHaveCount(2)
  await expect(page.locator('article.turn').last().locator('.timing')).toBeVisible()
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeEnabled()
  await expect.poll(() => page.locator('.scroll').evaluate((el) => el.scrollTop)).toBeGreaterThan(0)
  await expect(composer).toHaveValue('明天出发，上午看洱海')
  await page.locator('.scroll').evaluate((el) => (el.scrollTop = 0))
  await expect(page.getByRole('button', { name: '回到最新消息' })).toBeVisible()
  if (process.env.TRAVEL_P2_SCREEN) await page.screenshot({ path: '../.local/p2-desktop.png' })
  await click(page, '回到最新消息')
  await expect(page.locator('.latest')).toBeHidden()
  await page.locator('.new-chat').click()
  await expect(composer).toHaveValue('')
  await expect(page.locator('.panorama')).toBeVisible()
  await composer.fill('新会话草稿')
  await page.goto(sid)
  await expect(composer).toHaveValue('明天出发，上午看洱海')
  await logout(page)
  await login(page, '运营人员')
  await expect(composer).toHaveValue('')
})

test('流断开后按请求号核对，不自动重复发送', async ({ page }) => {
  await login(page, '游客')
  const posts = []
  const queries = []
  await page.route('**/api/chat/stream', async (route) => {
    const response = await route.fetch()
    posts.push(route.request().postDataJSON().request_id)
    await route.fulfill({ response, body: 'event: token\ndata: {"delta":"半句"}\n\n' })
  })
  page.on('request', (request) => {
    if (request.url().includes('/chat/requests/')) queries.push(request.url().split('/').at(-1))
  })
  await ask(page, '核对订单 XY1001')
  await expect(page.locator('.turn .answer')).toContainText('普通房')
  await expect(page.locator('.turn .answer')).not.toContainText('半句')
  expect(posts).toHaveLength(1)
  expect(queries).toEqual(posts)
  await page.context().setOffline(true)
  await expect(page.getByText(/网络已断开/)).toBeVisible()
  await page.getByLabel('输入消息').fill('保留我的下一句')
  await page.context().setOffline(false)
  await expect(page.getByText(/网络已断开/)).toBeHidden()
  await expect(page.getByLabel('输入消息')).toHaveValue('保留我的下一句')
  expect(posts).toHaveLength(1)
})
