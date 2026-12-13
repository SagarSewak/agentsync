import { useEffect, useState } from 'react'
import { getJSON, postJSON, type Change } from './api'

type Proposal = {
  id: number
  base_version: number
  author: string
  reason: string
  status: string
  breaking: boolean
  changes: Change[]
}

type Request = { id: number; author: string; text: string; why: string; status: string }

type Pending = { kind: 'proposal'; item: Proposal } | { kind: 'request'; item: Request }

function code(text: string) {
  return text.split('`').map((part, i) => (i % 2 ? <code key={i}>{part}</code> : part))
}

/** The pop-up the backend developer answers: breaking proposals and frontend requests. */
export function Approvals() {
  const [pending, setPending] = useState<Pending | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let alive = true
    const tick = async () => {
      try {
        const [proposals, requests] = await Promise.all([
          getJSON<Proposal[]>('/api/proposals?status=pending'),
          getJSON<Request[]>('/api/requests?status=pending'),
        ])
        if (!alive) return
        if (proposals.length) setPending({ kind: 'proposal', item: proposals[proposals.length - 1] })
        else if (requests.length) setPending({ kind: 'request', item: requests[0] })
        else setPending(null)
      } catch {
        /* hub restarting */
      }
    }
    tick()
    const id = setInterval(tick, 1000)
    return () => {
      alive = false
      clearInterval(id)
    }
  }, [])

  if (!pending) return null

  async function decide(decision: 'approve' | 'reject') {
    if (!pending) return
    setBusy(true)
    try {
      const base = pending.kind === 'proposal' ? '/api/proposals' : '/api/requests'
      await postJSON(`${base}/${pending.item.id}/${decision}`)
      setPending(null)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop">
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="approval-title" data-testid="approval">
        <p className="modal-for">For the backend developer</p>
        {pending.kind === 'proposal' ? (
          <>
            <h2 id="approval-title">
              <span className="badge red">breaking</span> Approve this contract change?
            </h2>
            <p className="modal-reason">
              The backend agent proposes v{pending.item.base_version + 1}: <b>{pending.item.reason}</b>
            </p>
            <ul className="changes compact">
              {pending.item.changes
                .filter((c) => c.level >= 2)
                .map((c, i) => (
                  <li key={i} className={c.level === 3 ? 'red' : 'amber'}>
                    <code className="endpoint">
                      {c.operation} {c.path}
                    </code>
                    <span className="text">{code(c.text)}</span>
                  </li>
                ))}
            </ul>
            <p className="modal-note">If you approve, the frontend agent will update the frontend to match.</p>
          </>
        ) : (
          <>
            <h2 id="approval-title">
              <span className="badge blue">request</span> The frontend asks for a change
            </h2>
            <p className="modal-reason">
              <b>{pending.item.text}</b>
            </p>
            {pending.item.why && <p className="modal-note">Why: {pending.item.why}</p>}
            <p className="modal-note">If you approve, your backend agent will add it to the API.</p>
          </>
        )}
        <div className="modal-actions">
          <button className="reject" disabled={busy} onClick={() => decide('reject')}>
            Reject
          </button>
          <button className="approve" disabled={busy} onClick={() => decide('approve')}>
            Approve
          </button>
        </div>
      </div>
    </div>
  )
}
