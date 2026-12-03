import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { AnalysisResult, Finding } from '../../api/client'

const labels: Record<string, string> = {
  syntax: 'Syntax', code_quality: 'Code quality', complexity: 'Complexity',
  documentation: 'Documentation', dependency_hygiene: 'Dependency manifest', test_presence: 'Test presence',
}
const descriptions: Record<string, string> = {
  syntax: 'Python files that parse successfully', code_quality: 'Functions at most 50 physical lines',
  complexity: 'Functions with estimated complexity ≤ 10', documentation: 'README and definition docstrings',
  dependency_hygiene: 'Manifest presence only; no vulnerability check', test_presence: 'Filename presence only; tests were not run',
}
const severityOrder = ['critical', 'high', 'medium', 'low', 'info']
const label = (value: string) => labels[value] ?? value.replaceAll('_', ' ')
const number = (value: number) => value.toLocaleString(undefined, { maximumFractionDigits: 2 })

function Findings({ findings }: { findings: Finding[] }) {
  const [search, setSearch] = useState('')
  const [severity, setSeverity] = useState('all')
  const [category, setCategory] = useState('all')
  const [page, setPage] = useState(0)
  const severities = [...new Set(findings.map(item => item.severity))].sort((a, b) => {
    const rank = (value: string) => severityOrder.indexOf(value) < 0 ? 99 : severityOrder.indexOf(value)
    return rank(a) - rank(b) || a.localeCompare(b)
  })
  const categories = [...new Set(findings.map(item => item.category))].sort()
  const query = search.trim().toLowerCase()
  const filtered = findings.filter(item => (severity === 'all' || item.severity === severity) && (category === 'all' || item.category === category) && [item.file ?? 'Repository', item.line ?? '', item.explanation, item.remediation, item.category].join(' ').toLowerCase().includes(query))
  const ordered = severities.flatMap(level => filtered.filter(item => item.severity === level))
  const pageSize = 25
  const pageItems = ordered.slice(page * pageSize, (page + 1) * pageSize)

  return <section className="panel findings-panel" aria-labelledby="findings-title">
    <div className="section-heading"><div><p className="eyebrow">DIAGNOSIS</p><h2 id="findings-title">Findings <span className="count">{findings.length}</span></h2></div><span className="muted small">Grouped by severity</span></div>
    {findings.length > 0 ? <>
      <div className="severity-summary">{severities.map(level => <span key={level} className={`severity ${level}`}>{level} <b>{findings.filter(item => item.severity === level).length}</b></span>)}</div>
      <div className="finding-filters">
        <label className="field">Search findings<input type="search" placeholder="File, explanation, or remediation…" value={search} onChange={event => { setSearch(event.target.value); setPage(0) }} /></label>
        <label className="field">Severity<select value={severity} onChange={event => { setSeverity(event.target.value); setPage(0) }}><option value="all">All severities</option>{severities.map(level => <option key={level} value={level}>{level}</option>)}</select></label>
        <label className="field">Category<select value={category} onChange={event => { setCategory(event.target.value); setPage(0) }}><option value="all">All categories</option>{categories.map(value => <option key={value} value={value}>{label(value)}</option>)}</select></label>
      </div>
      <p className="small muted" role="status">{filtered.length} of {findings.length} findings match</p>
      {filtered.length === 0 && <div className="empty-inline">No matching findings. Try a different search or filter.</div>}
      {severities.map(level => {
        const rows = pageItems.filter(item => item.severity === level)
        if (!rows.length) return null
        return <div className="table-scroll" key={level} tabIndex={0} role="region" aria-label={`${level} severity findings`}><table className="data-table findings-table"><caption><span className={`severity ${level}`}>{level}</span></caption><thead><tr><th scope="col">Location</th><th scope="col">Finding</th><th scope="col">Remediation</th></tr></thead><tbody>{rows.map((item, index) => <tr key={`${item.file}:${item.line}:${index}`}><td><code>{item.file ?? 'Repository-wide'}</code><span className="cell-note">{item.line === null ? 'No line reference' : `Line ${item.line}`}</span></td><td><span className="category-label">{label(item.category)}</span>{item.explanation}</td><td className="remediation">{item.remediation}</td></tr>)}</tbody></table></div>
      })}
      {filtered.length > pageSize && <div className="pagination"><button className="button secondary" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button><span className="small muted">Page {page + 1} of {Math.ceil(filtered.length / pageSize)}</span><button className="button secondary" disabled={(page + 1) * pageSize >= filtered.length} onClick={() => setPage(page + 1)}>Next</button></div>}
    </> : <div className="empty-inline">No findings were reported by the available static checks.</div>}
  </section>
}

