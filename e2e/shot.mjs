// Usage: node shot.mjs <url> <out.png> [width] [height]
import { chromium } from '@playwright/test'
const [url, out, w = '1280', h = '800'] = process.argv.slice(2)
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: +w, height: +h } })
page.on('console', (m) => { if (m.type() === 'error') console.log('console:', m.text()) })
await page.goto(url, { waitUntil: 'networkidle' })
await page.waitForTimeout(800)
await page.screenshot({ path: out, fullPage: true })
await browser.close()
console.log('saved', out)
