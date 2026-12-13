import { diffLines } from 'diff'
import { useMemo, useState } from 'react'

type Line = { kind: 'add' | 'del' | 'ctx'; text: string; oldNo?: number; newNo?: number }
type Row = Line | { kind: 'gap'; hidden: number; key: string }

const CONTEXT = 3

function buildLines(before: string, after: string): Line[] {
  const lines: Line[] = []
  let oldNo = 1
  let newNo = 1
  for (const part of diffLines(before, after)) {
    const texts = part.value.replace(/\n$/, '').split('\n')
    for (const text of texts) {
      if (part.added) lines.push({ kind: 'add', text, newNo: newNo++ })
      else if (part.removed) lines.push({ kind: 'del', text, oldNo: oldNo++ })
      else lines.push({ kind: 'ctx', text, oldNo: oldNo++, newNo: newNo++ })
    }
  }
  return lines
}

function collapse(lines: Line[]): Row[] {
  const near = new Array(lines.length).fill(false)
  lines.forEach((line, i) => {
    if (line.kind === 'ctx') return
    for (let j = Math.max(0, i - CONTEXT); j <= Math.min(lines.length - 1, i + CONTEXT); j++) near[j] = true
  })
  const rows: Row[] = []
  let hidden = 0
  lines.forEach((line, i) => {
    if (near[i]) {
      if (hidden) rows.push({ kind: 'gap', hidden, key: `gap-${i}` })
      hidden = 0
      rows.push(line)
    } else hidden++
  })
  if (hidden) rows.push({ kind: 'gap', hidden, key: 'gap-end' })
  return rows
}

/** A red and green line diff of two OpenAPI documents. */
export function JsonDiff({ before, after }: { before: unknown; after: unknown }) {
  const [expanded, setExpanded] = useState(false)
  const lines = useMemo(
    () => buildLines(JSON.stringify(before, null, 2), JSON.stringify(after, null, 2)),
    [before, after],
  )
  const rows: Row[] = expanded ? lines : collapse(lines)
  const added = lines.filter((l) => l.kind === 'add').length
  const removed = lines.filter((l) => l.kind === 'del').length

  return (
    <div className="json-diff">
      <div className="json-diff-head">
        <span>
          <b className="plus">+{added}</b> <b className="minus">−{removed}</b> lines in the contract
        </span>
        <button className="link" onClick={() => setExpanded(!expanded)}>
          {expanded ? 'Show only changes' : 'Show whole contract'}
        </button>
      </div>
      <table>
        <tbody>
          {rows.map((row, i) =>
            row.kind === 'gap' ? (
              <tr key={row.key} className="gap">
                <td colSpan={4}>⋯ {row.hidden} unchanged lines</td>
              </tr>
            ) : (
              <tr key={i} className={row.kind} data-kind={row.kind}>
                <td className="ln">{row.oldNo ?? ''}</td>
                <td className="ln">{row.newNo ?? ''}</td>
                <td className="sign">{row.kind === 'add' ? '+' : row.kind === 'del' ? '−' : ''}</td>
                <td className="code">{row.text}</td>
              </tr>
            ),
          )}
        </tbody>
      </table>
    </div>
  )
}
