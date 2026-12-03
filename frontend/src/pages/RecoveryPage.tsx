import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, errorMessage, generateRecoveryPlan, getAIAvailability, getRecoveryPlan, listProjects, saveRecoveryProgress } from '../api/client'
import type { AIAvailability, Project, RecoveryPlan } from '../api/client'
import '../dashboard.css'

const sourceLabel = (source: string) => source === 'ai' ? 'AI-prioritized' : source === 'mixed' ? 'AI + rule-based' : 'Rule-based'

function RepositoryPlanner({ project }: { project: Project }) {
  const [plan, setPlan] = useState<RecoveryPlan | null>(null)
  const [loading, setLoading] = useState(true)
  const [generating, setGenerating] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  useEffect(() => {
    let cancelled = false
    getRecoveryPlan(project.id).then(data => { if (!cancelled) setPlan(data) }).catch(err => {
      if (!cancelled && !(err instanceof ApiError && err.status === 404 && err.message === 'No recovery plan yet')) setError(errorMessage(err))
    }).finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [project.id])

  async function generate() {
    setGenerating(true)
    setError('')
    setMessage('')
    try {
      setPlan(await generateRecoveryPlan(project.id))
      setMessage('Resurrection plan saved. Review the suggested actions before working through the checklist.')
    } catch (err) { setError(errorMessage(err)) }
    finally { setGenerating(false) }
  }

  async function toggle(id: string, checked: boolean) {
    if (!plan) return
    setSaving(true)
    setError('')
    setMessage('')
    const ids = checked ? [...plan.completed_ids, id] : plan.completed_ids.filter(value => value !== id)
    try { setPlan(await saveRecoveryProgress(project.id, plan.id, ids)); setMessage('Checklist progress saved.') }
    catch (err) { setError(errorMessage(err)) }
    finally { setSaving(false) }
  }

  const completed = plan?.completed_ids.length ?? 0
  const total = plan?.recommendations.length ?? 0
  const busy = loading || generating || saving
  return <div aria-busy={busy}>
    <section className="panel planner-actions"><div><p className="eyebrow">SELECTED REPOSITORY</p><h2>{project.name}</h2><p className="muted small">Generate a new saved plan from this repository’s existing static findings.</p></div><button className="button primary" disabled={busy} onClick={() => void generate()}>{generating ? 'Generating plan…' : 'Generate Resurrection Plan'}</button></section>
    {loading && <p className="loading-inline" role="status"><span className="spinner" />Loading saved plan…</p>}
    {generating && <p className="loading-inline" role="status"><span className="spinner" />Prioritizing findings. If Ollama cannot respond, the planner will use deterministic rules.</p>}
    {error && <p className="notice error planner-notice" role="alert">{error}</p>}
    {message && <p className="notice success planner-notice" role="status">{message}</p>}
    {!loading && !plan && <section className="panel report-empty planner-notice"><p className="eyebrow">YOUR RECOVERY ROADMAP</p><h2>No plan generated yet</h2><p className="muted">Generate a plan to turn measured findings into a prioritized checklist. No repository code will be changed.</p></section>}
    {plan && <>
      <section className="panel planner-progress"><div className="section-heading"><div><p className="eyebrow">RECOVERY CHECKLIST</p><h2>{completed} / {total} actions checked</h2></div><span className="tag">{sourceLabel(plan.source)}</span></div><progress value={completed} max={total || 1} aria-label={`${completed} of ${total} recovery actions checked`} /><p className="small muted">Self-reported progress, not verified repairs. {total > 0 ? `${Math.round(completed / total * 100)}% checked.` : 'No findings require recommendations.'}</p><p className="small muted">Saved {new Date(plan.created_at).toLocaleString()}{plan.model ? ` · ${plan.model}` : ''}</p><p className="small muted planner-note">{plan.note}</p><p className="small muted">A new plan starts a new checklist; previous plans remain stored.</p></section>
      <div className="recommendation-list">{plan.recommendations.map(item => <article className={`panel recommendation ${plan.completed_ids.includes(item.id) ? 'checked' : ''}`} key={item.id}>
        <div className="recommendation-heading"><label className="checklist-label"><input type="checkbox" checked={plan.completed_ids.includes(item.id)} disabled={busy} onChange={event => void toggle(item.id, event.target.checked)} /><span>{item.explanation}</span></label><span className="tag">{sourceLabel(item.source)}</span></div>
        <div className="severity-summary"><span className={`severity ${item.priority}`}>{item.priority} priority</span><span className={`severity ${item.related_finding.severity}`}>{item.related_finding.severity} severity</span><span className="severity">{item.estimated_difficulty} · estimated</span></div>
        <dl className="recommendation-body"><div><dt>Suggested remediation</dt><dd>{item.suggested_remediation}</dd></div><div><dt>Expected benefit</dt><dd>{item.expected_benefit}</dd></div><div><dt>Related finding #{item.finding_index + 1} · {item.related_finding.category.replaceAll('_', ' ')}</dt><dd>{item.affected_files.length ? item.affected_files.map(file => <code key={file}>{file}{item.related_finding.line === null ? '' : `:${item.related_finding.line}`}</code>) : 'Repository-wide · no specific file recorded'}</dd></div></dl>
      </article>)}</div>
    </>}
  </div>
}

export default function RecoveryPage() {
  const [projects, setProjects] = useState<Project[]>([])
  const [selected, setSelected] = useState('')
  const [availability, setAvailability] = useState<AIAvailability | null>(null)
  const [statusError, setStatusError] = useState('')
  const [statusLoading, setStatusLoading] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    let cancelled = false
    listProjects().then(data => { if (!cancelled) { setProjects(data); setSelected(current => data.some(item => item.id === current) ? current : data[0]?.id ?? '') } }).catch(err => { if (!cancelled) setError(errorMessage(err)) }).finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [])

  useEffect(() => {
    let cancelled = false
    getAIAvailability().then(data => { if (!cancelled) { setAvailability(data); setStatusError('') } }).catch(err => { if (!cancelled) { setAvailability(null); setStatusError(errorMessage(err)) } }).finally(() => { if (!cancelled) setStatusLoading(false) })
    return () => { cancelled = true }
  }, [refreshKey])

  const project = projects.find(item => item.id === selected)
  return <div className="autopsy-dashboard"><header className="dashboard-heading"><div><p className="eyebrow">CODENECROMANCER / AI RECOVERY</p><h1>Resurrection Planner<span className="heading-dot">.</span></h1><p className="muted">A practical recovery roadmap, grounded in your analysis findings.</p></div><Link className="button secondary" to="/dashboard">Open Code Autopsy</Link></header>
    <section className="panel planner-controls"><label className="field">Repository<select value={selected} disabled={loading || !projects.length} onChange={event => setSelected(event.target.value)}>{!projects.length && <option value="">No saved repositories</option>}{projects.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label><div className="availability"><strong>{statusLoading || (!availability && !statusError) ? 'Checking Ollama…' : availability?.available ? 'Ollama model available' : availability ? 'Rule-based fallback ready' : 'AI availability unknown'}</strong><p className="muted small">{statusError || (availability ? `${availability.model} · ${availability.reason}` : 'Checking the local model service.')}</p><button className="button subtle" disabled={statusLoading} onClick={() => { setStatusLoading(true); setRefreshKey(value => value + 1) }}>Refresh AI status</button></div></section>
    {loading && <p className="loading-inline" role="status">Loading repositories…</p>}{error && <p className="notice error planner-notice" role="alert">{error}</p>}
    {!loading && !error && !projects.length && <section className="panel report-empty planner-notice"><h2>Import a repository to begin</h2><p className="muted">Saved project analyses provide the evidence for your recovery plan.</p><Link className="button primary" to="/dashboard">Import a repository</Link></section>}
    {project && <RepositoryPlanner key={project.id} project={project} />}
  </div>
}
