interface EmptyStateProps {
  title?: string
  message?: string
}

export default function EmptyState({
  title = 'No repositories yet',
  message = 'Repository analysis is coming in a future phase. Import a Python project to diagnose its health and generate recovery recommendations.',
}: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center gap-4 py-16 text-center" role="status">
      {/* Icon */}
      <div
        className="flex items-center justify-center w-14 h-14 rounded-full"
        style={{ backgroundColor: 'var(--color-surface)' }}
        aria-hidden="true"
      >
        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" style={{ color: 'var(--color-accent)' }}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M9 17.25v1.007a3 3 0 01-.879 2.122L7.5 21h9l-.621-.621A3 3 0 0115 18.257V17.25m6-12V15a2.25 2.25 0 01-2.25 2.25H5.25A2.25 2.25 0 013 15V5.25m18 0A2.25 2.25 0 0018.75 3H5.25A2.25 2.25 0 003 5.25m18 0H3" />
        </svg>
      </div>
      <div>
        <p className="font-medium mb-1" style={{ color: 'var(--color-text)' }}>
          {title}
        </p>
        <p className="text-sm max-w-xs" style={{ color: 'rgba(248,250,252,0.5)' }}>
          {message}
        </p>
      </div>
    </div>
  )
}
