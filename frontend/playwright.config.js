import { defineConfig } from '@playwright/test'
const python =
  process.platform === 'win32' ? '..\\backend\\.venv\\Scripts\\python.exe' : '../backend/.venv/bin/python'
const baseURL = 'http://127.0.0.1:18839'
export default defineConfig({
  testDir: './tests',
  testMatch: '**/*.spec.js',
  reporter: 'list',
  workers: 1,
  timeout: 45000,
  use: {
    baseURL,
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
    viewport: { width: 1440, height: 930 },
    launchOptions: { executablePath: process.env.TRAVEL_CHROMIUM || undefined },
    screenshot: 'only-on-failure',
  },
  webServer: {
    command: python + ' ../backend/scripts/browser_fixture.py',
    url: baseURL + '/api/health',
    timeout: 60000,
    reuseExistingServer: false,
    stdout: 'ignore',
    stderr: 'pipe',
  },
})
