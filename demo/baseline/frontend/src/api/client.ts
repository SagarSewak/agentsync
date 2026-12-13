// Thin typed client. Every type here comes from the generated contract
// (src/api/schema.d.ts), so a contract change shows up as a tsc error.
import type { components } from './schema'

export type Expense = components['schemas']['Expense']
export type ExpenseCreate = components['schemas']['ExpenseCreate']

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!res.ok) throw new Error(`${init?.method ?? 'GET'} ${path} failed: ${res.status}`)
  return res.json() as Promise<T>
}

export function listExpenses(): Promise<Expense[]> {
  return request<Expense[]>('/expenses')
}

export function createExpense(body: ExpenseCreate): Promise<Expense> {
  return request<Expense>('/expenses', { method: 'POST', body: JSON.stringify(body) })
}
