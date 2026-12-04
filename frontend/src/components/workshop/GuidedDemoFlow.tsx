import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  acceptRepair, analyseDemo, ApiError, downloadWorkspaceExport, downloadWorkspaceReport, errorMessage,
  generateRecoveryPlan, generateRepairs, getAnalysis, getArchitecture, getRepairDiff, listRepairs,
  reanalyzeWorkspace, regenerateStaleRepairs, startDemoWorkspace,
} from '../../api/client'
import type { AnalysisResult, ArchitectureResult, RecoveryPlan, Repair, RepairDiff } from '../../api/client'
import ErrorState from '../ui/ErrorState'
import ConfirmBehaviourImpactDialog from './ConfirmBehaviourImpactDialog'
import DiffViewer from './DiffViewer'
import { needsConfirmation } from './repairRules'
import RiskBadge from './RiskBadge'
import VerifiedPanel from './VerifiedPanel'

type StepStatus = 'pending' | 'running' | 'done' | 'error'

interface GuidedDemoFlowProps {
  /** Open the demo workspace in the regular Workshop view. */
  onOpenWorkshop?: (projectId: string) => void
}

const panelStyle = { backgroundColor: 'var(--color-surface)', border: '1px solid #2a2a3a' }
const primaryBtn = 'rounded-md px-3 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-40'
const outlineBtn = 'rounded-md px-3 py-2 text-sm disabled:cursor-not-allowed disabled:opacity-40'

const STEP_TITLES = [
  'Start demo workspace', 'Code Autopsy and Software Health Score', 'Software DNA', 'Resurrection Planner',
  'Generate deterministic repairs', 'Review repairs', 'Accept selected repairs', 'Reanalyse repaired repository',
  'Verified Resurrection results', 'Download recovered ZIP and report',
]
const STEP_TEXT = [
  'Creates (or reuses) your private copy of the demo repository.',
  'Static analysis of the demo repository: findings and the Software Health Score.',
  'Module and dependency structure derived from the imports in the code.',
  'Builds a recovery plan. Without a local AI model the plan is produced by deterministic rules.',
  'Proposes small, reviewable repairs using deterministic rules. No AI is used.',
  'Inspect the exact change a repair would make before accepting it.',
  'Accept low-risk repairs with no expected behaviour change in bulk. Anything else needs individual review.',
  'Re-runs the static analysis on the repaired workspace as a new version.',
  'Compares the original and the recovered analysis.',
  'Download the repaired repository and the resurrection report.',
]

const isBulkEligible = (r: Repair): boolean =>
  r.status === 'proposed' && r.risk === 'low' && r.behaviour_impact === 'none_expected' && !needsConfirmation(r)

function tally<T>(items: T[], key: (item: T) => string): [string, number][] {
  const counts = new Map<string, number>()
  for (const item of items) counts.set(key(item), (counts.get(key(item)) ?? 0) + 1)
  return [...counts.entries()].sort((a, b) => a[0].localeCompare(b[0]))
}

function CountList({ entries, empty }: { entries: [string, number][]; empty: string }) {
  if (entries.length === 0) return <p className="text-sm opacity-70">{empty}</p>
  return (
    <ul className="flex flex-wrap gap-2 text-sm">
      {entries.map(([label, count]) => (
        <li key={label} className="rounded px-2 py-1" style={{ border: '1px solid #3a3a52' }}>{label.replace(/_/g, ' ')}: <strong>{count}</strong></li>
      ))}
    </ul>
  )
}

function AnalysisSummary({ result }: { result: AnalysisResult }) {
  const { analysis } = result
  const components = Object.entries(analysis.score.components)
  return (
    <div className="space-y-2 text-sm">
      <p>
        <strong>{analysis.metrics.python_file_count}</strong> Python files, <strong>{analysis.metrics.lines_of_code}</strong> lines,{' '}
        <strong>{analysis.findings.length}</strong> findings. Health Score: <strong>{analysis.score.value}</strong>.
      </p>
      <p className="font-medium">Findings by severity</p>
      <CountList entries={tally(analysis.findings, f => f.severity)} empty="No findings." />
      <p className="font-medium">Findings by category</p>
      <CountList entries={tally(analysis.findings, f => f.category)} empty="No findings." />
      <p className="font-medium">Health Score components</p>
      <ul className="flex flex-wrap gap-2">
        {components.map(([name, value]) => (
          <li key={name} className="rounded px-2 py-1" style={{ border: '1px solid #3a3a52' }}>
            {name.replace(/_/g, ' ')}: <strong>{value === null ? 'unavailable' : value}</strong>
          </li>
        ))}
      </ul>
    </div>
  )
}

