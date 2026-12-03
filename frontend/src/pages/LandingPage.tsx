import { Link } from 'react-router-dom'

interface FeatureRow {
  feature: string
  status: 'live' | 'planned'
  phase: string
}

const FEATURES: FeatureRow[] = [
  { feature: 'Project scaffold', status: 'live', phase: 'Phase 1' },
  { feature: 'FastAPI health endpoint', status: 'live', phase: 'Phase 1' },
  { feature: 'React/Vite frontend', status: 'live', phase: 'Phase 1' },
  { feature: 'Frontend–backend communication', status: 'live', phase: 'Phase 1' },
  { feature: 'Secure ZIP repository import', status: 'live', phase: 'Phase 2' },
  { feature: 'Static Python analysis', status: 'live', phase: 'Phase 2' },
  { feature: 'Health scoring & findings', status: 'live', phase: 'Phase 2' },
  { feature: 'Project history & demo analysis', status: 'live', phase: 'Phase 2' },
  { feature: 'Resurrection Planner', status: 'live', phase: 'Phase 3A' },
  { feature: 'Software DNA architecture map', status: 'live', phase: 'Phase 3B' },
  { feature: 'Verified Resurrection comparisons', status: 'live', phase: 'Phase 3C' },
  { feature: 'Documentation generation', status: 'planned', phase: 'Phase 2+' },
]

export default function LandingPage() {
  return (
    <div className="max-w-2xl mx-auto py-12 px-4">
      {/* Hero */}
      <div className="mb-10">
        <h1 className="text-4xl font-bold tracking-tight mb-3" style={{ color: 'var(--color-text)' }}>
          Code<span style={{ color: 'var(--color-accent)' }}>Necromancer</span>
        </h1>
        <p className="text-xl mb-4" style={{ color: 'rgba(248,250,252,0.7)' }}>
          Bringing Dead Code Back to Life.
        </p>
        <p className="text-base mb-8 leading-relaxed" style={{ color: 'rgba(248,250,252,0.55)' }}>
          Diagnose and understand your Python codebase with secure repository import,
          deterministic health scoring, and actionable static analysis findings.
        </p>
        <Link
          to="/dashboard"
          className="inline-block px-6 py-3 rounded-lg font-medium text-sm transition-opacity hover:opacity-90 focus:outline-none focus:ring-2 focus:ring-offset-2"
          style={{
            backgroundColor: 'var(--color-accent)',
            color: '#fff',
          }}
        >
          Open Code Autopsy
        </Link>
      </div>

      {/* Phase status */}
      <div>
        <h2 className="text-sm font-semibold uppercase tracking-widest mb-4" style={{ color: 'rgba(248,250,252,0.4)' }}>
          Platform Status
        </h2>
        <div className="rounded-lg overflow-hidden border" style={{ borderColor: '#2a2a3a' }}>
          <table className="w-full text-sm">
            <thead>
              <tr style={{ backgroundColor: 'var(--color-surface)' }}>
                <th className="text-left px-4 py-3 font-medium" style={{ color: 'rgba(248,250,252,0.5)' }}>Feature</th>
                <th className="text-left px-4 py-3 font-medium" style={{ color: 'rgba(248,250,252,0.5)' }}>Status</th>
                <th className="text-left px-4 py-3 font-medium" style={{ color: 'rgba(248,250,252,0.5)' }}>Phase</th>
              </tr>
            </thead>
            <tbody>
              {FEATURES.map((row, i) => (
                <tr
                  key={row.feature}
                  style={{
                    backgroundColor: i % 2 === 0 ? 'transparent' : 'rgba(18,18,28,0.5)',
                    borderTop: '1px solid #2a2a3a',
                  }}
                >
                  <td className="px-4 py-2.5" style={{ color: 'var(--color-text)' }}>{row.feature}</td>
                  <td className="px-4 py-2.5">
                    {row.status === 'live' ? (
                      <span className="inline-flex items-center gap-1.5 text-xs font-medium px-2 py-0.5 rounded-full" style={{ backgroundColor: 'rgba(34,197,94,0.1)', color: 'var(--color-success)' }}>
                        <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: 'var(--color-success)' }} aria-hidden="true"/>
                        Live
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1.5 text-xs font-medium px-2 py-0.5 rounded-full" style={{ backgroundColor: 'rgba(139,92,246,0.1)', color: 'rgba(139,92,246,0.7)' }}>
                        Planned
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-2.5 text-xs" style={{ color: 'rgba(248,250,252,0.4)' }}>{row.phase}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
