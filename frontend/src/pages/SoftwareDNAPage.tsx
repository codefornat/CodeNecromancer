import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { analyseDemo, errorMessage, getArchitecture, listProjects } from '../api/client'
import type { Architecture, ArchitectureResult, Project } from '../api/client'
import ModuleGraph from '../components/architecture/ModuleGraph'
import '../dashboard.css'
import '../dna.css'

function FileTree({ architecture, selected, onSelect }: { architecture: Architecture; selected: string | null; onSelect: (id: string) => void }) {
  function children(parent: string): ReactNode {
    const directories = architecture.directories.filter(path => path.slice(0, path.lastIndexOf('/') + 1) === parent)
    const files = architecture.files.filter(file => file.path.slice(0, file.path.lastIndexOf('/') + 1) === parent)
    return <ul>{directories.map(path => <li key={path}><details open><summary>{path.split('/').at(-1)}/</summary>{children(`${path}/`)}</details></li>)}{files.map(file => <li key={file.path}><button className={selected === file.path ? 'selected' : ''} onClick={() => onSelect(file.path)} title={file.path}><span aria-hidden="true">{file.kind === 'python' ? 'PY' : 'TXT'}</span>{file.path.split('/').at(-1)}</button></li>)}</ul>
  }
  return <section className="panel dna-tree"><p className="eyebrow">IMPORTED INVENTORY</p><h2>Repository files</h2><div className="dna-tree-scroll">{children('')}</div><p className="small muted">Imported files only. Source contents are not retained.</p></section>
}

function Inspector({ architecture, selected }: { architecture: Architecture; selected: string | null }) {
  const module = architecture.modules.find(item => item.id === selected)
  const file = architecture.files.find(item => item.path === selected)
  const externalName = selected?.startsWith('external:') ? selected.slice(9) : null
  const external = externalName ? architecture.external_references.filter(item => item.import_name === externalName) : []
  const incoming = architecture.internal_dependencies.filter(item => item.target === selected)
  const outgoing = architecture.internal_dependencies.filter(item => item.source === selected)
  const refs = architecture.external_references.filter(item => item.source === selected)
  const unresolved = architecture.unresolved_imports.filter(item => item.source === selected)
  const display = (value: number | null) => value === null ? 'Unavailable' : value.toLocaleString()
  return <section className="panel dna-inspector"><p className="eyebrow">EVIDENCE INSPECTOR</p><h2>{module?.module ?? file?.path ?? externalName ?? 'Select a node or file'}</h2>
    {!selected && <p className="muted small">Click a graph node, module search result, or file to inspect its measured relationships.</p>}
    {file && <p className="small muted mono">{file.path} · {file.size_bytes.toLocaleString()} bytes</p>}
    {module && <><div className="severity-summary"><span className={`severity ${module.severity}`}>{module.severity === 'none' ? 'No file findings' : `${module.severity} severity`}</span>{module.cycle_group !== null && <span className="severity high">Cycle group {module.cycle_group + 1}</span>}{module.isolated && <span className="tag">Isolated</span>}</div>
      {!module.parseable && <p className="notice error">Source could not be parsed. AST counts and outgoing imports are unavailable.</p>}
      <dl className="signal-list">{[['Functions', module.functions], ['Classes', module.classes], ['Total complexity', module.complexity_total], ['Maximum function complexity', module.complexity_max], ['File findings', module.finding_count], ['Incoming modules', module.incoming], ['Outgoing internal modules', module.outgoing], ['External references', module.external_count], ['Unresolved imports', module.unresolved_count]].map(([name, value]) => <div key={String(name)}><dt>{name}</dt><dd>{display(value as number | null)}</dd></div>)}</dl>
      <p className="small muted">Findings by severity: {Object.entries(module.findings_by_severity).map(([severity, count]) => `${severity}: ${count}`).join(', ') || 'None'}.</p>
      <details className="report-details" open><summary>Internal import evidence ({incoming.length + outgoing.length})</summary>{[...outgoing.map(edge => ({ ...edge, direction: 'Imports' })), ...incoming.map(edge => ({ ...edge, direction: 'Imported by' }))].map((edge, index) => <p key={index}><strong>{edge.direction}</strong> <code>{edge.direction === 'Imports' ? edge.target : edge.source}</code><br />{edge.source}:{edge.line} → {edge.import_name}{edge.circular ? ' · cycle' : ''}</p>)}{!incoming.length && !outgoing.length && <p>No confirmed internal dependencies.</p>}</details>
      <details className="report-details"><summary>External references ({refs.length})</summary>{refs.map((ref, index) => <p key={index}><code>{ref.import_name}</code> · line {ref.line}<br />{ref.reason}</p>)}{!refs.length && <p>No external references recorded.</p>}</details>
      <details className="report-details" open={unresolved.length > 0}><summary>Unresolved imports ({unresolved.length})</summary>{unresolved.map((ref, index) => <p key={index}><code>{ref.import_name}</code> · line {ref.line}<br />{ref.reason}</p>)}{!unresolved.length && <p>No unresolved imports recorded.</p>}</details>
    </>}
    {file && !module && <p className="small muted">Metadata file. Python AST metrics do not apply.</p>}
    {externalName && <><p className="small muted">External import reference. Package installation, version, and runtime resolution are unverified.</p>{external.map((ref, index) => <p className="small dna-reference" key={index}><code>{ref.source}:{ref.line}</code></p>)}</>}
  </section>
}

