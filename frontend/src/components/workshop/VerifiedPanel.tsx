import { useEffect, useState } from 'react'
import { errorMessage, getComparisonWithProgress, getWorkspaceReport } from '../../api/client'
import type { Finding, ProgressComparisonResult, ResurrectionProgress, VerifiedReport } from '../../api/client'
import ErrorState from '../ui/ErrorState'

interface VerifiedPanelProps {
  /** Original project id (the workspace project). */
  originalId: string
  /** Recovered version id returned by reanalysis. */
  recoveredId: string
}

const PAGE = 10
const boxStyle = { backgroundColor: 'rgba(0,0,0,0.2)', border: '1px solid #2a2a3a' }

function fmt(value: number | boolean | null | undefined): string {
  return value === null || value === undefined ? 'Unavailable' : String(value)
}

function fmtDelta(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'Unavailable'
  if (typeof value !== 'number') return 'Unavailable'
  return value > 0 ? `+${value}` : String(value)
}

function findingText(finding: Finding): string {
  const where = finding.file ? `${finding.file}${finding.line ? `:${finding.line}` : ''}` : 'repository'
  return `${finding.rule_id ?? finding.category} · ${where} · ${finding.explanation}`
}

function FindingGroup({ title, items }: { title: string; items: string[] }) {
  const [open, setOpen] = useState(false)
  const [shown, setShown] = useState(PAGE)
  const panelId = `finding-group-${title.replace(/\W+/g, '-').toLowerCase()}`
  return (
    <div className="min-w-0 rounded-md p-3" style={boxStyle}>
      <h4 className="text-sm font-medium">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => setOpen(value => !value)}
          disabled={items.length === 0}
          className="text-left disabled:cursor-default"
        >
          {title}: {items.length}
        </button>
      </h4>
      {open && items.length > 0 && (
        <div id={panelId}>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-xs opacity-90">
            {items.slice(0, shown).map((text, index) => <li key={`${index}-${text}`} className="break-words">{text}</li>)}
          </ul>
          {items.length > shown && (
            <button type="button" onClick={() => setShown(value => value + PAGE)} className="mt-2 text-xs underline" style={{ color: 'var(--color-accent)' }}>
              Show more ({items.length - shown} remaining)
            </button>
          )}
        </div>
      )}
    </div>
  )
}

function ProgressBlock({ progress }: { progress: ResurrectionProgress | null | undefined }) {
  const heading = progress?.label ?? 'Resurrection Progress (findings addressed)'
  const note = progress?.note ?? 'Counts addressed findings. This is not the Health Score.'
  return (
    <section aria-labelledby="progress-heading" className="rounded-md p-3" style={boxStyle}>
      <h3 id="progress-heading" className="text-sm font-semibold">{heading}</h3>
      <p className="text-xs opacity-70">{note}</p>
      {!progress ? (
        <p className="mt-2 text-sm">Progress is unavailable.</p>
      ) : progress.status === 'measured' ? (
        <>
          <p className="mt-2 text-lg font-bold">{fmt(progress.percent)}%</p>
          <p className="text-xs opacity-80">
            Resolved {fmt(progress.resolved)} · Persistent {fmt(progress.persistent)} · New {fmt(progress.new_findings)} · Net change {fmtDelta(progress.net_findings_delta)}
          </p>
        </>
      ) : (
        <p className="mt-2 text-sm">Not applicable{progress.reason ? `: ${progress.reason}` : '.'}</p>
      )}
      {!!progress?.non_comparable_rules?.length && (
        <div className="mt-2 text-xs opacity-80">
          <p>Rules not comparable between analysis versions:</p>
          <ul className="list-disc pl-5">
            {progress.non_comparable_rules.map(rule => <li key={rule} className="break-words">{rule}</li>)}
          </ul>
        </div>
      )}
    </section>
  )
}

function ReportList({ title, items }: { title: string; items: string[] }) {
  return (
    <section aria-label={title} className="min-w-0 rounded-md p-3" style={boxStyle}>
      <h3 className="text-sm font-semibold">{title}</h3>
      <ul className="mt-1 list-disc space-y-1 pl-5 text-xs opacity-90">
        {items.map(item => <li key={item}>{item}</li>)}
      </ul>
    </section>
  )
}