export default function AnalysisDashboard({ result }: { result: AnalysisResult }) {
  const { metrics, score, findings } = result.analysis
  const complexity = metrics.complexities
  const maximum = complexity.length ? complexity.reduce((max, item) => Math.max(max, item.value), 0) : null
  const average = complexity.length ? complexity.reduce((sum, item) => sum + item.value, 0) / complexity.length : null
  const circumference = 2 * Math.PI * 74
  const statistics = [
    ['Python files', metrics.python_file_count], ['Lines of code', metrics.lines_of_code],
    ['Functions', metrics.functions], ['Classes', metrics.classes], ['Syntax errors', metrics.syntax_errors],
  ] as const

  return <div className="report" aria-label={`Analysis for ${result.name}`}>
    <div className="report-heading"><div><p className="eyebrow">AUTOPSY REPORT</p><h2>{result.name}</h2><p className="muted small">{result.created_at ? `Imported ${new Date(result.created_at).toLocaleString()}` : 'Bundled demo · not saved to project history'}</p></div><span className="tag">Static Python analysis</span></div>
    <div className="score-grid">
      <section className="panel health-panel" aria-labelledby="health-title"><p className="eyebrow" id="health-title">SOFTWARE HEALTH</p>
        <div className="health-dial"><svg viewBox="0 0 180 180" aria-hidden="true"><circle cx="90" cy="90" r="74" className="dial-track" /><circle cx="90" cy="90" r="74" className="dial-value" strokeDasharray={circumference} strokeDashoffset={circumference * (1 - score.value / 100)} transform="rotate(-90 90 90)" /></svg><div className="dial-label"><strong>{number(score.value)}</strong><span>out of 100</span></div></div>
        <p className="health-description">Weighted score from measurable static checks.</p><span className="small muted">Unavailable categories are excluded and applicable weights are normalized.</span>
      </section>
      <section className="panel category-panel" aria-labelledby="category-title"><div className="section-heading"><h2 id="category-title">Category breakdown</h2><span className="small muted">Score / 100</span></div>
        {Object.entries(score.components).map(([key, value]) => <div className="category-row" key={key}><div className="category-top"><strong>{label(key)}</strong><span className="mono">{value === null ? 'Unavailable' : number(value)}</span></div><div className="score-track" role={value === null ? undefined : 'meter'} aria-label={`${label(key)} score`} aria-valuemin={value === null ? undefined : 0} aria-valuemax={value === null ? undefined : 100} aria-valuenow={value ?? undefined}><span style={{ width: `${value ?? 0}%` }} /></div><div className="category-note"><span>{descriptions[key]}</span><span>{value === null ? 'Excluded' : `${number((score.normalized_weights[key] ?? 0) * 100)}% weight`}</span></div></div>)}
      </section>
    </div>
    <div className="metric-grid">{statistics.map(([title, value]) => <div className={`panel metric ${title === 'Syntax errors' && value > 0 ? 'metric-alert' : ''}`} key={title}><span>{title}</span><strong>{number(value)}</strong></div>)}</div>
    <p className="small muted metric-footnote">Lines exclude blank and comment-only lines. Function, class, import, and complexity counts reflect parseable files.</p>
    <div className="details-grid">
      <section className="panel" aria-labelledby="signals-title"><p className="eyebrow">REPOSITORY SIGNALS</p><h2 id="signals-title">Documentation & readiness</h2><dl className="signal-list">
        <div><dt>README</dt><dd className={metrics.readme_present ? 'present' : 'absent'}>{metrics.readme_present ? 'Present' : 'Absent'}</dd></div>
        <div><dt>Missing docstrings</dt><dd>{number(metrics.missing_docstrings)}</dd></div>
        <div><dt>Dependency manifest</dt><dd className={metrics.dependency_manifest_present ? 'present' : 'absent'}>{metrics.dependency_manifest_present ? 'Present' : 'Absent'}</dd></div>
        <div><dt>Test files</dt><dd className={metrics.test_file_present ? 'present' : 'absent'}>{metrics.test_file_present ? 'Present' : 'Absent'}</dd></div>
      </dl><p className="small muted">Presence does not establish dependency safety, test coverage, or passing tests.</p><details className="report-details"><summary>Imports ({metrics.imports.length} unique)</summary>{metrics.imports.length ? <div className="import-tags">{metrics.imports.map(value => <code key={value}>{value}</code>)}</div> : <p className="small muted">No imports were recorded in parseable files.</p>}</details></section>
      <section className="panel" aria-labelledby="complexity-title"><p className="eyebrow">CONTROL FLOW</p><h2 id="complexity-title">Function complexity</h2><div className="complexity-stats"><div><span>Average</span><strong>{average === null ? 'Unavailable' : number(average)}</strong></div><div><span>Maximum</span><strong>{maximum === null ? 'Unavailable' : number(maximum)}</strong></div></div><p className="small muted">Basic AST branch count. Functions above 10 receive a complexity finding.</p>
        {complexity.length ? <details className="report-details"><summary>Inspect {complexity.length} measured functions</summary><div className="table-scroll complexity-table" tabIndex={0} role="region" aria-label="Function complexity"><table className="data-table"><thead><tr><th scope="col">Function / location</th><th scope="col">Complexity</th></tr></thead><tbody>{complexity.map((item, index) => <tr key={`${item.file}:${item.line}:${index}`}><td><code>{item.name}</code><span className="cell-note">{item.file}:{item.line}</span></td><td className={item.value > 10 ? 'absent' : ''}>{item.value}</td></tr>)}</tbody></table></div></details> : <p className="empty-inline">No parseable functions are available to measure.</p>}
      </section>
    </div>
    <Findings findings={findings} />
    <details className="panel report-details methodology"><summary>Scoring method & analysis limits</summary><p>{score.formula}</p><p>Unavailable score categories: {score.unavailable_metrics.length ? score.unavailable_metrics.map(label).join(', ') : 'None'}.</p><p>Not measured: {score.unmeasured.join(', ')}.</p><p>{result.analysis.architecture ? <>File inventory and module relationships are available in <Link to="/architecture">Software DNA</Link>. Source contents are not retained.</> : 'This older analysis has no architecture inventory. Reimport the repository to generate Software DNA.'}</p></details>
  </div>
}
