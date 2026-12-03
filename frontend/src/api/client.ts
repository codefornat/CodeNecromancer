// API client for CodeNecromancer backend.
// VITE_API_BASE_URL: set in .env.local for production. Leave empty in development
// (API calls are routed through the Vite dev proxy automatically).

const BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

export interface HealthResponse {
  status: string
  version: string
}

export type FetchState<T> =
  | { status: 'loading' }
  | { status: 'success'; data: T }
  | { status: 'error'; message: string }

export interface Project {
  id: string
  name: string
  created_at: string
}

export interface Finding {
  rule_id?: string
  symbol_id?: string
  severity: string
  category: string
  file: string | null
  line: number | null
  explanation: string
  remediation: string
}

export interface Analysis {
  architecture?: Architecture
  metrics: {
    python_file_count: number
    lines_of_code: number
    syntax_errors: number
    functions: number
    classes: number
    imports: string[]
    missing_docstrings: number
    complexities: { file: string; line: number; name: string; value: number }[]
    readme_present: boolean
    dependency_manifest_present: boolean
    test_file_present: boolean
  }
  findings: Finding[]
  score: {
    value: number
    components: Record<string, number | null>
    weights: Record<string, number>
    normalized_weights: Record<string, number>
    unavailable_metrics: string[]
    unmeasured: string[]
    formula: string
  }
}

export interface ArchitectureModule {
  id: string
  file: string
  module: string | null
  parseable: boolean
  functions: number | null
  classes: number | null
  complexity_total: number | null
  complexity_max: number | null
  finding_count: number
  findings_by_severity: Record<string, number>
  severity: string
  incoming: number
  outgoing: number
  external_count: number
  unresolved_count: number
  isolated: boolean
  cycle_group: number | null
}

export interface ImportReference {
  source: string
  import_name: string
  line: number
  reason: string
  status?: string
}

export interface Architecture {
  version: number
  files: { path: string; kind: string; size_bytes: number }[]
  directories: string[]
  modules: ArchitectureModule[]
  internal_dependencies: { source: string; target: string; import_name: string; line: number; circular: boolean }[]
  external_references: ImportReference[]
  unresolved_imports: ImportReference[]
  cycles: string[][]
  summary: { files: number; modules: number; internal_dependencies: number; external_references: number; unresolved_imports: number; cycles: number; isolated_modules: number }
  notes: string[]
}

export interface ArchitectureResult {
  id?: string
  name: string
  available: boolean
  architecture: Architecture | null
  message: string
}

export const getArchitecture = (id: string) => apiFetch<ArchitectureResult>(`/api/projects/${encodeURIComponent(id)}/architecture`)

export interface AnalysisResult {
  name: string
  analysis: Analysis
  id?: string
  created_at?: string
}

function responseError(status: number, body: unknown): string {
  if (body && typeof body === 'object') {
    if ('detail' in body && typeof body.detail === 'string') return body.detail
    if ('detail' in body && Array.isArray(body.detail)) {
      return body.detail.map((item: { msg?: string }) => item.msg ?? 'Invalid request').join('; ')
    }
    if ('error' in body && typeof body.error === 'string') return body.error
  }
  return `Request failed (${status}). Please try again.`
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong. Please try again.'
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

/**
 * Typed fetch wrapper. Strips trailing slash from BASE, normalises path to
 * start with '/', and enforces a 10-second timeout via AbortController.
 */
export async function apiFetch<T>(path: string, timeoutMs = 10_000, options: RequestInit = {}): Promise<T> {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  const controller = new AbortController()
  const id = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const res = await fetch(`${BASE}${normalizedPath}`, { ...options, signal: controller.signal })
    if (!res.ok) throw new ApiError(res.status, responseError(res.status, await res.json().catch(() => null)))
    if (res.status === 204) return undefined as T
    return res.json() as Promise<T>
  } catch (error) {
    if (controller.signal.aborted) throw new Error('The request timed out. Refresh project history before retrying an upload.')
    if (error instanceof TypeError) throw new Error('Cannot reach the backend. Check that the API server is running and try again.')
    throw error
  } finally {
    clearTimeout(id)
  }
}

export interface AIAvailability {
  available: boolean
  provider: string
  model: string
  reason: string
}

export interface RecoveryRecommendation {
  id: string
  finding_index: number
  related_finding: Finding
  priority: 'high' | 'medium' | 'low'
  explanation: string
  suggested_remediation: string
  estimated_difficulty: 'easy' | 'moderate' | 'hard'
  expected_benefit: string
  affected_files: string[]
  source: 'ai' | 'rule_based'
}

export interface RecoveryPlan {
  id: string
  project_id: string
  created_at: string
  source: 'ai' | 'rule_based' | 'mixed'
  model: string | null
  note: string
  recommendations: RecoveryRecommendation[]
  completed_ids: string[]
}

