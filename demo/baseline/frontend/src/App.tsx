import { useEffect, useState, type FormEvent } from 'react'
import { createExpense, listExpenses, type Expense } from './api/client'
import { CONTRACT_VERSION } from './api/contract-version'
import { formatRupees } from './format'

// Re-read the list every few seconds so a backend change shows up live.
const REFRESH_MS = 3000

export default function App() {
  const [expenses, setExpenses] = useState<Expense[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [title, setTitle] = useState('')
  const [amount, setAmount] = useState('')

  useEffect(() => {
    const load = () =>
      listExpenses()
        .then((list) => {
          setExpenses(list)
          setLoadError(null)
        })
        .catch((e: Error) => setLoadError(e.message))
    load()
    const id = setInterval(load, REFRESH_MS)
    return () => clearInterval(id)
  }, [])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (!title.trim() || !amount) return
    const created = await createExpense({ title: title.trim(), amount: Number(amount) })
    setExpenses((prev) => [...prev, created])
    setTitle('')
    setAmount('')
  }

  const total = expenses.reduce((sum, e) => sum + e.amount, 0)

  return (
    <main className="app">
      <header>
        <h1>Expenses</h1>
        <div className="total">
          <span>Total</span>
          <strong data-testid="total">{formatRupees(total)}</strong>
        </div>
      </header>

      {loadError && <p className="error">{loadError}</p>}

      <table className="expenses" data-testid="expenses">
        <thead>
          <tr>
            <th>Title</th>
            <th className="num">Amount</th>
          </tr>
        </thead>
        <tbody>
          {expenses.map((e) => (
            <tr key={e.id}>
              <td>{e.title}</td>
              <td className="num">{formatRupees(e.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <form className="add" onSubmit={onSubmit}>
        <input
          aria-label="Title"
          placeholder="What did you spend on?"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
        <input
          aria-label="Amount"
          placeholder="Amount (₹)"
          type="number"
          min="0"
          step="0.01"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
        />
        <button type="submit">Add expense</button>
      </form>

      <footer className="contract" data-testid="contract-version">
        Built against contract v{CONTRACT_VERSION}
      </footer>
    </main>
  )
}
