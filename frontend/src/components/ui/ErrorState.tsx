interface ErrorStateProps {
  message: string
  /** Heading; defaults to the original "Backend Unreachable". */
  title?: string
  /** Show the "how to start the backend" help; defaults to true (original behaviour). */
  showStartHelp?: boolean
}

export default function ErrorState({ message, title = 'Backend Unreachable', showStartHelp = true }: ErrorStateProps) {
  return (
    <div
      className="flex flex-col gap-3 rounded-lg p-5 max-w-lg"
      style={{ backgroundColor: 'rgba(239,68,68,0.08)', border: '1px solid rgba(239,68,68,0.3)' }}
      role="alert"
    >
      {/* Header */}
      <div className="flex items-center gap-2">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{ color: 'var(--color-error)', flexShrink: 0 }} aria-hidden="true">
          <circle cx="12" cy="12" r="10"/>
          <line x1="12" y1="8" x2="12" y2="12"/>
          <line x1="12" y1="16" x2="12.01" y2="16"/>
        </svg>
        <span className="font-medium text-sm" style={{ color: 'var(--color-error)' }}>
          {title}
        </span>
      </div>

      {/* Message */}
      <p className="text-sm" style={{ color: 'rgba(248,250,252,0.7)' }}>
        {message}
      </p>

      {/* Instructions */}
      {showStartHelp && (
        <div>
          <p className="text-xs mb-1 font-medium" style={{ color: 'rgba(248,250,252,0.5)' }}>
            To start the backend:
          </p>
          <code
            className="block text-xs px-3 py-2 rounded font-mono"
            style={{ backgroundColor: 'rgba(0,0,0,0.3)', color: 'var(--color-text)' }}
          >
            cd backend{'\n'}
            .venv\Scripts\activate.bat{'\n'}
            uvicorn app.main:app --reload
          </code>
        </div>
      )}
    </div>
  )
}
