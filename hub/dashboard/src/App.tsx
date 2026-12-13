import { useEffect, useState } from 'react'
import { getJSON, timeAgo, type Change, type Contract, type ContractSummary } from './api'
import { Approvals } from './Approvals'
import { Feed, type Preset } from './Feed'
import { JsonDiff } from './JsonDiff'
import { Scoreboard } from './Scoreboard'

const POLL_MS = 1500

// One-click tasks for the live demo, so nobody has to type on stage.
const PRESETS: Preset[] = [
  {
    agent: 'backend',
    label: 'Scenario 1: rename amount',
    text: 'Rename the expense field amount to amount_inr so the currency is explicit.',
  },
  {
    agent: 'backend',
    label: 'Scenario 2: add paging',
    text: 'Add paging to GET /expenses: optional limit (default 5) and offset query parameters, so the frontend can load expenses a page at a time with a "Load more" button.',
  },
  {
    agent: 'frontend',
    label: 'Scenario 3: ask for category',
    text: 'Show a category for each expense (Food, Travel, Bills or Other): a Category column in the table and a dropdown labelled Category in the add form.',
  },
]

function usePoll<T>(path: string, initial: T): T {
  const [data, setData] = useState<T>(initial)
  useEffect(() => {
    let alive = true
    const tick = () =>
      getJSON<T>(path)
        .then((d) => alive && setData(d))
        .catch(() => {})
    tick()
    const id = setInterval(tick, POLL_MS)
    return () => {
      alive = false
      clearInterval(id)
    }
  }, [path])
  return data
}

function Badge({ breaking, first }: { breaking: boolean; first?: boolean }) {
  if (first) return <span className="badge neutral">baseline</span>
  return breaking ? <span className="badge red">breaking</span> : <span className="badge green">safe</span>
}

function Timeline({
  versions,
  selected,
  onSelect,
}: {
  versions: ContractSummary[]
  selected: number | null
  onSelect: (v: number) => void
}) {
  return (
    <nav className="timeline" aria-label="Contract versions">
      <h2>Contract versions</h2>
      <ol>
        {versions.map((v) => (
          <li key={v.version}>
            <button
              className={`version ${v.version === selected ? 'selected' : ''} ${
                v.version === 1 ? 'first' : v.breaking ? 'is-breaking' : 'is-safe'
              }`}
              onClick={() => onSelect(v.version)}
              data-testid={`version-${v.version}`}
            >
              <span className="dot" />
              <span className="vname">v{v.version}</span>
              <Badge breaking={v.breaking} first={v.version === 1} />
              <span className="reason">{v.reason}</span>
              <span className="meta">
                {v.author} · {timeAgo(v.created_at)}
              </span>
            </button>
          </li>
        ))}
      </ol>
    </nav>
  )
}

const LEVEL = { 3: ['red', 'Breaking'], 2: ['amber', 'Warning'], 1: ['green', 'Safe'] } as const

function ChangeList({ changes }: { changes: Change[] }) {
  const sorted = [...changes].sort((a, b) => b.level - a.level)
  return (
    <ul className="changes">
      {sorted.map((c, i) => {
        const [color, label] = LEVEL[(c.level as 1 | 2 | 3) ?? 1] ?? LEVEL[1]
        return (
          <li key={i} className={color}>
            <span className={`badge ${color}`}>{label}</span>
            {c.operation && (
              <code className="endpoint">
                {c.operation} {c.path}
              </code>
            )}
            <span className="text">
              {c.text.split('`').map((part, j) => (j % 2 ? <code key={j}>{part}</code> : part))}
            </span>
          </li>
        )
      })}
    </ul>
  )
}

function VersionDetail({ version }: { version: number }) {
  const [current, setCurrent] = useState<Contract | null>(null)
  const [previous, setPrevious] = useState<Contract | null>(null)

  useEffect(() => {
    let alive = true
    setCurrent(null)
    setPrevious(null)
    getJSON<Contract>(`/api/contracts/${version}`).then((c) => alive && setCurrent(c))
    if (version > 1) getJSON<Contract>(`/api/contracts/${version - 1}`).then((c) => alive && setPrevious(c))
    return () => {
      alive = false
    }
  }, [version])

  if (!current) return <section className="detail" />
  return (
    <section className="detail" data-testid="detail">
      <header className={`detail-head ${version === 1 ? '' : current.breaking ? 'red' : 'green'}`}>
        <div>
          <h1>
            {version === 1 ? 'v1' : `v${version - 1} → v${version}`}{' '}
            <Badge breaking={current.breaking} first={version === 1} />
          </h1>
          <p className="why">{current.reason}</p>
        </div>
        <p className="meta">
          by {current.author} · {timeAgo(current.created_at)}
        </p>
      </header>

      {version === 1 ? (
        <p className="muted">The first agreed contract. Later versions are compared with the one before.</p>
      ) : (
        <>
          <h3>
            What changed <span className="count">{current.changes.length}</span>
          </h3>
          <ChangeList changes={current.changes} />
          <h3>Contract diff</h3>
          {previous ? <JsonDiff before={previous.spec} after={current.spec} /> : null}
        </>
      )}
    </section>
  )
}

const MODE_NAMES: Record<string, string> = { agentsync: 'AgentSync', chat: 'Free chat', none: 'No sync' }

export default function App() {
  const versions = usePoll<ContractSummary[]>('/api/contracts', [])
  const mode = usePoll<{ mode: string }>('/api/mode', { mode: 'agentsync' }).mode
  const [tab, setTab] = useState<'contracts' | 'scoreboard'>(() =>
    location.hash === '#scoreboard' ? 'scoreboard' : 'contracts',
  )
  useEffect(() => {
    history.replaceState(null, '', tab === 'scoreboard' ? '#scoreboard' : '#')
  }, [tab])
  const [selected, setSelected] = useState<number | null>(null)
  const [seenLatest, setSeenLatest] = useState<number | null>(null)
  const latest = versions[0]?.version ?? null

  // Jump to a new version as soon as it lands, so the audience sees it live.
  useEffect(() => {
    if (latest !== null && latest !== seenLatest) {
      setSelected(latest)
      setSeenLatest(latest)
    }
  }, [latest, seenLatest])

  return (
    <div className="shell">
      <div className="topbar">
        <span className="brand">AgentSync</span>
        <span className="pill">{latest ? `Contract v${latest}` : 'Hub offline'}</span>
        {mode !== 'agentsync' && <span className="pill mode">Mode: {MODE_NAMES[mode] ?? mode}</span>}
        <nav className="tabs">
          <button className={tab === 'contracts' ? 'on' : ''} onClick={() => setTab('contracts')}>
            Contracts
          </button>
          <button className={tab === 'scoreboard' ? 'on' : ''} onClick={() => setTab('scoreboard')}>
            Scoreboard
          </button>
        </nav>
        <span className={`live ${latest ? 'on' : ''}`}>live</span>
      </div>
      {tab === 'contracts' ? (
        <div className="columns">
          <Timeline versions={versions} selected={selected} onSelect={setSelected} />
          {selected !== null ? <VersionDetail key={selected} version={selected} /> : <section className="detail" />}
          <Feed presets={PRESETS} />
        </div>
      ) : (
        <div className="columns wide">
          <Scoreboard />
          <Feed presets={[]} />
        </div>
      )}
      <Approvals />
    </div>
  )
}
