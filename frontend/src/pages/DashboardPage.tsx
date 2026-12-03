import { useCallback, useEffect, useRef, useState } from 'react'
import { analyseDemo, apiFetch, deleteProject, errorMessage, getAnalysis, listProjects, uploadProject } from '../api/client'
import type { AnalysisResult, HealthResponse, Project } from '../api/client'
import UploadPanel from '../components/analysis/UploadPanel'
import AnalysisDashboard from '../components/analysis/AnalysisDashboard'
import '../dashboard.css'

export default function DashboardPage() {
  const [projects, setProjects] = useState<Project[]>([])
  const [historyLoading, setHistoryLoading] = useState(true)
  const [historyError, setHistoryError] = useState('')
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [result, setResult] = useState<AnalysisResult | null>(null)
  const [busy, setBusy] = useState('')
  const [progress, setProgress] = useState(0)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)
  const active = useRef(true)
  const uploadController = useRef<AbortController | null>(null)
  const historyRequest = useRef(0)

  const refreshHistory = useCallback(async () => {
    const request = ++historyRequest.current
    setHistoryLoading(true)
    setHistoryError('')
    try {
      const data = await listProjects()
      if (active.current && request === historyRequest.current) setProjects(data)
    } catch (err) {
      if (active.current && request === historyRequest.current) setHistoryError(errorMessage(err))
    } finally {
      if (active.current && request === historyRequest.current) setHistoryLoading(false)
    }
  }, [])

  useEffect(() => {
    active.current = true
    const controller = new AbortController()
    uploadController.current = controller
    const request = ++historyRequest.current
    listProjects().then(data => {
      if (active.current && request === historyRequest.current) setProjects(data)
    }).catch(err => {
      if (active.current && request === historyRequest.current) setHistoryError(errorMessage(err))
    }).finally(() => {
      if (active.current && request === historyRequest.current) setHistoryLoading(false)
    })
    apiFetch<HealthResponse>('/api/health').then(data => { if (active.current) setHealth(data) }).catch(() => {})
    return () => { active.current = false; controller.abort() }
  }, [])

  async function loadProject(project: Project) {
    setBusy('view')
    setError('')
    setSuccess('')
    try {
      const data = await getAnalysis(project.id)
      if (active.current) setResult(data)
    } catch (err) { if (active.current) setError(errorMessage(err)) }
    finally { if (active.current) setBusy('') }
  }

  async function demo() {
    setBusy('demo')
    setError('')
    setSuccess('')
    try {
      const data = await analyseDemo()
      if (active.current) { setResult(data); setSuccess('Demo analysis complete. This example is not saved to history.') }
    } catch (err) { if (active.current) setError(errorMessage(err)) }
    finally { if (active.current) setBusy('') }
  }

  async function upload(file: File, name: string): Promise<boolean> {
    setBusy('upload')
    setProgress(0)
    setError('')
    setSuccess('')
    let imported = false
    try {
      const project = await uploadProject(file, name, value => { if (active.current) setProgress(value) }, uploadController.current!.signal)
      imported = true
      if (!active.current) return true
      await refreshHistory()
      const data = await getAnalysis(project.id)
      if (active.current) { setResult(data); setSuccess(`${project.name} imported and analysed successfully.`) }
      return true
    } catch (err) {
      if (active.current) setError(`${imported ? 'Project saved, but its report could not be loaded. Open it from history. ' : ''}${errorMessage(err)}`)
      return imported
    } finally { if (active.current) setBusy('') }
  }

  async function remove(project: Project) {
    setBusy('delete')
    setError('')
    setSuccess('')
    try {
      await deleteProject(project.id)
      if (!active.current) return
      setProjects(current => current.filter(item => item.id !== project.id))
      if (result?.id === project.id) setResult(null)
      setConfirmDelete(null)
      setSuccess(`${project.name} and its analysis were deleted.`)
    } catch (err) { if (active.current) setError(errorMessage(err)) }
    finally { if (active.current) setBusy('') }
  }

  return <div className="autopsy-dashboard">
    <header className="dashboard-heading"><div><p className="eyebrow">CODENECROMANCER / WORKSPACE</p><h1>Code Autopsy<span className="heading-dot">.</span></h1><p className="muted">Understand what your Python repository needs next.</p></div>{health && <span className="connection-badge"><span />API {health.status} · v{health.version}</span>}</header>
    <div className="workspace-grid">
      <UploadPanel busy={Boolean(busy)} uploading={busy === 'upload'} progress={progress} onUpload={upload} onDemo={() => void demo()} />
      <section className="panel history-panel" aria-labelledby="history-title"><div className="section-heading"><div><p className="eyebrow">SAVED ANALYSES</p><h2 id="history-title">Project history</h2></div><button className="button subtle" disabled={historyLoading || Boolean(busy)} onClick={() => void refreshHistory()}>Refresh</button></div>
        {historyLoading && <p className="loading-inline" role="status"><span className="spinner" />Loading project history…</p>}
        {historyError && <p className="notice error" role="alert">{historyError}</p>}
        {!historyLoading && !historyError && projects.length === 0 && <div className="history-empty"><span className="empty-glyph" aria-hidden="true">⌘</span><strong>No repositories yet</strong><p className="muted small">Upload a ZIP to save your first analysis. Your projects will appear here.</p></div>}
        <ul className="project-list">{projects.map(project => <li key={project.id} className={result?.id === project.id ? 'selected' : ''}><div className="project-row"><button className="project-open" disabled={Boolean(busy)} onClick={() => void loadProject(project)} aria-pressed={result?.id === project.id}><span className="project-icon" aria-hidden="true">PY</span><span><strong>{project.name}</strong><time dateTime={project.created_at}>{new Date(project.created_at).toLocaleString()}</time></span></button><button className="button subtle delete-link" disabled={Boolean(busy)} onClick={() => setConfirmDelete(project.id)} aria-label={`Delete ${project.name}`}>Delete</button></div>{confirmDelete === project.id && <div className="delete-confirm"><p>Delete <strong>{project.name}</strong> and its saved analysis? This cannot be undone.</p><div className="button-row"><button className="button danger" disabled={Boolean(busy)} onClick={() => void remove(project)}>Confirm delete</button><button className="button secondary" disabled={Boolean(busy)} onClick={() => setConfirmDelete(null)}>Keep project</button></div></div>}</li>)}</ul>
      </section>
    </div>
    <div className="action-messages">{error && <p className="notice error" role="alert">{error}</p>}{success && <p className="notice success" role="status">{success}</p>}{busy && busy !== 'upload' && <p className="loading-inline" role="status"><span className="spinner" />{busy === 'demo' ? 'Analysing the demo project…' : busy === 'delete' ? 'Deleting project…' : 'Loading saved analysis…'}</p>}</div>
    {result ? <AnalysisDashboard key={result.id ?? 'demo'} result={result} /> : <section className="panel report-empty"><p className="eyebrow">READY WHEN YOU ARE</p><h2>Every repository has a story.</h2><p className="muted">Import a Python ZIP, open a saved project, or analyse the demo to uncover its health, complexity, and findings.</p></section>}
  </div>
}
