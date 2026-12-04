import { useCallback, useEffect, useRef, useState } from 'react'
import {
  acceptRepair, ApiError, downloadWorkspaceExport, downloadWorkspaceReport, errorMessage, generateRepairs,
  getRepairDiff, getUploadsEnabled, getWorkshopState, listProjects, listRepairs, listWorkspaceFiles, reanalyzeWorkspace,
  regenerateStaleRepairs, rejectRepair, rollbackRepair,
} from '../api/client'
import type { HistoryItem, Project, Repair, RepairDiff, WorkshopState, WorkspaceFile } from '../api/client'
import EmptyState from '../components/ui/EmptyState'
import ErrorState from '../components/ui/ErrorState'
import LoadingState from '../components/ui/LoadingState'
import ChangeHistory from '../components/workshop/ChangeHistory'
import ConfirmBehaviourImpactDialog from '../components/workshop/ConfirmBehaviourImpactDialog'
import DiffViewer from '../components/workshop/DiffViewer'
import GuidedDemoFlow from '../components/workshop/GuidedDemoFlow'
import FileExplorer from '../components/workshop/FileExplorer'
import ProjectSelector from '../components/workshop/ProjectSelector'
import ReimportRequiredBanner from '../components/workshop/ReimportRequiredBanner'
import RepairList from '../components/workshop/RepairList'
import VerifiedPanel from '../components/workshop/VerifiedPanel'
import { needsConfirmation } from '../components/workshop/repairRules'

type Tab = 'files' | 'repairs' | 'diff' | 'history'
const TABS: { id: Tab; label: string }[] = [
  { id: 'files', label: 'Files' },
  { id: 'repairs', label: 'Repairs' },
  { id: 'diff', label: 'Diff' },
  { id: 'history', label: 'History' },
]

const panelStyle = { backgroundColor: 'var(--color-surface)', border: '1px solid #2a2a3a' }

function Panel({ title, active, children, className = '' }: { title: string; active: boolean; children: React.ReactNode; className?: string }) {
  return (
    <section
      aria-label={title}
      className={`${active ? 'block' : 'hidden'} min-w-0 rounded-lg p-4 md:block ${className}`}
      style={panelStyle}
    >
      <h2 className="mb-3 hidden text-sm font-semibold uppercase tracking-wide opacity-80 md:block">{title}</h2>
      {children}
    </section>
  )
}

