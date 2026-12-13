import { useEffect, useRef, useState, type FormEvent } from 'react'
import { getJSON, postJSON } from './api'

export type Message = {
  id: number
  ts: string
  sender: string
  kind: string
  text: string
  data: Record<string, unknown>
}

type AgentRow = { name: string; state: string; detail: string; version: number | null; updated_at: string }

export type Preset = { agent: 'backend' | 'frontend'; label: string; text: string }

const WHO: Record<string, string> = {
  backend: 'Backend agent',
  frontend: 'Frontend agent',
  hub: 'Hub',
  'human:backend': 'Backend developer',
  'human:frontend': 'Frontend developer',
}

function side(sender: string): 'left' | 'right' | 'center' {
  if (sender === 'hub') return 'center'
  return sender.endsWith('frontend') ? 'right' : 'left'
}

function render(text: string) {
  return text.split('`').map((part, i) => (i % 2 ? <code key={i}>{part}</code> : part))
}

function MessageRow({ m }: { m: Message }) {
  const s = side(m.sender)
  const time = new Date(m.ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })

  if (m.sender === 'hub') {
    const tone = ['stale', 'rejected', 'approval'].includes(m.kind) ? 'amber' : m.data.breaking ? 'red' : 'green'
    return (
      <li className={`msg center ${tone}`} data-kind={m.kind}>
        <span className="hub-note">{render(m.text)}</span>
      </li>
    )
  }
  if (m.kind === 'action') {
    return (
      <li className={`msg ${s} action`}>
        <span className="action-line">{render(m.text)}</span>
      </li>
    )
  }
  const tone =
    m.kind === 'done'
      ? 'done'
      : m.kind === 'error'
        ? 'error'
        : m.kind === 'check'
          ? m.data.breaking || m.data.ok === false
            ? 'check-bad'
            : 'check-good'
          : ''
  return (
    <li className={`msg ${s} ${m.sender.startsWith('human') ? 'human' : m.sender} ${tone}`} data-kind={m.kind}>
      <span className="who">
        {WHO[m.sender] ?? m.sender} <span className="time">{time}</span>
      </span>
      <span className="bubble">{render(m.text)}</span>
    </li>
  )
}

function AgentChip({ name, row }: { name: string; row?: AgentRow }) {
  const fresh = row && Date.now() - new Date(row.updated_at).getTime() < 15000
  const state = !row || !fresh ? 'offline' : row.state
  return (
    <div className={`agent-chip ${state}`} data-testid={`agent-${name}`}>
      <span className="led" />
      <b>{WHO[name]}</b>
      <span>{state === 'offline' ? 'offline' : row?.detail || state}</span>
    </div>
  )
}

export function Feed({ presets }: { presets: Preset[] }) {
  const [messages, setMessages] = useState<Message[]>([])
  const [agents, setAgents] = useState<AgentRow[]>([])
  const [agent, setAgent] = useState<'backend' | 'frontend'>('backend')
  const [text, setText] = useState('')
  const lastId = useRef(0)
  const listRef = useRef<HTMLOListElement>(null)

  useEffect(() => {
    let alive = true
    const tick = async () => {
      try {
        const fresh = await getJSON<Message[]>(`/api/messages?after=${lastId.current}`)
        // The hub was reset: start the feed over.
        if (fresh.length === 0 && lastId.current > 0) {
          const all = await getJSON<Message[]>('/api/messages?after=0')
          if (all.length === 0 || all[all.length - 1].id < lastId.current) {
            lastId.current = 0
            if (alive) setMessages(all.filter((m) => m.kind !== 'usage'))
            if (all.length) lastId.current = all[all.length - 1].id
          }
        }
        if (fresh.length && alive) {
          lastId.current = fresh[fresh.length - 1].id
          setMessages((prev) => [...prev, ...fresh.filter((m) => m.kind !== 'usage')])
        }
        const rows = await getJSON<AgentRow[]>('/api/agents')
        if (alive) setAgents(rows)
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

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: 'smooth' })
  }, [messages.length])

  async function send(target: 'backend' | 'frontend', body: string) {
    if (!body.trim()) return
    await postJSON('/api/tasks', { agent: target, text: body.trim() })
    setText('')
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    send(agent, text)
  }

  const byName = Object.fromEntries(agents.map((a) => [a.name, a]))

  return (
    <aside className="feed" aria-label="Agent chat">
      <h2>Agent chat</h2>
      <div className="agents">
        <AgentChip name="backend" row={byName.backend} />
        <AgentChip name="frontend" row={byName.frontend} />
      </div>
      <ol className="messages" ref={listRef} data-testid="feed">
        {messages.length === 0 && <li className="empty">No messages yet. Give an agent a task below.</li>}
        {messages.map((m) => (
          <MessageRow key={m.id} m={m} />
        ))}
      </ol>
      {presets.length > 0 && (
        <div className="presets">
          {presets.map((p) => (
            <button key={p.label} className="preset" onClick={() => send(p.agent, p.text)} title={p.text}>
              {p.label}
            </button>
          ))}
        </div>
      )}
      <form className="composer" onSubmit={onSubmit}>
        <select value={agent} onChange={(e) => setAgent(e.target.value as 'backend' | 'frontend')} aria-label="Agent">
          <option value="backend">To backend agent</option>
          <option value="frontend">To frontend agent</option>
        </select>
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Ask the agent to change something…"
          aria-label="Task"
        />
        <button type="submit">Send</button>
      </form>
    </aside>
  )
}
