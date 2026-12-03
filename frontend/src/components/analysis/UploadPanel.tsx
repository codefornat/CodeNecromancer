import { useRef, useState } from 'react'
import type { DragEvent, FormEvent } from 'react'
import { errorMessage } from '../../api/client'

interface Props {
  busy: boolean
  uploading: boolean
  progress: number
  onUpload: (file: File, name: string) => Promise<boolean>
  onDemo: () => void
  title?: string
  demoLabel?: string
  uploadEnabled?: boolean
}

export default function UploadPanel({ busy, uploading, progress, onUpload, onDemo, title = 'Import a Python repository', demoLabel = 'Analyse Demo Project', uploadEnabled = true }: Props) {
  const [file, setFile] = useState<File | null>(null)
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [dragging, setDragging] = useState(false)
  const [validating, setValidating] = useState(false)
  const input = useRef<HTMLInputElement>(null)

  function choose(files: FileList | null) {
    setError('')
    setFile(null)
    if (!files || files.length !== 1) { setError('Choose one ZIP repository at a time.'); return }
    const selected = files[0]
    if (!selected.name.toLowerCase().endsWith('.zip')) { setError('Please choose a .zip archive.'); return }
    if (selected.size === 0) { setError('This file is empty. Choose a ZIP containing your Python project.'); return }
    setFile(selected)
    setName(selected.name.replace(/\.zip$/i, '').slice(0, 120))
  }

  function drop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setDragging(false)
    if (!busy && !validating) choose(event.dataTransfer.files)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!file || !name.trim()) return
    setValidating(true)
    setError('')
    try {
      const header = new Uint8Array(await file.slice(0, 4).arrayBuffer())
      if (header[0] !== 0x50 || header[1] !== 0x4b || !((header[2] === 3 && header[3] === 4) || (header[2] === 5 && header[3] === 6))) {
        setError('This file does not have a ZIP signature. Export the repository as a standard ZIP archive.')
        return
      }
      if (await onUpload(file, name.trim())) {
        setFile(null)
        setName('')
        if (input.current) input.current.value = ''
      }
    } catch (err) { setError(errorMessage(err)) }
    finally { setValidating(false) }
  }

  return <section className="panel import-panel" aria-labelledby="import-title">
    <div className="section-heading"><div><p className="eyebrow">STATIC REPOSITORY ANALYSIS</p><h2 id="import-title">{title}</h2></div><span className="tag">ZIP</span></div>
    <form onSubmit={submit}>
      <div className={`dropzone ${dragging ? 'dragging' : ''}`} onDragOver={event => { event.preventDefault(); if (!busy) setDragging(true) }} onDragLeave={() => setDragging(false)} onDrop={drop}>
        <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5" /></svg>
        <strong>{file ? file.name : 'Drop your repository ZIP here'}</strong>
        <span className="muted">{file ? `${(file.size / 1024).toLocaleString(undefined, { maximumFractionDigits: 1 })} KB · ready to analyse` : 'or browse files on your computer'}</span>
        <input ref={input} id="repository-zip" className="sr-only" type="file" accept=".zip,application/zip" disabled={busy || validating} onChange={event => choose(event.target.files)} />
        <label className={`button secondary ${busy || validating ? 'disabled' : ''}`} htmlFor="repository-zip">{file ? 'Change ZIP' : 'Choose ZIP'}</label>
      </div>
      {file && <label className="field">Project name<input value={name} onChange={event => setName(event.target.value)} maxLength={120} required disabled={busy || validating} /></label>}
      <p className="small muted">Python source and supported README / dependency files only. Archive size and safety limits are enforced by the server. Source code is never executed.</p>
      {error && <p className="notice error" role="alert">{error}</p>}
      {uploading && <div className="upload-progress" role="status"><div><span>{progress < 100 ? 'Uploading ZIP' : 'Upload complete · analysing repository…'}</span><span>{progress}%</span></div><progress max="100" value={progress} aria-label="ZIP upload progress" /></div>}
      <div className="button-row"><button className="button primary" type="submit" disabled={!file || !name.trim() || busy || validating || !uploadEnabled}>{uploading ? 'Analysing…' : 'Upload & analyse'}</button><button className="button secondary" type="button" disabled={busy || validating} onClick={onDemo}>{demoLabel}</button></div>
    </form>
  </section>
}