export default function WorkshopPage() {
  const [projects, setProjects] = useState<Project[] | null>(null)
  const [projectsError, setProjectsError] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [state, setState] = useState<WorkshopState | null>(null)
  const [reimportRequired, setReimportRequired] = useState(false)
  const [files, setFiles] = useState<WorkspaceFile[]>([])
  const [repairs, setRepairs] = useState<Repair[]>([])
  const [history, setHistory] = useState<HistoryItem[]>([])
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [actionError, setActionError] = useState('')
  const [busyId, setBusyId] = useState<string | null>(null)
  const [generating, setGenerating] = useState(false)
  const [regenerating, setRegenerating] = useState(false)
  const [fileFilter, setFileFilter] = useState<string | null>(null)
  const [confirming, setConfirming] = useState<Repair | null>(null)
  const [diffId, setDiffId] = useState<string | null>(null)
  const [diff, setDiff] = useState<RepairDiff | null>(null)
  const [diffLoading, setDiffLoading] = useState(false)
  const [diffError, setDiffError] = useState('')
  const [tab, setTab] = useState<Tab>('repairs')
  const [recoveredId, setRecoveredId] = useState<string | null>(null)
  const [reanalysing, setReanalysing] = useState(false)
  const [downloading, setDownloading] = useState<'zip' | 'report' | null>(null)
  const [verifyError, setVerifyError] = useState('')
  const [mode, setMode] = useState<'workshop' | 'demo'>('workshop')
  const [demoVisited, setDemoVisited] = useState(false)
  const [uploadsEnabled, setUploadsEnabled] = useState(true)
  const loadToken = useRef(0)
  const diffToken = useRef(0)
  const mounted = useRef(true)
  const selectedRef = useRef<string | null>(null)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  const refreshProjects = useCallback(async () => {
    try {
      const list = await listProjects()
      if (!mounted.current) return
      setProjects(list)
      setProjectsError('')
    } catch (err) {
      if (mounted.current) setProjectsError(errorMessage(err))
    }
  }, [])

  useEffect(() => {
    void getUploadsEnabled().then(enabled => { if (mounted.current) setUploadsEnabled(enabled) })
  }, [])

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- async fetch; state is set after await
    void refreshProjects()
  }, [refreshProjects])

  const loadDiff = useCallback(async (repairId: string) => {
    const token = ++diffToken.current
    setDiffLoading(true)
    setDiffError('')
    try {
      const result = await getRepairDiff(repairId)
      if (mounted.current && token === diffToken.current) setDiff(result)
    } catch (err) {
      if (mounted.current && token === diffToken.current) setDiffError(errorMessage(err))
    } finally {
      if (mounted.current && token === diffToken.current) setDiffLoading(false)
    }
  }, [])

  /** Load state, files and repairs. On failure previously loaded data stays on screen. */
  const loadProject = useCallback(async (projectId: string) => {
    const token = ++loadToken.current
    setLoading(true)
    setLoadError('')
    try {
      const nextState = await getWorkshopState(projectId)
      const [fileList, repairList] = await Promise.all([listWorkspaceFiles(projectId), listRepairs(projectId)])
      if (!mounted.current || token !== loadToken.current) return
      setReimportRequired(false)
      setState(nextState)
      setFiles(fileList.files)
      setRepairs(repairList.repairs)
      setHistory(repairList.history ?? [])
    } catch (err) {
      if (!mounted.current || token !== loadToken.current) return
      if (err instanceof ApiError && err.code === 'reimport_required') {
        setReimportRequired(true)
        setState(null)
        setFiles([])
        setRepairs([])
        setHistory([])
      } else {
        setLoadError(errorMessage(err))
      }
    } finally {
      if (mounted.current && token === loadToken.current) setLoading(false)
    }
  }, [])

  function resetProjectData() {
    loadToken.current++
    diffToken.current++
    setState(null)
    setReimportRequired(false)
    setFiles([])
    setRepairs([])
    setHistory([])
    setLoadError('')
    setActionError('')
    setRecoveredId(null)
    setVerifyError('')
    setFileFilter(null)
    setDiffId(null)
    setDiff(null)
    setDiffError('')
    setLoading(false)
  }

  function selectProject(id: string | null) {
    resetProjectData()
    selectedRef.current = id
    setSelectedId(id)
    if (id) void loadProject(id)
  }

  function onImported(imported: WorkshopState) {
    void refreshProjects()
    selectProject(imported.project_id)
  }

  function showDiff(repair: Repair) {
    setDiffId(repair.id)
    setDiff(null)
    setTab('diff')
    void loadDiff(repair.id)
  }

  async function refreshAll() {
    if (!selectedId) return
    await loadProject(selectedId)
    if (diffId) await loadDiff(diffId)
  }

  function describe(err: unknown): string {
    if (err instanceof ApiError && err.code === 'dependent_repairs') {
      const names = err.dependents.map(id => {
        const dep = repairs.find(r => r.id === id)
        return dep ? `${dep.file}${dep.line ? `:${dep.line}` : ''} (${dep.kind.replace(/_/g, ' ')})` : id
      })
      return names.length ? `${err.message} Roll back first: ${names.join(', ')}.` : err.message
    }
    return errorMessage(err)
  }

  async function runAction(repair: Repair, action: () => Promise<unknown>) {
    setBusyId(repair.id)
    setActionError('')
    try {
      await action()
    } catch (err) {
      if (mounted.current) setActionError(describe(err))
    } finally {
      if (mounted.current) {
        await refreshAll()
        setBusyId(null)
        setConfirming(null)
      }
    }
  }

  function onAccept(repair: Repair) {
    if (needsConfirmation(repair)) setConfirming(repair)
    else void runAction(repair, () => acceptRepair(repair.id, false))
  }

  async function generate() {
    if (!selectedId) return
    setGenerating(true)
    setActionError('')
    try {
      await generateRepairs(selectedId)
    } catch (err) {
      if (mounted.current) setActionError(describe(err))
    } finally {
      if (mounted.current) {
        await refreshAll()
        setGenerating(false)
      }
    }
  }

  async function regenerateStale() {
    if (!selectedId) return
    setRegenerating(true)
    setActionError('')
    try {
      await regenerateStaleRepairs(selectedId)
    } catch (err) {
      if (mounted.current) setActionError(describe(err))
    } finally {
      if (mounted.current) {
        await refreshAll()
        setRegenerating(false)
      }
    }
  }

  async function reanalyse() {
    if (!selectedId) return
    const projectId = selectedId
    setReanalysing(true)
    setVerifyError('')
    try {
      const result = await reanalyzeWorkspace(projectId)
      if (mounted.current && projectId === selectedRef.current) setRecoveredId(result.recovered_project_id)
    } catch (err) {
      if (mounted.current) setVerifyError(describe(err))
    } finally {
      if (mounted.current) setReanalysing(false)
    }
  }

  async function download(kind: 'zip' | 'report') {
    if (!selectedId || (kind === 'report' && !recoveredId)) return
    setDownloading(kind)
    setVerifyError('')
    try {
      if (kind === 'zip') await downloadWorkspaceExport(selectedId)
      else await downloadWorkspaceReport(selectedId, recoveredId as string, 'json')
    } catch (err) {
      if (mounted.current) setVerifyError(describe(err))
    } finally {
      if (mounted.current) setDownloading(null)
    }
  }

  function chooseMode(next: 'workshop' | 'demo') {
    setMode(next)
    if (next === 'demo') setDemoVisited(true)
  }

  function openDemoInWorkshop(projectId: string) {
    void refreshProjects()
    selectProject(projectId)
    setMode('workshop')
  }

  const repairCounts: Record<string, number> = {}
  for (const repair of repairs) repairCounts[repair.file] = (repairCounts[repair.file] ?? 0) + 1
  const degraded = !!state?.degraded
  const acceptedCount = state?.accepted_count ?? repairs.filter(r => r.status === 'accepted').length
  const noAccepted = acceptedCount === 0
  const hasData = state !== null
  const anyBusy = generating || regenerating || busyId !== null

  return (
    <div className="mx-auto w-full max-w-7xl min-w-0 space-y-4 p-4 md:p-6">
      <header>
        <h1 className="text-xl font-bold">Resurrection Workshop</h1>
        <p className="text-sm opacity-70">Review proposed repairs, accept or reject them, and roll back accepted changes.</p>
      </header>

      <div role="group" aria-label="Workshop mode" className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          aria-pressed={mode === 'workshop'}
          onClick={() => chooseMode('workshop')}
          className="rounded-md px-3 py-2 text-sm"
          style={{ backgroundColor: mode === 'workshop' ? 'var(--color-accent)' : 'var(--color-surface)', border: '1px solid #2a2a3a' }}
        >
          Workshop
        </button>
        <button
          type="button"
          aria-pressed={mode === 'demo'}
          onClick={() => chooseMode('demo')}
          className={`rounded-md px-3 py-2 text-sm ${mode !== 'demo' && !selectedId ? 'font-semibold' : ''}`}
          style={{ backgroundColor: mode === 'demo' || !selectedId ? 'var(--color-accent)' : 'var(--color-surface)', border: '1px solid var(--color-accent)' }}
        >
          Guided Demo
        </button>
        {mode !== 'demo' && !selectedId && <span className="text-sm opacity-70">New here? Try the guided demo.</span>}
      </div>

      {demoVisited && (
        <div className={mode === 'demo' ? 'block' : 'hidden'}>
          <GuidedDemoFlow onOpenWorkshop={openDemoInWorkshop} />
        </div>
      )}

      <div className={mode === 'demo' ? 'hidden' : 'space-y-4'}>

      <div className="rounded-lg p-4" style={panelStyle}>
        <ProjectSelector uploadsEnabled={uploadsEnabled} projects={projects ?? []} selectedId={selectedId} onSelect={selectProject} onImported={onImported} />
        {projectsError && <p role="alert" className="mt-2 text-sm" style={{ color: 'var(--color-error)' }}>{projectsError}</p>}
      </div>


      {degraded && (
        <div role="alert" className="rounded-lg p-4 text-sm font-medium" style={{ backgroundColor: 'rgba(239,68,68,0.1)', border: '1px solid rgba(239,68,68,0.4)', color: '#fca5a5' }}>
          This workspace needs attention and cannot be presented as recovered
        </div>
      )}
      {reimportRequired && <ReimportRequiredBanner />}
      {loadError && <ErrorState title="Could not load the workspace" message={loadError} showStartHelp={false} />}
      {actionError && <ErrorState title="Action failed" message={actionError} showStartHelp={false} />}

      {!selectedId && projects !== null && (
        projects.length === 0
          ? <EmptyState title="No projects yet" message="Import a Python repository ZIP above to start repairing it." />
          : <EmptyState title="Select a project" message="Choose a project above to review its repairs." />
      )}
      {selectedId && loading && !hasData && !reimportRequired && !loadError && <LoadingState />}

      {hasData && (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => void generate()}
              disabled={generating || degraded || anyBusy}
              className="rounded-md px-3 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-40"
              style={{ backgroundColor: 'var(--color-accent)' }}
            >
              {generating ? 'Generating…' : 'Generate repairs'}
            </button>
            <span className="text-sm opacity-70" aria-live="polite">
              {loading ? 'Refreshing…' : `${state.file_count} files · ${state.accepted_count ?? repairs.filter(r => r.status === 'accepted').length} accepted`}
            </span>
          </div>

          {/* Tab switcher: only below the md breakpoint */}
          <div role="tablist" aria-label="Workshop sections" className="flex gap-1 md:hidden">
            {TABS.map(item => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={tab === item.id}
                onClick={() => setTab(item.id)}
                className="min-w-0 flex-1 rounded-md px-2 py-2 text-sm"
                style={{ backgroundColor: tab === item.id ? 'var(--color-accent)' : 'var(--color-surface)', border: '1px solid #2a2a3a' }}
              >
                {item.label}
              </button>
            ))}
          </div>

          <div className="grid min-w-0 gap-4 md:grid-cols-[16rem_minmax(0,1fr)]">
            <Panel title="Files" active={tab === 'files'}>
              <FileExplorer
                files={files}
                selected={fileFilter}
                repairCounts={repairCounts}
                onSelect={path => { setFileFilter(path); setTab('repairs') }}
              />
            </Panel>
            <div className="min-w-0 space-y-4">
              <Panel title="Repairs" active={tab === 'repairs'}>
                {repairs.length === 0 ? (
                  <EmptyState title="No repairs yet" message="Select “Generate repairs” to propose safe, reviewable changes for this repository." />
                ) : (
                  <RepairList
                    repairs={repairs}
                    fileFilter={fileFilter}
                    selectedId={diffId}
                    busyId={busyId}
                    disabled={degraded}
                    regenerating={regenerating}
                    onSelect={showDiff}
                    onAccept={onAccept}
                    onReject={repair => void runAction(repair, () => rejectRepair(repair.id))}
                    onRollback={repair => void runAction(repair, () => rollbackRepair(repair.id))}
                    onRegenerateStale={() => void regenerateStale()}
                  />
                )}
              </Panel>
              <Panel title="Diff" active={tab === 'diff'}>
                <DiffViewer diff={diff} loading={diffLoading} error={diffError} />
              </Panel>
              <Panel title="Change history" active={tab === 'history'}>
                <ChangeHistory history={history} />
              </Panel>
            </div>
          </div>

          <section aria-label="Verification actions" className="min-w-0 space-y-3 rounded-lg p-4" style={panelStyle}>
            <h2 className="text-sm font-semibold uppercase tracking-wide opacity-80">Verify and export</h2>
            {degraded ? (
              <p className="text-sm">This workspace needs attention and cannot be presented as recovered</p>
            ) : (
              <>
                <div className="flex flex-wrap items-center gap-3">
                  <button
                    type="button"
                    onClick={() => void reanalyse()}
                    disabled={noAccepted || reanalysing || anyBusy}
                    aria-describedby="reanalyse-hint"
                    className="rounded-md px-3 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-40"
                    style={{ backgroundColor: 'var(--color-accent)' }}
                  >
                    {reanalysing ? 'Reanalysing…' : 'Reanalyse repaired repository'}
                  </button>
                  <button
                    type="button"
                    onClick={() => void download('zip')}
                    disabled={downloading !== null}
                    className="rounded-md px-3 py-2 text-sm disabled:cursor-not-allowed disabled:opacity-40"
                    style={{ border: '1px solid var(--color-accent)' }}
                  >
                    {downloading === 'zip' ? 'Preparing ZIP…' : 'Download recovered repository (ZIP)'}
                  </button>
                  <button
                    type="button"
                    onClick={() => void download('report')}
                    disabled={!recoveredId || downloading !== null}
                    aria-describedby="reanalyse-hint"
                    className="rounded-md px-3 py-2 text-sm disabled:cursor-not-allowed disabled:opacity-40"
                    style={{ border: '1px solid var(--color-accent)' }}
                  >
                    {downloading === 'report' ? 'Preparing report…' : 'Download resurrection report'}
                  </button>
                </div>
                <p id="reanalyse-hint" className="text-xs opacity-70" aria-live="polite">
                  {noAccepted
                    ? 'Accept at least one repair to enable reanalysis.'
                    : !recoveredId ? 'Reanalyse the repaired repository to enable the report.' : 'Reanalysis complete.'}
                </p>
              </>
            )}
            {verifyError && <ErrorState title="Verification action failed" message={verifyError} showStartHelp={false} />}
          </section>

          {recoveredId && selectedId && !degraded && <VerifiedPanel originalId={selectedId} recoveredId={recoveredId} />}
        </>
      )}

      {confirming && (
        <ConfirmBehaviourImpactDialog
          repair={confirming}
          busy={busyId === confirming.id}
          onCancel={() => setConfirming(null)}
          onConfirm={() => void runAction(confirming, () => acceptRepair(confirming.id, true))}
        />
      )}
      </div>
    </div>
  )
}