function ArchitectureView({ architecture }: { architecture: Architecture }) {
  const [search, setSearch] = useState('')
  const [internal, setInternal] = useState(true)
  const [external, setExternal] = useState(true)
  const [selected, setSelected] = useState<string | null>(null)
  const summary = architecture.summary
  const matches = architecture.modules.filter(item => `${item.module ?? ''} ${item.file}`.toLowerCase().includes(search.trim().toLowerCase()))
  const cards = [['Imported files', summary.files], ['Python modules', summary.modules], ['Internal links', summary.internal_dependencies], ['External references', summary.external_references], ['Cycle groups', summary.cycles], ['Isolated modules', summary.isolated_modules]] as const
  return <>
    <div className="metric-grid dna-summary">{cards.map(([name, count]) => <div className="panel metric" key={name}><span>{name}</span><strong>{count.toLocaleString()}</strong></div>)}</div>
    <section className="panel dna-map"><div className="section-heading"><div><p className="eyebrow">STATIC MODULE MAP</p><h2>Dependencies in view</h2></div><span className="tag">AST evidence</span></div>
      <div className="dna-filters"><label className="field">Search modules<input type="search" placeholder="Module identifier or file path…" value={search} onChange={event => setSearch(event.target.value)} /></label><label><input type="checkbox" checked={internal} onChange={event => setInternal(event.target.checked)} />Internal links</label><label><input type="checkbox" checked={external} onChange={event => setExternal(event.target.checked)} />External references</label></div>
      <ModuleGraph key={`${search}:${internal}:${external}`} architecture={architecture} search={search} internal={internal} external={external} selected={selected} onSelect={setSelected} />
      <p className="small muted">Unresolved imports are listed separately, not drawn as confirmed links. Internal modules remain visible when internal links are hidden.</p>
      {search && <div className="dna-search-results" aria-label="Matching modules">{matches.length ? matches.map(item => <button className="button secondary" key={item.id} onClick={() => setSelected(item.id)}>{item.module ?? item.file}</button>) : <p className="small muted">No internal modules match.</p>}</div>}
    </section>
    <div className="dna-details"><FileTree architecture={architecture} selected={selected} onSelect={setSelected} /><Inspector architecture={architecture} selected={selected} /></div>
    <section className="panel dna-evidence"><h2>Circular dependencies</h2>{architecture.cycles.length ? architecture.cycles.map((group, index) => <div className="dna-cycle" key={index}><strong>Cycle group {index + 1}</strong><p className="small muted">These modules form a strongly connected component; each can reach the others through static internal imports.</p><div className="button-row">{group.map(id => <button key={id} className="button secondary" onClick={() => setSelected(id)}>{architecture.modules.find(item => item.id === id)?.module ?? id}</button>)}</div></div>) : <p className="small muted">No cycles were detected in the confirmed internal import graph.</p>}
      <details className="report-details"><summary>Unresolved import evidence ({summary.unresolved_imports})</summary>{architecture.unresolved_imports.map((ref, index) => <p key={index}><code>{ref.source}:{ref.line}</code> → <code>{ref.import_name}</code><br />{ref.reason}</p>)}{!summary.unresolved_imports && <p>No unresolved static imports were recorded.</p>}</details>
      <details className="report-details"><summary>Analysis scope & limitations</summary>{architecture.notes.map(note => <p key={note}>{note}</p>)}</details>
    </section>
  </>
}