const SOURCE_LABEL: Record<RecoveryPlan['source'], string> = {
  ai: 'AI-assisted plan', rule_based: 'Deterministic plan (rule-based, no AI)', mixed: 'Mixed plan (AI-assisted and rule-based)',
}

export default function GuidedDemoFlow({ onOpenWorkshop }: GuidedDemoFlowProps) {
  const [status, setStatus] = useState<StepStatus[]>(() => STEP_TITLES.map(() => 'pending'))
  const [errors, setErrors] = useState<string[]>(() => STEP_TITLES.map(() => ''))
  const [projectId, setProjectId] = useState<string | null>(null)
  const [staticOnly, setStaticOnly] = useState(false)
  const [analysis, setAnalysis] = useState<AnalysisResult | null>(null)
  const [arch, setArch] = useState<ArchitectureResult | null>(null)
  const [plan, setPlan] = useState<RecoveryPlan | null>(null)
  const [repairs, setRepairs] = useState<Repair[]>([])
  const [reviewId, setReviewId] = useState('')
  const [diff, setDiff] = useState<RepairDiff | null>(null)
  const [diffLoading, setDiffLoading] = useState(false)
  const [diffError, setDiffError] = useState('')
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null)
  const [confirming, setConfirming] = useState<Repair | null>(null)
  const [singleBusy, setSingleBusy] = useState(false)
  const [recoveredId, setRecoveredId] = useState<string | null>(null)
  const [downloading, setDownloading] = useState<'zip' | 'report' | null>(null)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  const running = status.includes('running')

  function setStep(index: number, next: StepStatus, error = '') {
    if (!mounted.current) return
    setStatus(prev => prev.map((s, i) => (i === index ? next : s)))
    setErrors(prev => prev.map((e, i) => (i === index ? error : e)))
  }

  async function run(index: number, work: () => Promise<void>) {
    setStep(index, 'running')
    try {
      await work()
      setStep(index, 'done')
    } catch (err) {
      setStep(index, 'error', errorMessage(err))
    }
  }

  const relist = async (id: string): Promise<Repair[]> => {
    const list = (await listRepairs(id)).repairs
    if (mounted.current) setRepairs(list)
    return list
  }

  function start() {
    return run(0, async () => {
      setStaticOnly(false)
      try {
        const result = await startDemoWorkspace()
        if (!mounted.current) return
        setProjectId(result.project_id)
      } catch (err) {
        if (err instanceof ApiError && err.code === 'isolation_unavailable') {
          const fallback = await analyseDemo()
          if (!mounted.current) return
          setStaticOnly(true)
          setAnalysis(fallback)
          setProjectId(null)
          throw new Error('The interactive demo workspace is unavailable because session isolation is unavailable on this server. The read-only static analysis of the demo is shown below instead.')
        }
        throw err
      }
    })
  }

  const autopsy = (id: string) => run(1, async () => {
    const result = await getAnalysis(id)
    if (mounted.current) setAnalysis(result)
  })
  const dna = (id: string) => run(2, async () => {
    const result = await getArchitecture(id)
    if (mounted.current) setArch(result)
  })
  const planner = (id: string) => run(3, async () => {
    const result = await generateRecoveryPlan(id)
    if (mounted.current) setPlan(result)
  })
  const generate = (id: string) => run(4, async () => {
    await generateRepairs(id)
    const list = await relist(id)
    if (mounted.current) setReviewId(prev => (list.some(r => r.id === prev) ? prev : list[0]?.id ?? ''))
  })

  async function showDiff() {
    if (!reviewId) return
    setStep(5, 'running')
    setDiffLoading(true)
    setDiffError('')
    try {
      const result = await getRepairDiff(reviewId)
      if (mounted.current) setDiff(result)
      setStep(5, 'done')
    } catch (err) {
      if (mounted.current) setDiffError(errorMessage(err))
      setStep(5, 'error', errorMessage(err))
    } finally {
      if (mounted.current) setDiffLoading(false)
    }
  }

  function acceptAllLowRisk(id: string) {
    return run(6, async () => {
      let list = repairs
      let done = 0
      let attempts = 0
      // Generous safety bound: stale 409 retries do not count against a small cap.
      const maxAttempts = Math.max(200, 2 * list.filter(isBulkEligible).length + 20)
      for (;;) {
        const queue = list.filter(isBulkEligible)
        if (queue.length === 0) break
        if (attempts >= maxAttempts) {
          await relist(id)
          if (mounted.current) setProgress({ done, total: done + queue.length })
          throw new Error(`Stopped after ${attempts} attempts; ${queue.length} repairs still proposed. Run it again.`)
        }
        attempts += 1
        if (mounted.current) setProgress({ done, total: done + queue.length })
        try {
          const accepted = await acceptRepair(queue[0].id, false)
          done += 1
          list = list.map(r => (r.id === accepted.id ? accepted : r))
        } catch (err) {
          if (err instanceof ApiError && err.code === 'stale') {
            await regenerateStaleRepairs(id)
            list = await relist(id)
            continue
          }
          await relist(id)
          throw err
        }
      }
      await relist(id)
      if (mounted.current) setProgress({ done, total: done })
    })
  }

  async function acceptOne(repair: Repair, confirmed: boolean) {
    if (!projectId) return
    setSingleBusy(true)
    setStep(6, 'running')
    try {
      await acceptRepair(repair.id, confirmed)
      await relist(projectId)
      setStep(6, 'done')
    } catch (err) {
      if (err instanceof ApiError && err.code === 'stale') {
        try { await regenerateStaleRepairs(projectId); await relist(projectId) } catch { /* surfaced below */ }
      }
      setStep(6, 'error', errorMessage(err))
    } finally {
      if (mounted.current) { setSingleBusy(false); setConfirming(null) }
    }
  }

  const reanalyse = (id: string) => run(7, async () => {
    const result = await reanalyzeWorkspace(id)
    if (mounted.current) setRecoveredId(result.recovered_project_id)
  })

  async function download(kind: 'zip' | 'report') {
    if (!projectId) return
    setDownloading(kind)
    setStep(9, 'running')
    try {
      if (kind === 'zip') await downloadWorkspaceExport(projectId)
      else if (recoveredId) await downloadWorkspaceReport(projectId, recoveredId, 'json')
      setStep(9, 'done')
    } catch (err) {
      setStep(9, 'error', errorMessage(err))
    } finally {
      if (mounted.current) setDownloading(null)
    }
  }

  const acceptedCount = repairs.filter(r => r.status === 'accepted').length
  const eligible = repairs.filter(isBulkEligible)
  const manual = repairs.filter(r => r.status === 'proposed' && !isBulkEligible(r))
  const hasRepairs = repairs.length > 0
  const id = projectId

  const actions: (React.ReactNode)[] = [
    <button key="a" type="button" className={primaryBtn} style={{ backgroundColor: 'var(--color-accent)' }} disabled={running} onClick={() => void start()}>
      {status[0] === 'done' ? 'Re-run: start demo workspace' : 'Start demo workspace'}
    </button>,
    <button key="a" type="button" className={primaryBtn} style={{ backgroundColor: 'var(--color-accent)' }} disabled={running || !id} onClick={() => id && void autopsy(id)}>
      {status[1] === 'done' ? 'Re-run analysis' : 'Run analysis'}
    </button>,
    <div key="a" className="flex flex-wrap items-center gap-3">
      <button type="button" className={primaryBtn} style={{ backgroundColor: 'var(--color-accent)' }} disabled={running || !id} onClick={() => id && void dna(id)}>
        {status[2] === 'done' ? 'Re-run' : 'Show Software DNA'}
      </button>
      <Link to="/architecture" className="text-sm underline">Open the full Software DNA view</Link>
    </div>,
    <div key="a" className="flex flex-wrap items-center gap-3">
      <button type="button" className={primaryBtn} style={{ backgroundColor: 'var(--color-accent)' }} disabled={running || !id} onClick={() => id && void planner(id)}>
        {status[3] === 'done' ? 'Regenerate plan' : 'Generate plan'}
      </button>
      <Link to="/recovery" className="text-sm underline">Open the full Resurrection Planner</Link>
    </div>,
    <button key="a" type="button" className={primaryBtn} style={{ backgroundColor: 'var(--color-accent)' }} disabled={running || !id} onClick={() => id && void generate(id)}>
      {status[4] === 'done' ? 'Regenerate repairs' : 'Generate repairs'}
    </button>,
    <div key="a" className="flex flex-wrap items-end gap-3">
      <div className="min-w-0">
        <label htmlFor="demo-review-repair" className="mb-1 block text-sm font-medium">Repair to review</label>
        <select
          id="demo-review-repair"
          value={reviewId}
          onChange={e => { setReviewId(e.target.value); setDiff(null) }}
          disabled={!hasRepairs}
          className="w-full min-w-0 rounded-md px-2 py-1.5 text-sm"
          style={{ backgroundColor: 'var(--color-surface)', border: '1px solid #3a3a52' }}
        >
          {repairs.map(r => <option key={r.id} value={r.id}>{`${r.file}${r.line ? `:${r.line}` : ''} - ${r.kind.replace(/_/g, ' ')} (${r.status})`}</option>)}
        </select>
      </div>
      <button type="button" className={primaryBtn} style={{ backgroundColor: 'var(--color-accent)' }} disabled={running || !reviewId} onClick={() => void showDiff()}>
        Show diff
      </button>
    </div>,
    <button key="a" type="button" className={primaryBtn} style={{ backgroundColor: 'var(--color-accent)' }} disabled={running || singleBusy || !id || eligible.length === 0} onClick={() => id && void acceptAllLowRisk(id)}>
      {`Accept all low-risk repairs (${eligible.length})`}
    </button>,
    <button key="a" type="button" className={primaryBtn} style={{ backgroundColor: 'var(--color-accent)' }} disabled={running || !id || acceptedCount === 0} onClick={() => id && void reanalyse(id)}>
      {status[7] === 'done' ? 'Re-run reanalysis' : 'Reanalyse repaired repository'}
    </button>,
    <p key="a" className="text-sm opacity-70">{recoveredId ? 'Results are shown below.' : 'Reanalyse the repaired repository to see results.'}</p>,
    <div key="a" className="flex flex-wrap gap-3">
      <button type="button" className={outlineBtn} style={{ border: '1px solid var(--color-accent)' }} disabled={!id || downloading !== null} onClick={() => void download('zip')}>
        {downloading === 'zip' ? 'Preparing ZIP…' : 'Download recovered repository (ZIP)'}
      </button>
      <button type="button" className={outlineBtn} style={{ border: '1px solid var(--color-accent)' }} disabled={!id || !recoveredId || downloading !== null} onClick={() => void download('report')}>
        {downloading === 'report' ? 'Preparing report…' : 'Download resurrection report'}
      </button>
    </div>,
  ]

  const results: (React.ReactNode)[] = [
    id && status[0] === 'done' ? (
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span>Demo workspace ready.</span>
        {onOpenWorkshop && <button type="button" className={outlineBtn} style={{ border: '1px solid #3a3a52' }} onClick={() => onOpenWorkshop(id)}>Open in Workshop</button>}
      </div>
    ) : null,
    analysis && !staticOnly ? <AnalysisSummary result={analysis} /> : null,
    arch ? (
      arch.available && arch.architecture ? (
        <div className="space-y-1 text-sm">
          <p>
            <strong>{arch.architecture.summary.modules}</strong> modules, <strong>{arch.architecture.summary.internal_dependencies}</strong> internal dependency edges,{' '}
            <strong>{arch.architecture.summary.cycles}</strong> circular dependency groups, <strong>{arch.architecture.summary.external_references}</strong> external references,{' '}
            <strong>{arch.architecture.summary.unresolved_imports}</strong> unresolved imports.
          </p>
          {arch.architecture.cycles.map((cycle, i) => <p key={i} className="break-words opacity-80">Cycle: {cycle.join(' → ')}</p>)}
        </div>
      ) : <p className="text-sm">{arch.message || 'Software DNA is not available for this project.'}</p>
    ) : null,
    plan ? (
      <div className="space-y-2 text-sm">
        <p><strong>{SOURCE_LABEL[plan.source]}</strong>{plan.model ? ` (model ${plan.model})` : ''}. {plan.note}</p>
        <p>{plan.recommendations.length} recommendations.</p>
        <ol className="list-decimal space-y-1 pl-5">
          {plan.recommendations.map(rec => (
            <li key={rec.id} className="break-words">
              <span className="font-medium">[{rec.priority}]</span> {rec.suggested_remediation}
              <span className="opacity-60"> ({rec.source === 'ai' ? 'AI' : 'deterministic'})</span>
            </li>
          ))}
        </ol>
      </div>
    ) : null,
    hasRepairs ? (
      <div className="space-y-2 text-sm">
        <p><strong>{repairs.length}</strong> deterministic repairs proposed.</p>
        <p className="font-medium">By kind</p>
        <CountList entries={tally(repairs, r => r.kind)} empty="None." />
        <p className="font-medium">By risk</p>
        <CountList entries={tally(repairs, r => r.risk)} empty="None." />
        <p className="opacity-80">Documentation_Stubs raise the documentation component by docstring presence only.</p>
      </div>
    ) : status[4] === 'done' ? <p className="text-sm">No repairs were proposed.</p> : null,
    diff || diffLoading || diffError ? <DiffViewer diff={diff} loading={diffLoading} error={diffError} /> : null,
    hasRepairs ? (
      <div className="space-y-3 text-sm">
        {progress && <p aria-live="polite">Accepted {progress.done} of {progress.total} low-risk repairs. {acceptedCount} accepted in total.</p>}
        <p>Bulk acceptance only covers repairs with low risk and no expected behaviour change. It never includes repairs that may change behaviour or are higher risk.</p>
        {manual.length > 0 && (
          <div>
            <h4 className="mb-1 font-medium">Needs individual review ({manual.length})</h4>
            <ul className="space-y-2">
              {manual.map(r => (
                <li key={r.id} className="flex flex-wrap items-center gap-2 rounded p-2" style={{ border: '1px solid #3a3a52' }}>
                  <span className="min-w-0 break-words">{r.file}{r.line ? `:${r.line}` : ''} - {r.kind.replace(/_/g, ' ')}</span>
                  <RiskBadge risk={r.risk} />
                  <span className="opacity-70">{r.behaviour_impact.replace(/_/g, ' ')}</span>
                  <button
                    type="button"
                    className={outlineBtn}
                    style={{ border: '1px solid var(--color-accent)' }}
                    disabled={running || singleBusy}
                    onClick={() => (needsConfirmation(r) ? setConfirming(r) : void acceptOne(r, false))}
                  >
                    {needsConfirmation(r) ? 'Accept with confirmation…' : 'Accept'}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    ) : null,
    status[7] === 'done' ? <p className="text-sm">The repaired workspace was analysed again as a new version.</p> : null,
    recoveredId && id ? (
      <div className="space-y-2">
        <VerifiedPanel originalId={id} recoveredId={recoveredId} />
        <p className="text-sm opacity-80">Verification is static only: the code was analysed, not executed, and tests were not run.</p>
        <p className="text-sm opacity-80">Heuristic repairs do not guarantee preserved runtime behaviour.</p>
      </div>
    ) : null,
    null,
  ]

  return (
    <section aria-label="Guided demo" className="min-w-0 space-y-4">
      <div>
        <h2 className="text-lg font-semibold">Guided demo</h2>
        <p className="text-sm opacity-70">Walk through a full resurrection of a small demo repository. Every step calls the real backend and every number comes from its responses.</p>
      </div>
      <ol className="space-y-3">
        {STEP_TITLES.map((title, index) => {
          const blocked = running && status[index] !== 'running'
          return (
            <li key={title} className="min-w-0 rounded-lg p-4" style={{ ...panelStyle, opacity: blocked ? 0.85 : 1 }}>
              <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold">{index + 1}. {title}</h3>
                <span className="text-xs" aria-live="polite" role="status">
                  Status: {{ pending: 'Pending', running: 'Running…', done: 'Done', error: 'Error' }[status[index]]}
                </span>
              </div>
              <p className="mb-3 text-sm opacity-70">{STEP_TEXT[index]}</p>
              {index === 7 && <p className="mb-3 text-sm opacity-70">Accept at least one repair before reanalysing.</p>}
              <div className="mb-3">{actions[index]}</div>
              {errors[index] && <ErrorState title={`Step ${index + 1} failed`} message={errors[index]} showStartHelp={false} />}
              {index === 0 && staticOnly && analysis && (
                <div className="mt-3 space-y-2">
                  <h4 className="text-sm font-medium">Read-only static analysis of the demo</h4>
                  <AnalysisSummary result={analysis} />
                </div>
              )}
              {results[index] && <div className="mt-3 min-w-0 break-words">{results[index]}</div>}
            </li>
          )
        })}
      </ol>
      {confirming && (
        <ConfirmBehaviourImpactDialog
          repair={confirming}
          busy={singleBusy}
          onCancel={() => setConfirming(null)}
          onConfirm={() => void acceptOne(confirming, true)}
        />
      )}
    </section>
  )
}
