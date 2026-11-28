import { useEffect, useState } from 'react'
import { apiFetch, type FetchState, type HealthResponse } from '../api/client'
import LoadingState from '../components/ui/LoadingState'
import EmptyState from '../components/ui/EmptyState'
import ErrorState from '../components/ui/ErrorState'

export default function DashboardPage() {
  const [state, setState] = useState<FetchState<HealthResponse>>({ status: 'loading' })

  useEffect(() => {
    let cancelled = false

    apiFetch<HealthResponse>('/api/health')
      .then(data => {
        if (!cancelled) setState({ status: 'success', data })
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          const message =
            err instanceof Error
              ? err.message
              : 'Could not connect to backend.'
          setState({ status: 'error', message })
        }
      })

    return () => {
      cancelled = true
    }
  }, [])

  return (
    <div className="max-w-2xl mx-auto py-8 px-4">
      {/* Page title */}
      <h1 className="text-2xl font-bold mb-6" style={{ color: 'var(--color-text)' }}>
        Dashboard
      </h1>

      {/* Backend connectivity status badge — shown on success */}
      {state.status === 'success' && (
        <div
          className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-xs font-medium mb-6"
          style={{ backgroundColor: 'rgba(34,197,94,0.1)', color: 'var(--color-success)', border: '1px solid rgba(34,197,94,0.2)' }}
        >
          <span
            className="w-1.5 h-1.5 rounded-full"
            style={{ backgroundColor: 'var(--color-success)' }}
            aria-hidden="true"
          />
          Backend: {state.data.status} · v{state.data.version}
        </div>
      )}

      {/* State rendering */}
      {state.status === 'loading' && <LoadingState />}
      {state.status === 'success' && <EmptyState />}
      {state.status === 'error' && (
        <ErrorState message={state.message} />
      )}
    </div>
  )
}
