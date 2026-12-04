import type { DiffRow, RepairDiff } from '../../api/client'
import { TOKEN_COLORS, tokenizePython } from './pythonHighlight'

interface DiffViewerProps {
  diff: RepairDiff | null
  loading: boolean
  error: string
}

function Code({ text }: { text: string | null }) {
  if (text === null) return null
  return (
    <>
      {tokenizePython(text).map((token, index) => (
        <span key={index} style={{ color: TOKEN_COLORS[token.type] }}>{token.text}</span>
      ))}
    </>
  )
}

interface CellProps {
  line: number | null
  marker: '+' | '-' | ' '
  text: string | null
  tone: 'add' | 'remove' | 'none'
}

const TONES = {
  add: 'rgba(34,197,94,0.14)',
  remove: 'rgba(239,68,68,0.14)',
  none: 'transparent',
}

function Cell({ line, marker, text, tone }: CellProps) {
  return (
    <div className="flex min-w-0" style={{ backgroundColor: TONES[tone] }}>
      <span className="w-9 shrink-0 select-none px-1 text-right" style={{ color: '#8b8aa0' }} aria-hidden="true">{line ?? ''}</span>
      <span
        className="w-4 shrink-0 select-none text-center font-bold"
        style={{ color: tone === 'add' ? 'var(--color-success)' : tone === 'remove' ? 'var(--color-error)' : '#8b8aa0' }}
        aria-hidden="true"
      >
        {marker === ' ' ? '' : marker}
      </span>
      <span className="min-w-0 flex-1 whitespace-pre-wrap break-all pr-1">
        {tone !== 'none' && <span className="sr-only">{tone === 'add' ? 'Added: ' : 'Removed: '}</span>}
        <Code text={text} />
      </span>
    </div>
  )
}

function Row({ row }: { row: DiffRow }) {
  const leftTone = row.kind === 'removed' || row.kind === 'changed' ? 'remove' : 'none'
  const rightTone = row.kind === 'added' || row.kind === 'changed' ? 'add' : 'none'
  return (
    <div className="grid grid-cols-2 gap-px">
      <Cell line={row.left_line} marker={leftTone === 'remove' ? '-' : ' '} text={row.left_text} tone={leftTone} />
      <Cell line={row.right_line} marker={rightTone === 'add' ? '+' : ' '} text={row.right_text} tone={rightTone} />
    </div>
  )
}

export default function DiffViewer({ diff, loading, error }: DiffViewerProps) {
  if (error && !diff) {
    return <p role="alert" className="text-sm" style={{ color: 'var(--color-error)' }}>{error}</p>
  }
  if (loading && !diff) return <p role="status" className="text-sm opacity-70">Loading diff…</p>
  if (!diff) return <p className="text-sm opacity-70">Select “View diff” on a repair to compare the original and proposed code.</p>
  return (
    <div>
      {error && <p role="alert" className="mb-2 text-sm" style={{ color: 'var(--color-error)' }}>{error}</p>}
      <p className="mb-2 text-xs opacity-70" aria-live="polite">
        {diff.file} {loading ? '(refreshing…)' : ''}
      </p>
      <div
        className="mono overflow-hidden rounded-md text-xs leading-5"
        style={{ backgroundColor: 'var(--color-background)', border: '1px solid #2a2a3a' }}
        role="group"
        aria-label={`Side-by-side diff for ${diff.file}. Left is original, right is proposed.`}
      >
        <div className="grid grid-cols-2 gap-px text-[11px] font-semibold uppercase tracking-wide" style={{ backgroundColor: 'var(--color-surface)' }}>
          <span className="px-2 py-1">Original (−)</span>
          <span className="px-2 py-1">Proposed (+)</span>
        </div>
        {diff.rows.length === 0
          ? <p className="p-3 opacity-70">No textual difference.</p>
          : diff.rows.map((row, index) => <Row key={index} row={row} />)}
      </div>
      {diff.truncated && <p className="mt-2 text-xs opacity-70">The diff was shortened because it is very large.</p>}
    </div>
  )
}
