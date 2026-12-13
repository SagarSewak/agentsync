const inr = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' })

export function formatRupees(value: number): string {
  if (typeof value !== 'number' || Number.isNaN(value)) {
    throw new TypeError(`Expected an amount in rupees, got ${String(value)}`)
  }
  return inr.format(value)
}
