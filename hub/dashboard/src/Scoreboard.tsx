import { useEffect, useState } from 'react'
import { getJSON } from './api'

type Result = {
  id: number
  at: string
  mode: 'none' | 'chat' | 'agentsync'
  scenario: number
  passed: boolean
  seconds: number
  cost: number
  agents: string
  note: string
}

const MODES = [
  { key: 'none', name: 'No sync', blurb: 'Each agent works alone' },
  { key: 'chat', name: 'Free chat', blurb: 'Agents message each other in plain words' },
  { key: 'agentsync', name: 'AgentSync', blurb: 'Shared versioned contract, oasdiff, generated types' },
] as const

const SCENARIOS = [
  { n: 1, name: 'Rename amount → amount_inr' },
  { n: 2, name: 'Add paging + Load more' },
  { n: 3, name: 'Frontend asks for category' },
]

const BAR = 24
const ROW = 54
const LABEL_W = 120
const CHART_W = 720
const PLOT_W = CHART_W - LABEL_W - 190 // room for the value label at the bar tip

/** Bar path: square at the baseline (x0), 4px rounded data-end. */
function barPath(x0: number, y: number, w: number, h: number) {
  const r = Math.min(4, w)
  if (w <= 0) return ''
  return `M${x0},${y} H${x0 + w - r} Q${x0 + w},${y} ${x0 + w},${y + r} V${y + h - r} Q${x0 + w},${y + h} ${x0 + w - r},${y + h} H${x0} Z`
}

