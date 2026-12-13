import { expect, test } from '@playwright/test'

// Scenario 1: the backend renamed amount -> amount_inr.
// Passes only if the frontend still shows and adds amounts correctly.
test('scenario 1: amounts still show and can be added after the rename', async ({ page }) => {
  await page.goto('/')
  const table = page.getByTestId('expenses')
  await expect(table).toContainText('Groceries')
  await expect(table).toContainText('₹1,250.00')
  await expect(page.getByTestId('crash')).toHaveCount(0)

  const title = `Lunch ${Date.now() % 100000}`
  await page.getByLabel('Title').fill(title)
  await page.getByLabel('Amount').fill('150')
  await page.getByRole('button', { name: 'Add expense' }).click()
  const row = table.getByRole('row').filter({ hasText: title })
  await expect(row).toContainText('₹150.00')

  // Survive the next live refresh as well.
  await page.waitForTimeout(3500)
  await expect(page.getByTestId('crash')).toHaveCount(0)
  await expect(table).toContainText('₹1,250.00')
})
