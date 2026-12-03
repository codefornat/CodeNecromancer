import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { downloadResurrectionReport, errorMessage, getComparison, getVersions, listProjects, runResurrectionDemo, uploadProject } from '../api/client'
import type { ComparisonResult, Finding, MetricChange, Project, VersionHistory } from '../api/client'
import UploadPanel from '../components/analysis/UploadPanel'
import '../dashboard.css'
import '../resurrection.css'

const label = (value: string) => value.replaceAll('_', ' ')
const display = (value: number | boolean | null) => value === null ? 'Unavailable' : typeof value === 'boolean' ? value ? 'Present' : 'Absent' : value.toLocaleString(undefined, { maximumFractionDigits: 2 })
const delta = (metric: MetricChange) => metric.delta === null ? 'Not comparable' : `${metric.delta > 0 ? '+' : ''}${display(metric.delta)}`

function FindingRows({ rows }: { rows: { finding: Finding; note: string }[] }) {
  return <div className="table-scroll resurrection-findings" tabIndex={0} role="region" aria-label="Finding evidence"><table className="data-table"><thead><tr><th scope="col">Finding / location</th><th scope="col">Remediation & evidence</th></tr></thead><tbody>{rows.map(({ finding, note }, index) => <tr key={index}><td><span className={`severity ${finding.severity}`}>{finding.severity} · {label(finding.category)}</span><p>{finding.explanation}</p><code>{finding.file ?? 'Repository-wide'}{finding.line === null ? '' : `:${finding.line}`}</code></td><td>{finding.remediation}<span className="cell-note">{note}</span></td></tr>)}</tbody></table></div>
}

function ComparisonReport({ result }: { result: ComparisonResult }) {
  const [downloading, setDownloading] = useState(false)
  const [error, setError] = useState('')
  const data = result.comparison
  const [filter, setFilter] = useState('resolved')
  async function download(format: 'json' | 'markdown') {
    setDownloading(true)
    setError('')
    try { await downloadResurrectionReport(result.original.id, result.recovered.id, format) }
    catch (err) { setError(errorMessage(err)) }
    finally { setDownloading(false) }
  }
  if (!data.available || !data.score || !data.categories || !data.metrics || !data.files || !data.findings) return <section className="panel report-empty"><h2>Comparison unavailable</h2><p className="muted">{data.message}</p><Link className="button primary" to="/dashboard">Reimport original repository</Link></section>
  const findings = data.findings
  const rows = filter === 'resolved' ? findings.resolved.map(item => ({ finding: item.finding, note: item.reason === 'file_removed' ? 'File removed; this does not prove a repair.' : 'No longer reported under the same finding identity.' })) : filter === 'persistent' ? findings.persistent.map(item => ({ finding: item.after, note: `Matched original line ${item.before.line ?? 'not applicable'} to recovered line ${item.after.line ?? 'not applicable'}; matching does not rely on line numbers.` })) : filter === 'new' ? findings.new.map(finding => ({ finding, note: 'New finding in the recovered snapshot.' })) : findings.unverifiable.map(item => ({ finding: item.finding, note: `${item.side} snapshot: ${item.reason}` }))
  return <section className="resurrection-report" aria-label="Verified static comparison">
    <div className="report-heading"><div><p className="eyebrow">VERIFIED STATIC COMPARISON</p><h2>{result.original.name} → {result.recovered.name}</h2><p className="muted small">Analysis snapshots are immutable. Checklist completion does not affect these measurements.</p></div><span className="tag">Static evidence only</span></div>
    <div className="resurrection-scores">{[['Before', data.score.before], ['After', data.score.after]].map(([name, value]) => <section className="panel resurrection-score" key={String(name)}><p className="eyebrow">{name} HEALTH SCORE</p><strong>{display(value as number | null)}<small>/ 100</small></strong><div className="score-track"><span style={{ width: `${typeof value === 'number' ? value : 0}%` }} /></div></section>)}<section className={`panel resurrection-score change-${data.score.status}`}><p className="eyebrow">COMPARABLE DIFFERENCE</p><strong>{delta(data.score)}</strong><span>{label(data.score.status)}</span>{data.score.reason && <p className="small muted">{data.score.reason}</p>}</section></div>
    <section className="panel resurrection-section"><h2>Category comparison</h2><p className="small muted">Purple: original · green: recovered. Unavailable categories remain distinct from zero scores.</p><div className="resurrection-categories">{Object.entries(data.categories).map(([key, metric]) => <div key={key}><div className="category-top"><strong>{label(key)}</strong><span className={`change-${metric.status}`}>{delta(metric)}</span></div>{[['Before', metric.before], ['After', metric.after]].map(([side, value]) => <div className="comparison-bar" key={String(side)}><span>{side}</span><div className={`score-track ${side === 'After' ? 'after' : ''}`}><span style={{ width: `${typeof value === 'number' ? value : 0}%` }} /></div><span>{display(value as number | null)}</span></div>)}{metric.reason && <p className="small muted">{metric.reason}</p>}</div>)}</div></section>
    <section className="panel resurrection-section"><h2>Measured changes</h2><div className="table-scroll" tabIndex={0} role="region" aria-label="Metric comparison"><table className="data-table"><thead><tr><th scope="col">Metric</th><th scope="col">Before</th><th scope="col">After</th><th scope="col">Change</th></tr></thead><tbody>{Object.entries(data.metrics).map(([key, metric]) => <tr key={key}><td>{label(key)}</td><td>{display(metric.before)}</td><td>{display(metric.after)}</td><td className={`change-${metric.status}`}>{typeof metric.before === 'boolean' && metric.available ? label(metric.status) : delta(metric)}<span className="cell-note">{metric.reason ?? label(metric.status)}</span></td></tr>)}</tbody></table></div><p className="small muted">Lower complexity totals can reflect removed code. Test presence does not establish coverage or passing tests. Cycle counts describe the observed static graph.</p></section>
    <section className="panel resurrection-section"><div className="section-heading"><h2>Finding reconciliation</h2><span className="tag">Stable symbol matching</span></div>{!findings.available && <p className="notice error">{findings.reason}</p>}<div className="button-row" role="group" aria-label="Finding status">{(['resolved', 'persistent', 'new', 'unverifiable'] as const).map(key => <button className={`button ${filter === key ? 'primary' : 'secondary'}`} key={key} aria-pressed={filter === key} onClick={() => setFilter(key)}>{label(key)} ({findings[key].length})</button>)}</div>{rows.length ? <FindingRows rows={rows} /> : <p className="empty-inline">No {filter} findings to show.</p>}</section>
    <section className="panel resurrection-section"><h2>File change summary</h2>{!data.files.available && <p className="notice error">{data.files.reason}</p>}<div className="resurrection-files">{(['added', 'removed', 'modified', 'unchanged'] as const).map(key => <details className="report-details" key={key}><summary>{label(key)} · {data.files![key].length}</summary>{data.files![key].map(path => <p key={path}><code>{path}</code></p>)}</details>)}</div><p className="small muted">SHA-256 compares exact bytes. Renamed files appear as added and removed; file deletion is not a verified repair.</p></section>
    <section className="panel resurrection-section"><h2>Download resurrection report</h2><p className="small muted">Exports replace private paths with file aliases and omit repository names, symbol names, source, hashes, and original finding text.</p><div className="button-row"><button className="button secondary" disabled={downloading} onClick={() => void download('markdown')}>Download Markdown</button><button className="button secondary" disabled={downloading} onClick={() => void download('json')}>Download JSON</button></div>{error && <p className="notice error" role="alert">{error}</p>}<details className="report-details"><summary>Verification scope & limitations</summary>{data.limitations.map(limit => <p key={limit}>{limit}</p>)}</details></section>
  </section>
}