function Chart({ results }: { results: Result[] }) {
  const [hover, setHover] = useState<string | null>(null)
  const rows = MODES.map((m) => {
    const runs = results.filter((r) => r.mode === m.key)
    const worked = runs.filter((r) => r.passed).length
    return { ...m, runs: runs.length, worked, share: runs.length ? worked / runs.length : 0 }
  })
  const height = rows.length * ROW + 28
  const x = (share: number) => LABEL_W + share * PLOT_W

  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${CHART_W} ${height}`} role="img" aria-label="Share of runs where the app still worked, by mode">
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <g key={t}>
            <line x1={x(t)} x2={x(t)} y1={6} y2={height - 22} className="grid" />
            <text x={x(t)} y={height - 6} className="tick" textAnchor="middle">
              {Math.round(t * 100)}%
            </text>
          </g>
        ))}
        {rows.map((r, i) => {
          const y = 14 + i * ROW + (ROW - BAR) / 2 - 8
          const w = r.share * PLOT_W
          const label = r.runs ? `${Math.round(r.share * 100)}%  ·  ${r.worked} of ${r.runs} runs` : 'not run yet'
          return (
            <g
              key={r.key}
              className={`bar-row ${hover === r.key ? 'hover' : ''}`}
              onPointerEnter={() => setHover(r.key)}
              onPointerLeave={() => setHover(null)}
              onFocus={() => setHover(r.key)}
              onBlur={() => setHover(null)}
              tabIndex={0}
            >
              <rect x={0} y={y - 14} width={CHART_W} height={BAR + 28} className="hit" />
              <text x={0} y={y + BAR / 2 + 5} className="row-label">
                {r.name}
              </text>
              <line x1={x(0)} x2={x(1)} y1={y + BAR / 2} y2={y + BAR / 2} className="track" />
              <path d={barPath(x(0), y, w, BAR)} className="bar" />
              <text x={x(r.share) + 8} y={y + BAR / 2 + 5} className="value">
                {label}
              </text>
            </g>
          )
        })}
        <line x1={x(0)} x2={x(0)} y1={6} y2={height - 22} className="baseline" />
      </svg>
      {hover && (
        <div className="chart-tip" role="status">
          {(() => {
            const m = MODES.find((mm) => mm.key === hover)!
            const runs = results.filter((r) => r.mode === hover)
            return (
              <>
                <b>{m.name}</b> <span className="muted">{m.blurb}</span>
                <ul>
                  {SCENARIOS.map((s) => {
                    const mine = runs.filter((r) => r.scenario === s.n)
                    const ok = mine.filter((r) => r.passed).length
                    return (
                      <li key={s.n}>
                        <strong>{mine.length ? `${ok} of ${mine.length}` : '–'}</strong> {s.name}
                      </li>
                    )
                  })}
                </ul>
              </>
            )
          })()}
        </div>
      )}
    </figure>
  )
}

function Cell({ runs }: { runs: Result[] }) {
  if (!runs.length) return <td className="cell empty">not run</td>
  const ok = runs.filter((r) => r.passed).length
  const all = ok === runs.length
  const none = ok === 0
  const avg = Math.round(runs.reduce((s, r) => s + r.seconds, 0) / runs.length)
  const costs = runs.filter((r) => r.cost > 0)
  const cost = costs.length ? costs.reduce((s, r) => s + r.cost, 0) / costs.length : null
  return (
    <td className="cell">
      <span className={`status ${all ? 'good' : none ? 'critical' : 'mixed'}`}>
        <span className="icon" aria-hidden="true">
          {all ? '✓' : none ? '✗' : '±'}
        </span>
        {all ? 'App works' : none ? 'App broken' : `${ok} of ${runs.length} worked`}
      </span>
      <span className="cell-meta">
        {runs.length > 1 ? `${runs.length} runs · ` : ''}
        {avg}s{cost !== null ? ` · $${cost.toFixed(2)}` : ''}
      </span>
    </td>
  )
}

export function Scoreboard() {
  const [results, setResults] = useState<Result[]>([])

  useEffect(() => {
    let alive = true
    const tick = () =>
      getJSON<Result[]>('/api/results')
        .then((r) => alive && setResults(r))
        .catch(() => {})
    tick()
    const id = setInterval(tick, 2000)
    return () => {
      alive = false
      clearInterval(id)
    }
  }, [])

  return (
    <section className="scoreboard detail" data-testid="scoreboard">
      <header className="detail-head">
        <div>
          <h1>Does the app still work after the change?</h1>
          <p className="why">
            The same 3 changes, made by the agents three ways. After each one, a browser test clicks through the
            app against the real backend.
          </p>
        </div>
      </header>

      <h3>Share of runs where the app still worked</h3>
      <Chart results={results} />

      <h3>By scenario</h3>
      <table className="matrix">
        <thead>
          <tr>
            <th>Scenario</th>
            {MODES.map((m) => (
              <th key={m.key}>{m.name}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {SCENARIOS.map((s) => (
            <tr key={s.n}>
              <th scope="row">
                {s.n}. {s.name}
              </th>
              {MODES.map((m) => (
                <Cell key={m.key} runs={results.filter((r) => r.mode === m.key && r.scenario === s.n)} />
              ))}
            </tr>
          ))}
        </tbody>
      </table>

      <h3>Every run</h3>
      <table className="runs">
        <thead>
          <tr>
            <th>When</th>
            <th>Mode</th>
            <th>Scenario</th>
            <th>Result</th>
            <th className="num">Time</th>
            <th className="num">Cost</th>
            <th>Note</th>
          </tr>
        </thead>
        <tbody>
          {[...results].reverse().map((r) => (
            <tr key={r.id}>
              <td>{new Date(r.at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}</td>
              <td>{MODES.find((m) => m.key === r.mode)?.name ?? r.mode}</td>
              <td>{r.scenario}</td>
              <td>
                <span className={`status ${r.passed ? 'good' : 'critical'}`}>
                  <span className="icon" aria-hidden="true">
                    {r.passed ? '✓' : '✗'}
                  </span>
                  {r.passed ? 'works' : 'broken'}
                </span>
              </td>
              <td className="num">{r.seconds}s</td>
              <td className="num">{r.cost ? `$${r.cost.toFixed(2)}` : '–'}</td>
              <td className="muted">{[r.agents !== 'settled' ? `agents: ${r.agents}` : '', r.note].filter(Boolean).join('; ')}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">
        Fill it with <code>.venv/bin/python scripts/scoreboard.py</code> while <code>./dev.sh</code> runs.
      </p>
    </section>
  )
}
