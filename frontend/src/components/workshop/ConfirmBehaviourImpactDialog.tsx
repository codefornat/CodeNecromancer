import { useEffect, useRef, useState } from 'react'
import type { Repair } from '../../api/client'

interface ConfirmBehaviourImpactDialogProps {
  repair: Repair
  busy: boolean
  onConfirm: () => void
  onCancel: () => void
}

export default function ConfirmBehaviourImpactDialog({ repair, busy, onConfirm, onCancel }: ConfirmBehaviourImpactDialogProps) {
  const [checked, setChecked] = useState(false)
  const dialogRef = useRef<HTMLDivElement>(null)
  const checkboxRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    checkboxRef.current?.focus()
    return () => previous?.focus()
  }, [])

  function onKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Escape') { event.stopPropagation(); onCancel(); return }
    if (event.key !== 'Tab') return
    const focusable = dialogRef.current?.querySelectorAll<HTMLElement>('button:not([disabled]), input:not([disabled])')
    if (!focusable || focusable.length === 0) return
    const first = focusable[0]
    const last = focusable[focusable.length - 1]
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
  }

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center p-4" style={{ backgroundColor: 'rgba(0,0,0,0.7)' }}>
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="confirm-impact-title"
        aria-describedby="confirm-impact-body"
        onKeyDown={onKeyDown}
        className="w-full max-w-md rounded-lg p-5"
        style={{ backgroundColor: 'var(--color-surface)', border: '1px solid var(--color-accent)' }}
      >
        <h2 id="confirm-impact-title" className="mb-2 text-base font-semibold">Confirm behaviour impact</h2>
        <div id="confirm-impact-body" className="mb-4 space-y-2 text-sm">
          <p>
            This {repair.risk}-risk repair in <span className="mono break-all">{repair.file}</span> may change how your code runs.
            Runtime behaviour is not verified.
          </p>
          <p className="opacity-80">{repair.expected_benefit}</p>
        </div>
        <label className="mb-4 flex items-start gap-2 text-sm">
          <input ref={checkboxRef} type="checkbox" checked={checked} onChange={event => setChecked(event.target.checked)} className="mt-1" />
          <span>I understand this repair may change runtime behaviour.</span>
        </label>
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" onClick={onCancel} className="rounded-md px-3 py-2 text-sm" style={{ border: '1px solid #3a3a52' }}>Cancel</button>
          <button
            type="button"
            disabled={!checked || busy}
            onClick={onConfirm}
            className="rounded-md px-3 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-40"
            style={{ backgroundColor: 'var(--color-accent)' }}
          >
            {busy ? 'Accepting…' : 'Accept repair'}
          </button>
        </div>
      </div>
    </div>
  )
}