export default function VerifiedResurrectionPage() {
  const [projects, setProjects] = useState<Project[]>([])
  const [original, setOriginal] = useState('')
  const [recovered, setRecovered] = useState('')
  const [history, setHistory] = useState<VersionHistory | null>(null)
  const [historyError, setHistoryError] = useState('')
  const [result, setResult] = useState<ComparisonResult | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [progress, setProgress] = useState(0)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const controller = useRef<AbortController | null>(null)
  const alive = useRef(true)

  useEffect(() => {
    const abort = new AbortController()
    controller.current = abort
    alive.current = true
    listProjects().then(data => { if (alive.current) { setProjects(data); setOriginal(data[0]?.id ?? '') } }).catch(err => { if (alive.current) setError(errorMessage(err)) }).finally(() => { if (alive.current) setLoading(false) })
    return () => { alive.current = false; abort.abort() }
  }, [])
  useEffect(() => {
    if (!original) return
    let cancelled = false
    getVersions(original).then(data => { if (!cancelled) setHistory(data) }).catch(err => { if (!cancelled) setHistoryError(errorMessage(err)) })
    return () => { cancelled = true }
  }, [original])

  async function refreshProjects() {
    const data = await listProjects()
    if (alive.current) setProjects(data)
  }
  async function upload(file: File, name: string): Promise<boolean> {
    if (!original) return false
    setBusy('upload'); setError(''); setSuccess(''); setProgress(0)
    let saved = false
    try {
      const version = await uploadProject(file, name, value => { if (alive.current) setProgress(value) }, controller.current!.signal, original)
      saved = true
      if (!alive.current) return true
      setRecovered(version.id)
      setHistory(await getVersions(original))
      setResult(await getComparison(original, version.id))
      await refreshProjects()
      if (alive.current) setSuccess('Recovered version saved and compared using the static analysis engine.')
      return true
    } catch (err) { if (alive.current) setError(`${saved ? 'Version saved; refresh history to reopen its comparison. ' : ''}${errorMessage(err)}`); return saved }
    finally { if (alive.current) setBusy('') }
  }
  async function demo() {
    setBusy('demo'); setError(''); setSuccess('')
    try {
      const data = await runResurrectionDemo()
      if (!alive.current) return
      setHistory(null); setHistoryError(''); setOriginal(data.original.id); setRecovered(data.recovered.id); setResult(data)
      await refreshProjects()
      if (alive.current) setSuccess('Both demo versions were securely imported, analysed, saved, and compared. No demo code or tests were executed.')
    } catch (err) { if (alive.current) setError(errorMessage(err)) }
    finally { if (alive.current) setBusy('') }
  }
  async function compare() {
    setBusy('compare'); setError(''); setSuccess('')
    try { const data = await getComparison(original, recovered); if (alive.current) setResult(data) }
    catch (err) { if (alive.current) setError(errorMessage(err)) }
    finally { if (alive.current) setBusy('') }
  }
  async function refreshHistory() {
    setBusy('history'); setHistoryError('')
    try { await refreshProjects(); if (original) { const data = await getVersions(original); if (alive.current) setHistory(data) } }
    catch (err) { if (alive.current) setHistoryError(errorMessage(err)) }
    finally { if (alive.current) setBusy('') }
  }
  const ready = history?.versions.find(item => item.id === original)?.snapshot_available ?? false
  return <div className="autopsy-dashboard"><header className="dashboard-heading"><div><p className="eyebrow">CODENECROMANCER / VERIFIED RESURRECTION</p><h1>Verified Resurrection<span className="heading-dot">.</span></h1><p className="muted">Compare original and recovered snapshots. Verify measurable static changes.</p></div><Link className="button secondary" to="/dashboard">Import an original</Link></header>
    <section className="panel resurrection-selector"><label className="field">Original repository<select value={original} disabled={loading || Boolean(busy)} onChange={event => { setOriginal(event.target.value); setRecovered(''); setHistory(null); setHistoryError(''); setResult(null); setError(''); setSuccess('') }}>{!projects.length && <option value="">No saved repositories</option>}{projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}</select></label><button className="button secondary" disabled={loading || Boolean(busy)} onClick={() => void refreshHistory()}>Refresh history</button></section>
    {loading && <p className="loading-inline" role="status">Loading repositories…</p>}
    {!loading && !projects.length && <p className="small muted resurrection-section">Import an original repository in Code Autopsy, or run the full comparison demo below.</p>}
    {original && !history && !historyError && <p className="loading-inline" role="status">Loading version history…</p>}
    {historyError && <p className="notice error resurrection-section" role="alert">{historyError}</p>}
    {history && !ready && <p className="notice error resurrection-section">This original lacks comparison hashes and stable finding metadata. Reimport it in Code Autopsy before uploading a recovered version.</p>}
    <div className="workspace-grid resurrection-section"><UploadPanel busy={Boolean(busy)} uploading={busy === 'upload'} progress={progress} onUpload={upload} onDemo={() => void demo()} title="Upload an improved version" demoLabel="Run full comparison demo" uploadEnabled={ready} />
      <section className="panel"><p className="eyebrow">IMMUTABLE SNAPSHOTS</p><h2>Recovery timeline</h2><p className="small muted">Each uploaded version preserves its analysis. Checklist progress remains separate and self-reported.</p><ol className="resurrection-timeline">{history?.versions.map((version, index) => <li key={version.id}><button disabled={Boolean(busy)} className={recovered === version.id ? 'selected' : ''} onClick={() => setRecovered(version.id)}><span className="eyebrow">SNAPSHOT {index + 1}{version.id === original ? ' · ORIGINAL SELECTION' : ''}</span><strong>{version.name}</strong><time dateTime={version.created_at}>{new Date(version.created_at).toLocaleString()}</time><span>Health {version.health_score} / 100 · {version.snapshot_available ? 'Comparison metadata available' : 'Reimport required'}</span><span>{version.parent_id ? `Parent snapshot ${history.versions.findIndex(item => item.id === version.parent_id) + 1 || 'deleted'}` : 'Root or parent no longer available'}</span></button></li>)}</ol>{history && <><label className="field">Version to compare<select value={recovered} disabled={Boolean(busy)} onChange={event => setRecovered(event.target.value)}><option value="">Select a saved snapshot</option>{history.versions.map(version => <option key={version.id} value={version.id}>{version.name}</option>)}</select></label><button className="button primary resurrection-section" disabled={!original || !recovered || Boolean(busy)} onClick={() => void compare()}>Compare selected snapshots</button></>}</section>
    </div>
    {error && <p className="notice error resurrection-section" role="alert">{error}</p>}{success && <p className="notice success resurrection-section" role="status">{success}</p>}{busy && busy !== 'upload' && <p className="loading-inline" role="status"><span className="spinner" />{busy === 'demo' ? 'Importing and analysing both demo versions…' : 'Loading snapshot evidence…'}</p>}
    {result ? <ComparisonReport key={`${result.original.id}:${result.recovered.id}`} result={result} /> : <section className="panel report-empty resurrection-section"><h2>Evidence before claims.</h2><p className="muted">Upload an improved version, compare saved snapshots, or run the demo. No improvements are assumed before both analyses are compared.</p></section>}
  </div>
}
