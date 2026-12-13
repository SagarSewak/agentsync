import { expect, test } from '@playwright/test'

// Scenario 3: the frontend asked for a category; the backend added it.
// Passes only if the category is shown, can be picked, and is saved by the backend.
test('scenario 3: category column, dropdown, and it is stored by the backend', async ({ page }) => {
  await page.goto('/')
  const table = page.getByTestId('expenses')
  await expect(table.getByRole('columnheader', { name: /category/i })).toBeVisible()
  await expect(page.getByTestId('crash')).toHaveCount(0)

  const title = `Taxi ${Date.now() % 100000}`
  await page.getByLabel('Title').fill(title)
  await page.getByLabel('Amount').fill('275')
  await page.getByLabel('Category').selectOption({ label: 'Travel' })
  await page.getByRole('button', { name: 'Add expense' }).click()
  await expect(table.getByRole('row').filter({ hasText: title })).toContainText('Travel')

  // After a reload the row comes from the backend, so the category must have been saved there.
  await page.reload()
  const saved = page.getByTestId('expenses').getByRole('row').filter({ hasText: title })
  await expect(saved).toContainText('Travel')
  await expect(saved).toContainText('₹275.00')
})