export const getAIAvailability = () => apiFetch<AIAvailability>('/api/ai/availability')
export const getRecoveryPlan = (id: string) => apiFetch<RecoveryPlan>(`/api/projects/${encodeURIComponent(id)}/recovery-plan`)
export const generateRecoveryPlan = (id: string) => apiFetch<RecoveryPlan>(`/api/projects/${encodeURIComponent(id)}/recovery-plan`, 360_000, { method: 'POST' })
export const saveRecoveryProgress = (projectId: string, planId: string, completedIds: string[]) => apiFetch<RecoveryPlan>(`/api/projects/${encodeURIComponent(projectId)}/recovery-plan/${encodeURIComponent(planId)}/progress`, 10_000, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ completed_ids: completedIds }) })

export const listProjects = () => apiFetch<Project[]>('/api/projects')
export const getAnalysis = (id: string) => apiFetch<AnalysisResult>(`/api/projects/${encodeURIComponent(id)}/analysis`)
export const analyseDemo = () => apiFetch<AnalysisResult>('/api/demo/analysis', 60_000)
export const deleteProject = (id: string) => apiFetch<void>(`/api/projects/${encodeURIComponent(id)}`, 10_000, { method: 'DELETE' })

/** Send raw ZIP bytes; XHR provides real upload byte progress. */
export function uploadProject(file: File, name: string, onProgress: (percent: number) => void, signal: AbortSignal, parentId?: string): Promise<Project> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    const abort = () => xhr.abort()
    const path = parentId ? `/api/projects/${encodeURIComponent(parentId)}/versions` : '/api/projects'
    xhr.open('POST', `${BASE}${path}?name=${encodeURIComponent(name)}`)
    xhr.setRequestHeader('Content-Type', 'application/zip')
    xhr.timeout = 120_000
    xhr.upload.onprogress = event => {
      if (event.lengthComputable) onProgress(Math.round(event.loaded / event.total * 100))
    }
    xhr.onload = () => {
      let body: unknown
      try { body = JSON.parse(xhr.responseText) } catch { body = null }
      if (xhr.status >= 200 && xhr.status < 300 && body) resolve(body as Project)
      else reject(new Error(responseError(xhr.status, body)))
    }
    xhr.onerror = () => reject(new Error('Upload connection lost. Check the backend and refresh history before retrying.'))
    xhr.ontimeout = () => reject(new Error('Upload timed out. The server may still finish analysis; refresh history before retrying.'))
    xhr.onabort = () => reject(new Error('Upload cancelled.'))
    xhr.onloadend = () => signal.removeEventListener('abort', abort)
    signal.addEventListener('abort', abort, { once: true })
    if (signal.aborted) { reject(new Error('Upload cancelled.')); return }
    xhr.send(file)
  })
}

export interface VersionHistory {
  root_id: string
  versions: (Project & { parent_id: string | null; health_score: number; snapshot_available: boolean })[]
}

export interface MetricChange {
  before: number | boolean | null
  after: number | boolean | null
  delta: number | null
  available: boolean
  reason: string | null
  status: string
}

export interface SnapshotComparison {
  available: boolean
  message: string
  score?: MetricChange
  categories?: Record<string, MetricChange>
  metrics?: Record<string, MetricChange>
  files?: { available: boolean; added: string[]; removed: string[]; modified: string[]; unchanged: string[]; reason: string | null }
  findings?: {
    available: boolean
    reason: string | null
    resolved: { finding: Finding; reason: string }[]
    persistent: { before: Finding; after: Finding }[]
    new: Finding[]
    unverifiable: { side: string; finding: Finding; reason: string }[]
  }
  cycles?: { available: boolean; before: string[][] | null; after: string[][] | null }
  limitations: string[]
}

export interface ComparisonResult {
  original: Project
  recovered: Project
  comparison: SnapshotComparison
}

export const getVersions = (id: string) => apiFetch<VersionHistory>(`/api/projects/${encodeURIComponent(id)}/versions`)
export const getComparison = (original: string, recovered: string) => apiFetch<ComparisonResult>(`/api/projects/${encodeURIComponent(original)}/comparisons/${encodeURIComponent(recovered)}`)
export const runResurrectionDemo = () => apiFetch<ComparisonResult>('/api/demo/resurrection', 120_000, { method: 'POST' })
export async function downloadResurrectionReport(original: string, recovered: string, format: 'json' | 'markdown'): Promise<void> {
  const response = await fetch(`${BASE}/api/projects/${encodeURIComponent(original)}/comparisons/${encodeURIComponent(recovered)}/report?format=${format}`)
  if (!response.ok) throw new ApiError(response.status, responseError(response.status, await response.json().catch(() => null)))
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `resurrection-report.${format === 'json' ? 'json' : 'md'}`
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
