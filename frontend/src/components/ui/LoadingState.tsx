export default function LoadingState() {
  return (
    <div className="flex flex-col items-center justify-center gap-4 py-16" role="status" aria-live="polite">
      {/* Spinner */}
      <div
        className="w-10 h-10 rounded-full border-2 border-t-transparent animate-spin"
        style={{ borderColor: 'var(--color-accent)', borderTopColor: 'transparent' }}
        aria-hidden="true"
      />
      <p className="text-sm" style={{ color: 'rgba(248,250,252,0.6)' }}>
        Connecting to backend…
      </p>
    </div>
  )
}
