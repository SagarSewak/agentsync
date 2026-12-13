import { defineConfig, devices } from '@playwright/test'

// The tests drive the real app against the real backend, so ./dev.sh must be running.
export default defineConfig({
  testDir: './tests',
  timeout: 30_000,
  expect: { timeout: 8_000 },
  reporter: [['list']],
  workers: 1,
  use: {
    baseURL: process.env.APP_URL ?? 'http://localhost:5173',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
})
