import { useRef, useState } from 'react'
import { createWorkspace, errorMessage } from '../../api/client'
import type { Project, WorkshopState } from '../../api/client'

interface ProjectSelectorProps {
  /** False on public deployments: the upload form is replaced by an explanation. */
  uploadsEnabled?: boolean
  projects: Project[]
  selectedId: string | null
  onSelect: (id: string | null) => void
  onImported: (state: WorkshopState) => void
}

export default function ProjectSelector({ uploadsEnabled = true, projects, selectedId, onSelect, onImported }: ProjectSelectorProps) {
  const [name, setName] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const fileInput = useRef<HTMLInputElement>(null)
  const field = 'rounded-md px-2 py-1.5 text-sm min-w-0 w-full'
  const fieldStyle = { backgroundColor: 'var(--color-surface)', border: '1px solid #3a3a52' }

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!file || !name.trim()) return
    setBusy(true)
    setError('')
    try {
      const state = await createWorkspace(file, name.trim())
      setName('')
      setFile(null)
      if (fileInput.current) fileInput.current.value = ''
      onImported(state)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <div>
        <label htmlFor="workshop-project" className="mb-1 block text-sm font-medium">Project</label>
        <select
          id="workshop-project"
          value={selectedId ?? ''}
          onChange={event => onSelect(event.target.value || null)}
          className={field}
          style={fieldStyle}
        >
          <option value="">{projects.length === 0 ? 'No projects yet' : 'Select a project'}</option>
          {projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
        </select>
      </div>
      {!uploadsEnabled ? (
        <p className="text-sm opacity-80">Uploading repositories is disabled on this public deployment. Use the guided demo.</p>
      ) : (
      <form onSubmit={submit} aria-label="Import a repository">
        <p className="mb-1 text-sm font-medium">Import a repository</p>
        <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
          <input
            type="text"
            value={name}
            onChange={event => setName(event.target.value)}
            maxLength={120}
            placeholder="Project name"
            aria-label="New project name"
            className={`${field} sm:flex-1`}
            style={fieldStyle}
          />
          <input
            ref={fileInput}
            type="file"
            accept=".zip,application/zip"
            onChange={event => setFile(event.target.files?.[0] ?? null)}
            aria-label="Repository ZIP file"
            className={`${field} sm:flex-1`}
            style={fieldStyle}
          />
          <button
            type="submit"
            disabled={busy || !file || !name.trim()}
            className="rounded-md px-3 py-1.5 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-40"
            style={{ backgroundColor: 'var(--color-accent)' }}
          >
            {busy ? 'Importing…' : 'Import'}
          </button>
        </div>
        {error && <p role="alert" className="mt-2 text-sm" style={{ color: 'var(--color-error)' }}>{error}</p>}
      </form>
      )}
    </div>
  )
}