export default function VerifiedPanel({ originalId, recoveredId }: VerifiedPanelProps) {
  const [comparison, setComparison] = useState<ProgressComparisonResult | null>(null)
  const [report, setReport] = useState<VerifiedReport | null>(null)
  const [loading, setLoading] = useState(true)
  const [comparisonError, setComparisonError] = useState('')
  const [reportError, setReportError] = useState('')

  useEffect(() => {
    let cancelled = false
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading flag set before the async fetch
    setLoading(true)
    void Promise.allSettled([getComparisonWithProgress(originalId, recoveredId), getWorkspaceReport(originalId, recoveredId)]).then(([cmp, rep]) => {
      if (cancelled) return
      if (cmp.status === 'fulfilled') { setComparison(cmp.value); setComparisonError('') } else setComparisonError(errorMessage(cmp.reason))
      if (rep.status === 'fulfilled') { setReport(rep.value); setReportError('') } else setReportError(errorMessage(rep.reason))
      setLoading(false)
    })
    return () => { cancelled = true }
  }, [originalId, recoveredId])

  const cmp = comparison?.comparison
  const score = cmp?.available ? cmp.score : undefined
  const original = report?.health_score.original ?? score?.before
  const recovered = report?.health_score.recovered ?? score?.after
  const delta = report ? report.health_score.delta : score?.delta
  const findings = cmp?.available ? cmp.findings : undefined
  const files = cmp?.available ? cmp.files : undefined
  const progress = report?.resurrection_progress ?? comparison?.resurrection_progress

  return (
    <section aria-label="Verified resurrection results" className="min-w-0 space-y-4 rounded-lg p-4" style={{ backgroundColor: 'var(--color-surface)', border: '1px solid #2a2a3a' }}>
      <header>
        <h2 className="text-sm font-semibold uppercase tracking-wide opacity-80">Verified results</h2>
        <p className="text-xs font-medium" style={{ color: 'var(--color-accent)' }}>Static verification, not runtime correctness</p>
      </header>
      <div role="status" aria-live="polite" className="text-sm opacity-70">{loading ? 'Loading verified results…' : ''}</div>
      {comparisonError && <ErrorState title="Could not load the comparison" message={comparisonError} showStartHelp={false} />}
      {reportError && <ErrorState title="Could not load the verification report" message={reportError} showStartHelp={false} />}

      {cmp && !cmp.available && <p className="text-sm">Comparison unavailable: {cmp.message}</p>}

      {(score || report) && (
        <section aria-labelledby="score-heading">
          <h3 id="score-heading" className="text-sm font-semibold">Health Score</h3>
          <dl className="mt-2 grid grid-cols-1 gap-2 text-sm sm:grid-cols-3">
            <div className="rounded-md p-3" style={boxStyle}><dt className="text-xs opacity-70">Original</dt><dd className="text-lg font-bold">{fmt(original)}</dd></div>
            <div className="rounded-md p-3" style={boxStyle}><dt className="text-xs opacity-70">Recovered</dt><dd className="text-lg font-bold">{fmt(recovered)}</dd></div>
            <div className="rounded-md p-3" style={boxStyle}><dt className="text-xs opacity-70">Delta</dt><dd className="text-lg font-bold">{fmtDelta(delta)}</dd></div>
          </dl>
          {score && !score.available && score.reason && <p className="mt-1 text-xs opacity-70">{score.reason}</p>}
        </section>
      )}

      {(progress || cmp) && <ProgressBlock progress={progress} />}

      {findings && (
        <section aria-labelledby="findings-heading" className="space-y-2">
          <h3 id="findings-heading" className="text-sm font-semibold">Findings</h3>
          {findings.available ? (
            <div className="grid min-w-0 gap-2 md:grid-cols-3">
              <FindingGroup title="Resolved" items={findings.resolved.map(item => findingText(item.finding))} />
              <FindingGroup title="Persistent" items={findings.persistent.map(item => findingText(item.after))} />
              <FindingGroup title="Newly introduced" items={findings.new.map(findingText)} />
            </div>
          ) : (
            <p className="text-sm">Findings unavailable{findings.reason ? `: ${findings.reason}` : '.'}</p>
          )}
          {findings.available && findings.unverifiable.length > 0 && (
            <p className="text-xs opacity-70">{findings.unverifiable.length} finding(s) could not be verified because a file could not be parsed.</p>
          )}
        </section>
      )}

      {files && (
        <section aria-labelledby="files-heading">
          <h3 id="files-heading" className="text-sm font-semibold">File-level changes</h3>
          {files.available ? (
            <>
              <p className="text-xs opacity-80">Changed {files.modified.length} · Added {files.added.length} · Removed {files.removed.length}</p>
              <FindingGroup title="Changed files" items={files.modified} />
              <FindingGroup title="Added files" items={files.added} />
              <FindingGroup title="Removed files" items={files.removed} />
            </>
          ) : (
            <p className="text-sm">File changes unavailable{files.reason ? `: ${files.reason}` : '.'}</p>
          )}
        </section>
      )}

      {report && (
        <div className="grid min-w-0 gap-2 md:grid-cols-2">
          <ReportList title="What was verified" items={report.what_was_verified} />
          <ReportList title="What was NOT verified" items={report.what_was_not_verified} />
        </div>
      )}
      {report?.repair_disclaimer && <p className="text-xs opacity-70">{report.repair_disclaimer}</p>}
      {report?.documentation_stub_statement && <p className="text-xs opacity-70">{report.documentation_stub_statement}</p>}
    </section>
  )
}
