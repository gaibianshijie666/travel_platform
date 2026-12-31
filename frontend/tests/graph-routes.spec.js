import { test, expect } from '@playwright/test'
const imageTile = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
  'base64',
)
async function login(page, role = '游客') {
  await page.goto('/#/login')
  await page.locator('.identities').getByText(role, { exact: true }).click()
  await expect(page.locator('.panorama')).toBeVisible()
}

test('图谱跨两步溯源，切换目的地与窄屏浏览', async ({ page }) => {
  await login(page)
  await page.getByLabel('输入消息').fill('武侯祠附近有哪些适合吃小吃的地方？')
  await page.getByLabel('输入消息').press('Enter')
  await page.getByText('探索武侯祠的地点关系').click()
  await expect(page.locator('.graph-page aside')).toContainText('锦里古街')
  await expect(page.locator('.graph-page details').first()).toContainText('直线')
  await page.getByLabel('图谱兴趣').selectOption('')
  await expect(page.locator('.branch')).toHaveCount(4)
  await page.locator('.branch').last().click()
  await expect(page.locator('.graph-page details')).toHaveCount(3)
  if (process.env.TRAVEL_PLUS_SCREEN) await page.screenshot({ path: '../.local/plus-graph.png' })
  await page.setViewportSize({ width: 375, height: 812 })
  await page.getByLabel('图谱城市').selectOption('大理')
  await expect(page.locator('.root')).toContainText('大理古城南门')
  await page.getByRole('button', { name: '设为起点 →' }).click()
  await expect(page.locator('.root')).not.toContainText('大理古城南门')
  expect(await page.locator('.main').evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
})

test('驾车路线按需获取，切换日期清除旧线，失败保留示意', async ({ page }) => {
  if (!process.env.TRAVEL_LIVE_MAP)
    await page.route('https://tile.openstreetmap.org/**', (route) =>
      route.fulfill({ contentType: 'image/png', body: imageTile }),
    )
  await login(page)
  await page.locator('nav').getByText('行程规划').click()
  const toggle = page.getByRole('button', { name: '查询驾车路线' })
  if (!process.env.TRAVEL_REAL_ROAD)
    await page.route('**/api/routes/driving', (r) =>
      r.fulfill({
        json: {
          km: 3.4,
          minutes: 18,
          legs: [{ km: 3.4, minutes: 18 }],
          max_walk_m: 0,
          line: [
            [25.69, 100.161],
            [25.695, 100.163],
            [25.7, 100.165],
          ],
        },
      }),
    )
  await toggle.click()
  await expect(page.locator('.driving')).toContainText('不含实时路况', { timeout: 15000 })
  await page.locator('.sheet').evaluate((el) => el.scrollIntoView({ block: 'center' }))
  if (process.env.TRAVEL_PLUS_SCREEN) {
    await page.waitForTimeout(1200)
    await page.screenshot({ path: '../.local/plus-road.png' })
  }
  await page.getByRole('button', { name: /第 2 天/ }).click()
  await expect(toggle).toBeVisible()
  await page.route('**/api/routes/driving', (r) =>
    r.fulfill({ status: 503, json: { detail: '路线服务不可用' } }),
  )
  await toggle.click()
  await expect(page.locator('.driving')).toContainText('保留直线示意')
  await expect(page.locator('.waypoint').first()).toBeVisible()
})

test('文字 PDF 上传、发布并回看页码', async ({ page, context }) => {
  const source = await context.newPage()
  await source.setContent('<p>MoonlitBay</p><div style="break-before:page">HarborWalk</div>')
  const pdf = await source.pdf()
  await source.close()
  await login(page, '管理员')
  await page.locator('nav').getByText('知识库').click()
  await page.getByRole('button', { name: '上传文档' }).click()
  await page
    .locator('input[type=file]')
    .setInputFiles({ name: '海湾游览.pdf', mimeType: 'application/pdf', buffer: pdf })
  await page.getByPlaceholder('例如 酒店服务手册').fill('合成资料')
  await page.getByText('校验并发布').click()
  await page.getByText('海湾游览', { exact: true }).first().click()
  await expect(page.locator('.el-drawer:visible')).toContainText('PDF 第 2 页')
  await expect(page.locator('.el-drawer:visible')).toContainText('HarborWalk')
})