function RepositoryArchitecture({ id }: { id: string }) {
  const [result, setResult] = useState<ArchitectureResult | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    let cancelled = false
    const request = id === 'demo' ? analyseDemo().then(data => ({ name: data.name, available: Boolean(data.analysis.architecture), architecture: data.analysis.architecture ?? null, message: 'Demo architecture is generated from bundled Python files.' })) : getArchitecture(id)
    request.then(data => { if (!cancelled) setResult(data) }).catch(err => { if (!cancelled) setError(errorMessage(err)) }).finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [id])
  if (loading) return <p className="loading-inline" role="status"><span className="spinner" />Loading architecture evidence…</p>
  if (error) return <p className="notice error" role="alert">{error}</p>
  if (!result) return null
  return <><div className="report-heading"><div><p className="eyebrow">SOFTWARE DNA REPORT</p><h2>{result.name}</h2><p className="small muted">{id === 'demo' ? 'Bundled multi-module demo · not saved to project history' : result.available ? 'Architecture stored with the imported analysis' : 'Older analysis · architecture was not recorded'}</p></div></div>{result.available && result.architecture ? <ArchitectureView architecture={result.architecture} /> : <section className="panel report-empty"><h2>Architecture unavailable</h2><p className="muted">{result.message}</p><Link className="button primary" to="/dashboard">Reimport repository</Link></section>}</>
}

export default function SoftwareDNAPage() {
  const [projects, setProjects] = useState<Project[]>([])
  const [selected, setSelected] = useState('demo')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let cancelled = false
    listProjects().then(data => { if (!cancelled) { setProjects(data); setError('') } }).catch(err => { if (!cancelled) setError(errorMessage(err)) }).finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [revision])
  return <div className="autopsy-dashboard"><header className="dashboard-heading"><div><p className="eyebrow">CODENECROMANCER / ARCHITECTURE</p><h1>Software DNA<span className="heading-dot">.</span></h1><p className="muted">Explore the modules, relationships, and structural risks in your Python repository.</p></div><Link className="button secondary" to="/dashboard">Code Autopsy</Link></header>
    <section className="panel dna-selector"><label className="field">Repository<select value={selected} onChange={event => setSelected(event.target.value)}><option value="demo">Intentionally flawed demo</option>{projects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><button className="button secondary" disabled={loading} onClick={() => { setLoading(true); setRevision(value => value + 1) }}>Refresh</button>{loading && <span className="small muted" role="status">Loading saved repositories…</span>}</section>
    {error && <p className="notice error planner-notice" role="alert">Project history: {error}</p>}
    {!loading && !error && !projects.length && <p className="small muted dna-empty">No saved repositories yet. Explore the demo or <Link to="/dashboard">import a Python ZIP</Link>.</p>}
    <RepositoryArchitecture key={`${selected}:${revision}`} id={selected} />
  </div>
}
