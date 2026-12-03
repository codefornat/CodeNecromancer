import { useId, useRef, useState } from 'react'
import type { PointerEvent } from 'react'
import type { Architecture } from '../../api/client'

const colors: Record<string, string> = { high: '#f498af', medium: '#e7b76d', low: '#b6a0f5', info: '#92b5e7', none: '#72c9b0' }

interface Props { architecture: Architecture; search: string; internal: boolean; external: boolean; selected: string | null; onSelect: (id: string) => void }

export default function ModuleGraph({ architecture, search, internal, external, selected, onSelect }: Props) {
  const markerId = useId().replaceAll(':', '')
  const svg = useRef<SVGSVGElement>(null)
  const drag = useRef<{ x: number; y: number; originX: number; originY: number } | null>(null)
  const [camera, setCamera] = useState<{ x: number; y: number; scale: number } | null>(null)
  const query = search.trim().toLowerCase()
  const modules = architecture.modules.filter(item => `${item.module ?? ''} ${item.file}`.toLowerCase().includes(query))
  const moduleIds = new Set(modules.map(item => item.id))
  const names = external ? [...new Set(architecture.external_references.filter(item => item.import_name.toLowerCase().includes(query) || moduleIds.has(item.source)).map(item => item.import_name))].sort() : []
  const nodes = [...modules.map(item => ({ id: item.id, label: item.module ?? item.file, severity: item.severity, circular: item.cycle_group !== null, external: false })), ...names.map(name => ({ id: `external:${name}`, label: name, severity: 'info', circular: false, external: true }))]
  const columns = Math.max(1, Math.ceil(Math.sqrt(nodes.length * 1.5)))
  const width = columns * 250 + 50
  const height = Math.ceil(nodes.length / columns) * 120 + 60
  const positions = new Map(nodes.map((node, index) => [node.id, { x: (index % columns) * 250 + 140, y: Math.floor(index / columns) * 120 + 75 }]))
  const fit = { x: (1000 - width * Math.min(940 / width, 490 / height, 1.3)) / 2, y: (550 - height * Math.min(940 / width, 490 / height, 1.3)) / 2, scale: Math.min(940 / width, 490 / height, 1.3) }
  const view = camera ?? fit
  const links = [...(internal ? architecture.internal_dependencies.map(edge => ({ ...edge, external: false })) : []), ...(external ? architecture.external_references.map(ref => ({ source: ref.source, target: `external:${ref.import_name}`, circular: false, external: true })) : [])]
  const seen = new Set<string>()
  const visibleLinks = links.filter(edge => {
    const key = `${edge.source}\0${edge.target}`
    if (seen.has(key) || !positions.has(edge.source) || !positions.has(edge.target)) return false
    seen.add(key)
    return true
  })

  function point(event: PointerEvent<SVGSVGElement>) {
    const matrix = svg.current?.getScreenCTM()
    return matrix ? new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse()) : { x: event.clientX, y: event.clientY }
  }
  function start(event: PointerEvent<SVGSVGElement>) {
    if ((event.target as Element).closest('[data-node]') || event.button !== 0) return
    const p = point(event)
    drag.current = { x: p.x, y: p.y, originX: view.x, originY: view.y }
    event.currentTarget.setPointerCapture(event.pointerId)
  }
  function move(event: PointerEvent<SVGSVGElement>) {
    if (!drag.current) return
    const p = point(event)
    setCamera({ x: drag.current.originX + p.x - drag.current.x, y: drag.current.originY + p.y - drag.current.y, scale: view.scale })
  }
  function zoom(factor: number) {
    const scale = Math.max(fit.scale / 4, Math.min(5, view.scale * factor))
    setCamera({ x: 500 - (500 - view.x) * scale / view.scale, y: 275 - (275 - view.y) * scale / view.scale, scale })
  }

  return <div className="dna-graph-wrap"><div className="dna-graph-toolbar"><span className="small muted">{nodes.length} nodes · {visibleLinks.length} visible links · drag background to pan</span><div className="button-row"><button className="button secondary" onClick={() => zoom(1.25)} aria-label="Zoom in">+</button><button className="button secondary" onClick={() => zoom(.8)} aria-label="Zoom out">−</button><button className="button secondary" onClick={() => setCamera(null)}>Fit to view</button></div></div>
    {nodes.length === 0 ? <div className="empty-inline">No modules or references match these filters.</div> : <svg ref={svg} className="dna-graph" viewBox="0 0 1000 550" aria-label="Module dependency graph. Arrows point from importer to imported module." onPointerDown={start} onPointerMove={move} onPointerUp={() => { drag.current = null }} onPointerCancel={() => { drag.current = null }}>
      <defs><marker id={markerId} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#a595bb" /></marker></defs>
      <g transform={`translate(${view.x} ${view.y}) scale(${view.scale})`}>
        {visibleLinks.map((edge, index) => {
          const source = positions.get(edge.source)!
          const target = positions.get(edge.target)!
          const self = edge.source === edge.target
          const d = self ? `M ${source.x - 60} ${source.y - 27} C ${source.x - 60} ${source.y - 100}, ${source.x + 60} ${source.y - 100}, ${source.x + 60} ${source.y - 27}` : `M ${source.x} ${source.y + 26} Q ${(source.x + target.x) / 2 + 35} ${(source.y + target.y) / 2 + 35} ${target.x} ${target.y - 30}`
          return <path key={index} d={d} fill="none" stroke={edge.circular ? '#f77caa' : edge.external ? '#7491bb' : '#8d75b2'} strokeWidth={edge.circular ? 2.5 : 1.5} strokeDasharray={edge.external ? '6 5' : undefined} markerEnd={`url(#${markerId})`}><title>{edge.source} → {edge.target}{edge.circular ? ' · circular dependency' : ''}</title></path>
        })}
        {nodes.map(node => { const p = positions.get(node.id)!; return <g data-node="true" key={node.id} transform={`translate(${p.x} ${p.y})`} className="dna-node" role="button" tabIndex={0} aria-label={`${node.label}, ${node.external ? 'external reference, unverified' : `${node.severity} finding severity`}${node.circular ? ', circular dependency' : ''}`} aria-pressed={selected === node.id} onClick={() => onSelect(node.id)} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onSelect(node.id) } }}>
          <title>{node.label}</title><rect x="-100" y="-27" width="200" height="54" rx="8" fill={selected === node.id ? '#39264f' : '#1c1828'} stroke={node.circular ? '#f77caa' : colors[node.severity] ?? colors.none} strokeWidth={selected === node.id || node.circular ? 3 : 1.5} strokeDasharray={node.external ? '5 3' : undefined} /><text y="-2" textAnchor="middle" fill="#eee7f7" fontSize="12">{node.label.length > 24 ? `${node.label.slice(0, 22)}…` : node.label}</text><text y="16" textAnchor="middle" fill="#b4a6c5" fontSize="9">{node.external ? 'EXTERNAL · UNVERIFIED' : node.circular ? 'CIRCULAR DEPENDENCY' : node.severity === 'none' ? 'NO FILE FINDINGS' : `${node.severity.toUpperCase()} SEVERITY`}</text>
        </g> })}
      </g>
    </svg>}
    <div className="dna-legend" aria-label="Graph legend">{['high', 'medium', 'low', 'none'].map(value => <span key={value}><i style={{ background: colors[value] }} />{value === 'none' ? 'No file findings' : `${value} severity`}</span>)}<span><i style={{ background: '#f77caa' }} />Pink outline / link: cycle</span><span>Dashed: external reference</span><span>Arrow: importer → imported</span></div>
  </div>
}
