import { test, expect } from '@playwright/test'

const button = (root, name) => root.getByRole('button', { name, exact: true })

test('绑定与找回表单校验及倒计时，短信通道全程替身', async ({ page }) => {
  const paths = []
  await page.route('**/api/sms/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    paths.push(path)
    if (path === '/api/sms/bind') return route.fulfill({ json: { phone: '' } })
    if (path.endsWith('/send')) return route.fulfill({ json: { message: '已由测试替身接收' } })
    if (path.endsWith('/confirm')) return route.fulfill({ json: { ok: true } })
    await route.abort()
  })
  await page.route('**/api/auth/mode', async (route) => {
    const response = await route.fetch()
    await route.fulfill({ response, json: { ...(await response.json()), sms_enabled: true } })
  })
  await page.goto('/#/login')
  const dialog = page.locator('.el-dialog:visible')
  await button(page, '忘记密码').click()
  await dialog.getByPlaceholder('请输入个人账号').fill('sms_test')
  await dialog.getByPlaceholder('11 位中国大陆手机号').fill('123')
  await button(dialog, '获取验证码').click()
  await expect(dialog.getByRole('alert')).toContainText('请输入 11 位')
  expect(paths).toEqual([])
  await dialog.getByPlaceholder('11 位中国大陆手机号').fill('13900000009')
  await button(dialog, '获取验证码').click()
  await expect(dialog.getByRole('button', { name: /秒后重试/ })).toBeDisabled()
  await dialog.getByPlaceholder('6 位验证码').fill('123456')
  await dialog.getByPlaceholder('至少 8 个字符').fill('mock-guest-1')
  await dialog.getByPlaceholder('再次输入新密码').fill('mock-guest-1')
  await button(dialog, '重置密码').click()
  await expect(dialog).toHaveCount(0)
  await button(page, '注册游客账号').click()
  await page.getByPlaceholder('输入旅行昵称').fill('验证测试')
  await page.locator('input[name=username]').fill('sms' + Date.now().toString(36))
  await page.locator('input[name=password]').fill('mock-guest-1')
  await page.getByPlaceholder('再次输入密码').fill('mock-guest-1')
  await button(page, '注册并登录').click()
  await button(page, '绑定手机').click()
  await dialog.getByPlaceholder('请输入当前密码').fill('mock-guest-1')
  await dialog.getByPlaceholder('11 位中国大陆手机号').fill('13900000009')
  await button(dialog, '获取验证码').click()
  await expect(dialog.getByRole('button', { name: /秒后重试/ })).toBeDisabled()
  await dialog.getByPlaceholder('6 位验证码').fill('123456')
  await button(dialog, '确认绑定').click()
  await expect(dialog).toHaveCount(0)
  expect(paths).toEqual([
    '/api/sms/reset/send',
    '/api/sms/reset/confirm',
    '/api/sms/bind',
    '/api/sms/bind/send',
    '/api/sms/bind/confirm',
  ])
})
