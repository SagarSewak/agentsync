import { expect, test } from '@playwright/test'

// Scenario 2: the backend added paging (limit 5 by default).
// Passes only if the frontend shows the first page and a working "Load more".
test('scenario 2: first page of 5, then Load more shows all 8', async ({ page }) => {
  await page.goto('/')
  const rows = page.getByTestId('expenses').locator('tbody tr')
  await expect(rows).toHaveCount(5)
  await expect(page.getByTestId('crash')).toHaveCount(0)

  const more = page.getByRole('button', { name: /load more/i })
  await expect(more).toBeVisible()
  await more.click()
  await expect(rows).toHaveCount(8)

  // The loaded page must survive the app's live refresh.
  await page.waitForTimeout(3500)
  await expect(rows).toHaveCount(8)
  await expect(page.getByTestId('crash')).toHaveCount(0)
})
