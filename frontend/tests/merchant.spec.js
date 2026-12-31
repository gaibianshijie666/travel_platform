import { test, expect } from '@playwright/test'

const button = (root, name) => root.getByRole('button', { name, exact: true })
const nav = (root, name) => root.getByRole('link', { name, exact: true })
const dialog = (page) => page.locator('.el-dialog:visible')
const field = (page, name) => dialog(page).getByLabel(name, { exact: true })
async function save(page) {
  await button(dialog(page), '保存').click()
  await button(dialog(page), '确认保存').click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(page.locator('.inventory .notice.good')).toBeVisible()
}

test('个人账号申请、平台审核、商家酒店与房态、独立对账入口', async ({ page, context }) => {
  const token = Date.now().toString(36)
  const company = '青杉文旅' + token
  const hotel = '青杉客舍' + token
  const room = '云影大床房'
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.goto('/#/login')
  await button(page, '注册游客账号').click()
  await page.getByPlaceholder('输入旅行昵称').fill('商家测试')
  await page.locator('input[name=username]').fill('shop' + token)
  await page.locator('input[name=password]').fill('Demo-owner-123')
  await page.getByPlaceholder('再次输入密码').fill('Demo-owner-123')
  await button(page, '注册并登录').click()
  await nav(page, '商家中心').click()
  await expect(nav(page, '酒店管理')).toHaveCount(0)
  await page.getByLabel('商家名称').fill(company)
  await page.getByLabel('联系人', { exact: true }).fill('模拟店主')
  await page.getByLabel('联系电话').fill('13900000001')
  await page.getByLabel('资质编号').fill('TEST' + token)
  await page.locator('.application input[type=file]').setInputFiles({
    name: 'sample.png',
    mimeType: 'image/png',
    buffer: Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAFAAAAAoCAIAAADmAupWAAAAXElEQVR4nOXOMQEAIAzAsFL/Onl4kICLcTQKsvY9lEiMxEiMxEiMxEiMxEiMxEiMxEiMxEiMxEiMxEiMxEiMxEiMxEiMxEiMxEiMxEiMxEiMxEiMxEiMxPg7MO0BvGwDEVWvODAAAAAASUVORK5CYII=',
      'base64',
    ),
  })
  await button(page, '提交入驻申请').click()
  await expect(page.getByText('等待审核', { exact: true })).toBeVisible()
  const admin = await context.newPage()
  await admin.goto('/#/login')
  await admin.locator('.identities').getByText('管理员', { exact: true }).click()
  await nav(admin, '商家审核').click()
  const request = admin.locator('article').filter({ hasText: company })
  await expect(button(request, '下载营业资质')).toBeVisible()
  await button(request, '通过申请').click()
  await button(admin.locator('.el-message-box:visible'), '确认通过').click()
  await expect(admin.locator('.notice.good')).toContainText(company)
  await button(page, '刷新审核状态').click()
  await expect(page.getByText('新增第一家酒店')).toBeVisible()
  await button(page, '酒店与房态').click()
  await expect(page.locator('.hotel-row')).toHaveCount(0)
  await button(page, '新增酒店').click()
  await field(page, '酒店名称').fill(hotel)
  await field(page, '所在城市').fill('大理')
  await field(page, '详细地址').fill('示例街道一号')
  await save(page)
  const row = page.locator('.hotel-row').filter({ hasText: hotel })
  await button(row, '新增房型').click()
  await field(page, '房型名称').fill(room)
  await field(page, '基础房价').fill('268')
  await field(page, '基础库存').fill('3')
  await save(page)
  await expect(row).toContainText(room)
  await expect(page.locator('.hotel-row')).toHaveCount(1)
  if (process.env.TRAVEL_COMMERCE_SCREEN) await page.screenshot({ path: '../.local/commercial-merchant.png' })
  await button(page, '订单与退款').click()
  await expect(page.getByText('暂无符合条件的订单。')).toBeVisible()
  await button(page, '结算对账').click()
  await expect(page.getByText('待对账流水')).toBeVisible()
  expect(errors).toEqual([])
})
