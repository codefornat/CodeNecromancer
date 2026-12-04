import type { WorkspaceFile } from '../../api/client'

interface FileExplorerProps {
  files: WorkspaceFile[]
  selected: string | null
  repairCounts: Record<string, number>
  onSelect: (path: string | null) => void
}

export default function FileExplorer({ files, selected, repairCounts, onSelect }: FileExplorerProps) {
  if (files.length === 0) return <p className="text-sm opacity-70">This workspace has no files.</p>
  return (
    <div>
      <button
        type="button"
        onClick={() => onSelect(null)}
        aria-pressed={selected === null}
        className="mb-2 w-full rounded-md px-2 py-1 text-left text-sm"
        style={{ backgroundColor: selected === null ? 'rgba(139,92,246,0.25)' : 'transparent', border: '1px solid #2a2a3a' }}
      >
        All files
      </button>
      <ul role="list" className="max-h-80 space-y-1 overflow-y-auto" aria-label="Files in workspace">
        {files.map(file => (
          <li key={file.path}>
            <button
              type="button"
              onClick={() => onSelect(file.path)}
              aria-pressed={selected === file.path}
              className="flex w-full items-center justify-between gap-2 rounded-md px-2 py-1 text-left text-sm"
              style={{ backgroundColor: selected === file.path ? 'rgba(139,92,246,0.25)' : 'transparent' }}
            >
              <span className="mono min-w-0 break-all">{file.path}</span>
              {repairCounts[file.path] ? (
                <span className="shrink-0 rounded px-1.5 text-xs" style={{ backgroundColor: '#1e1e30' }} aria-label={`${repairCounts[file.path]} repairs`}>
                  {repairCounts[file.path]}
                </span>
              ) : null}
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
