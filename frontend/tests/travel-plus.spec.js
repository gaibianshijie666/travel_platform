import { expect, test } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'

const button = (root, name) => root.getByRole('button', { name, exact: true })
const tile = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
  'base64',
)

test.beforeEach(async ({ context, page }) => {
  // 本地测试瓦片只验证地图组件与行程联动，不向图商发请求。
  await context.route('https://tile.openstreetmap.org/**', (route) =>
    route.fulfill({ contentType: 'image/png', body: tile }),
  )
  await page.goto('/#/login')
})

async function register(page) {
  const account = 'demo_' + randomUUID().slice(0, 12)
  const password = randomUUID()
  await button(page, '注册游客账号').click()
  await page.getByPlaceholder('输入旅行昵称').fill('行屿试游')
  await page.locator('input[name="username"]').fill(account)
  await page.locator('input[name="password"]').fill(password)
  await page.getByPlaceholder('再次输入密码').fill(password)
  await button(page, '注册并登录').click()
  await expect(page.locator('.panorama')).toContainText('行屿试游')
  return { account, password }
}

async function login(page, account, password) {
  await page.getByPlaceholder('请输入账号').fill(account)
  await page.getByPlaceholder('请输入密码').fill(password)
  await button(page.locator('.login-form'), '登录').click()
}

async function trips(page) {
  await page.getByRole('navigation').getByText('行程规划', { exact: true }).first().click()
  await expect(page.locator('.route-book')).toBeVisible()
}

test('个人游客注册、改密、旧密码失效及新密码登录', async ({ page }) => {
  const { account, password } = await register(page)
  const updated = randomUUID()
  await button(page, '修改密码').click()
  const dialog = page.getByRole('dialog', { name: '修改密码' })
  await dialog.getByPlaceholder('请输入当前密码').fill(password)
  await dialog.getByPlaceholder('至少 8 个字符').fill(updated)
  await dialog.getByPlaceholder('再次输入新密码').fill(password)
  await button(dialog, '确认修改').click()
  await expect(dialog.getByRole('alert')).toContainText('不一致')
  await dialog.getByPlaceholder('再次输入新密码').fill(updated)
  await button(dialog, '确认修改').click()
  await expect(page.locator('.login')).toBeVisible()
  await login(page, account, password)
  await expect(page.locator('.login-form').getByRole('alert')).toContainText('账号或密码不正确')
  await login(page, account, updated)
  await expect(page.locator('.panorama')).toContainText('行屿试游')
})

test('跨标签页使用偏好，明确修改与清除后不再自动填入', async ({ page, context }) => {
  const { account, password } = await register(page)
  await trips(page)
  await page.getByLabel('目的地', { exact: true }).selectOption({ label: '成都' })
  await page.getByLabel('天数', { exact: true }).selectOption({ label: '3 天' })
  await page.getByLabel('补充偏好').fill('本次临时备注')
  const saved = page.waitForRequest((r) => r.url().endsWith('/trips/preferences') && r.method() === 'PUT')
  await button(page, '保存旅行偏好').click()
  expect((await saved).postDataJSON()).not.toHaveProperty('notes')
  await expect(page.locator('.memory')).toContainText('成都 · 3 天')
  // 使用独立标签页，避免把 sessionStorage 中的本地副本误判为服务端记忆。
  const fresh = await context.newPage()
  await fresh.goto('/#/login')
  await login(fresh, account, password)
  await fresh.getByLabel('输入消息').fill('帮我规划行程')
  await fresh.getByLabel('输入消息').press('Enter')
  await expect(fresh.locator('.route-book h2')).toContainText('成都 · 3 日行程')
  await trips(fresh)
  await expect(fresh.getByLabel('补充偏好')).toHaveValue('')
  await fresh.getByLabel('人数').fill('4')
  await button(fresh, '使用偏好').click()
  await expect(fresh.getByLabel('人数')).toHaveValue('2')
  await button(fresh, '清除偏好').click()
  await button(fresh, '确认清除').click()
  await expect(button(fresh, '保存旅行偏好')).toBeVisible()
  await fresh.locator('.new-chat').click()
  await fresh.getByLabel('输入消息').fill('帮我规划行程')
  await fresh.getByLabel('输入消息').press('Enter')
  await expect(fresh.locator('.turn .answer')).toContainText('想去哪座城市')
  await fresh.close()
})

test('收藏跨登录恢复、导出两页 PDF、移除后列表为空', async ({ page, context }) => {
  const { account, password } = await register(page)
  await trips(page)
  const first = await page.locator('.station b').first().innerText()
  await button(page, '收藏行程').click()
  await expect(button(page, '已收藏')).toBeVisible()
  const other = await context.newPage()
  await other.goto('/#/login')
  await login(other, account, password)
  await trips(other)
  await button(other, '我的收藏').click()
  await button(other, '查看行程').click()
  await expect(other.locator('.station b').first()).toHaveText(first)
  const downloaded = other.waitForEvent('download')
  await button(other, '导出 PDF').click()
  const file = await downloaded
  expect(file.suggestedFilename()).toMatch(/大理.*\.pdf$/)
  const bytes = await readFile(await file.path())
  const pdf = bytes.toString('latin1')
  expect(pdf.startsWith('%PDF-1.4')).toBeTruthy()
  expect(pdf.match(/\/Type \/Page\b/g)).toHaveLength(2)
  expect(pdf.match(/\/Subtype \/Image\b/g)).toHaveLength(2)
  const trailer = pdf.match(/startxref\n(\d+)\n%%EOF\s*$/)
  expect(trailer).toBeTruthy()
  expect(pdf.slice(Number(trailer[1]), Number(trailer[1]) + 4)).toBe('xref')
  await button(other, '返回收藏列表').click()
  await button(other, '移除收藏').click()
  await button(other, '确认移除').click()
  await expect(other.getByText('还没有收藏的行程')).toBeVisible()
  await other.close()
})
