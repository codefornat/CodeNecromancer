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

const CODE_MESSAGES: Record<string, string> = {
  archive_too_many_files: 'This archive contains too many files. Remove unneeded files and upload a smaller ZIP.',
  archive_uncompressed_too_large: 'This archive is too large once unpacked. Remove large files and upload again.',
  archive_too_large: 'This repository exceeds the per-workspace size limit. Upload a smaller repository.',
  request_too_large: 'The upload is larger than the server accepts. Upload a smaller ZIP.',
  invalid_name: 'The archive contains a file or folder name that is not allowed. Rename it and upload again.',
  name_collision: 'The archive contains two paths that differ only by letter case or Unicode form. Rename one and upload again.',
  path_too_long: 'The archive contains a path that is too long. Shorten the folder or file names and upload again.',
  isolation_unavailable: 'Session isolation is unavailable on the server, so this feature is turned off for now.',
  csrf_failed: 'Your session could not be verified. Refresh the page and try again.',
  session_quota_exceeded: 'You have reached your session limit. Delete an existing project or workspace, or try again later.',
  global_storage_exceeded: 'The server has run out of workspace storage. Try again later.',
  workspace_capacity_reached: 'The server is at its workspace capacity. Try again later.',
  reimport_required: 'This project has no workspace on the server. Import the repository again.',
  source_immutable: 'The imported source of an existing project cannot be replaced. Import it as a new project.',
  stale: 'This repair is out of date because the file changed. Regenerate stale repairs and review the new proposal.',
  workspace_busy: 'Another change is being applied to this workspace. Wait a moment and try again.',
  workspace_degraded: 'This workspace needs attention and cannot be used for further changes or export.',
  lease_lost: 'The workspace lock was lost while applying the change. Nothing was changed; try again.',
  confirmation_required: 'Confirm that you understand this repair may change runtime behaviour before accepting it.',
  validation_failed: 'The repair no longer passes validation, so it was not applied.',
  dependent_repairs: 'Later accepted repairs depend on this one. Roll those back first.',
  rollback_conflict: 'The file changed after this repair was applied, so it cannot be rolled back safely.',
  no_accepted_repairs: 'Accept at least one repair before reanalysing.',
  workspace_quota_exceeded: 'This change would exceed the workspace storage limit.',
  uploads_disabled: 'Uploading repositories is disabled on this public deployment. Use the guided demo.',
}

/** Typed API error: HTTP status, machine-readable code (or null) and a user-readable message. */
export class ApiError extends Error {
  status: number
  code: string | null
  /** Repair ids that block a rollback (code dependent_repairs). */
  dependents: string[] = []
  constructor(status: number, message: string, code: string | null = null) {
    super(message)
    this.status = status
    this.code = code
  }
}

function bodyCode(body: unknown): string | null {
  if (body && typeof body === 'object' && 'code' in body && typeof (body as { code?: unknown }).code === 'string') return (body as { code: string }).code
  return null
}

/** Build an ApiError from an error response body of the form {detail, code}. */
export function apiErrorFrom(status: number, body: unknown): ApiError {
  const code = bodyCode(body)
  const mapped = code ? CODE_MESSAGES[code] : undefined
  const error = new ApiError(status, mapped ?? responseError(status, body), code)
  const dependents = body && typeof body === 'object' ? (body as { dependents?: unknown }).dependents : undefined
  if (Array.isArray(dependents)) error.dependents = dependents.filter((d): d is string => typeof d === 'string')
  return error
}

// Session and CSRF. The backend issues an HttpOnly session cookie and a CSRF token via
// GET /api/session. The token is kept in memory only and fetched lazily on the first
// state-changing request.
const STATE_CHANGING = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])
let csrfToken: string | null = null
let csrfPending: Promise<string> | null = null

async function getCsrfToken(refresh = false, signal?: AbortSignal): Promise<string> {
  if (!refresh && csrfToken) return csrfToken
  if (!csrfPending) {
    csrfPending = (async () => {
      const res = await fetch(`${BASE}/api/session`, { credentials: 'include', signal })
      if (!res.ok) throw apiErrorFrom(res.status, await res.json().catch(() => null))
      const body = await res.json() as { csrf_token?: unknown }
      if (typeof body.csrf_token !== 'string') throw new Error('The backend returned an invalid session response.')
      csrfToken = body.csrf_token
      return body.csrf_token
    })().finally(() => { csrfPending = null })
  }
  return csrfPending
}

function isCsrfFailure(status: number, body: unknown): boolean {
  return status === 403 && !!body && typeof body === 'object' && (body as { code?: unknown }).code === 'csrf_failed'
}

/**
 * Typed fetch wrapper. Strips trailing slash from BASE, normalises path to
 * start with '/', and enforces a 10-second timeout via AbortController.
 * Sends the session cookie, and on POST/PUT/PATCH/DELETE the CSRF headers; one
 * 403 csrf_failed response triggers a token refresh and a single retry.
 */
export async function apiFetch<T>(path: string, timeoutMs = 10_000, options: RequestInit = {}): Promise<T> {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  const controller = new AbortController()
  const id = setTimeout(() => controller.abort(), timeoutMs)
  const stateChanging = STATE_CHANGING.has((options.method ?? 'GET').toUpperCase())
  const send = async (refresh: boolean) => {
    const headers = new Headers(options.headers)
    if (stateChanging) {
      headers.set('X-Requested-With', 'XMLHttpRequest')
      headers.set('X-CSRF-Token', await getCsrfToken(refresh, controller.signal))
    }
    return fetch(`${BASE}${normalizedPath}`, { ...options, headers, credentials: 'include', signal: controller.signal })
  }
  try {
    let res = await send(false)
    if (stateChanging && res.status === 403 && isCsrfFailure(res.status, await res.clone().json().catch(() => null))) {
      res = await send(true)
    }
    if (!res.ok) throw apiErrorFrom(res.status, await res.json().catch(() => null))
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
    const path = parentId ? `/api/projects/${encodeURIComponent(parentId)}/versions` : '/api/projects'
    const attempt = (refresh: boolean) => {
      if (signal.aborted) { reject(new Error('Upload cancelled.')); return }
      getCsrfToken(refresh, signal).then(token => {
        if (signal.aborted) { reject(new Error('Upload cancelled.')); return }
        const xhr = new XMLHttpRequest()
        const abort = () => xhr.abort()
        xhr.open('POST', `${BASE}${path}?name=${encodeURIComponent(name)}`)
        xhr.withCredentials = true
        xhr.setRequestHeader('Content-Type', 'application/zip')
        xhr.setRequestHeader('X-Requested-With', 'XMLHttpRequest')
        xhr.setRequestHeader('X-CSRF-Token', token)
        xhr.timeout = 120_000
        xhr.upload.onprogress = event => {
          if (event.lengthComputable) onProgress(Math.round(event.loaded / event.total * 100))
        }
        xhr.onload = () => {
          let body: unknown
          try { body = JSON.parse(xhr.responseText) } catch { body = null }
          if (xhr.status >= 200 && xhr.status < 300 && body) resolve(body as Project)
          else if (!refresh && isCsrfFailure(xhr.status, body)) attempt(true)
          else reject(apiErrorFrom(xhr.status, body))
        }
        xhr.onerror = () => reject(new Error('Upload connection lost. Check the backend and refresh history before retrying.'))
        xhr.ontimeout = () => reject(new Error('Upload timed out. The server may still finish analysis; refresh history before retrying.'))
        xhr.onabort = () => reject(new Error('Upload cancelled.'))
        xhr.onloadend = () => signal.removeEventListener('abort', abort)
        signal.addEventListener('abort', abort, { once: true })
        xhr.send(file)
      }, error => {
        if (signal.aborted) reject(new Error('Upload cancelled.'))
        else if (error instanceof TypeError) reject(new Error('Upload connection lost. Check the backend and refresh history before retrying.'))
        else reject(error instanceof Error ? error : new Error('Upload failed.'))
      })
    }
    attempt(false)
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
    non_comparable_rules?: string[]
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
  const response = await fetch(`${BASE}/api/projects/${encodeURIComponent(original)}/comparisons/${encodeURIComponent(recovered)}/report?format=${format}`, { credentials: 'include' })
  if (!response.ok) throw apiErrorFrom(response.status, await response.json().catch(() => null))
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `resurrection-report.${format === 'json' ? 'json' : 'md'}`
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// ---- Resurrection Workshop ----

export type RepairRisk = 'low' | 'medium' | 'high'
export type RepairStatus = 'proposed' | 'accepted' | 'rejected' | 'stale' | 'rolled_back'
export type RepairKind = 'docstring_stub' | 'unused_import' | 'trailing_whitespace' | 'final_newline'

export interface Repair {
  id: string
  workspace_id: string
  rule_id: string
  symbol_id: string | null
  file: string
  line: number | null
  kind: RepairKind
  original_code: string
  proposed_code: string
  explanation: string
  risk: RepairRisk
  expected_benefit: string
  behaviour_impact: 'none_expected' | 'potentially_changing'
  validation: { syntax: 'passed' | 'failed'; structural: 'passed' | 'failed'; runtime: 'not_verified' }
  source: 'deterministic' | 'ai'
  status: RepairStatus
  base_sha256: string
  post_sha256: string | null
  apply_seq: number | null
  documentation_stub: boolean
  ai_generated: boolean
  created_at: string
  decided_at: string | null
  disclaimer: string
}

export interface HistoryItem {
  repair_id: string
  file: string
  kind: string
  decision: 'accepted' | 'rejected' | 'rolled_back' | 'stale'
  at: string
  apply_seq: number | null
}

export interface WorkshopState {
  status: string
  project_id: string
  workspace_id: string
  created_at: string
  expires_at: string | null
  file_count: number
  bytes_used: number
  degraded: boolean
  accepted_count?: number
  name?: string
}

export interface RepairListResult {
  repairs: Repair[]
  summary?: Record<string, unknown>
  disclaimer: string
  history?: HistoryItem[]
}

export interface WorkspaceFile { path: string; size: number; sha256: string }
export interface WorkspaceFileContent extends WorkspaceFile { content: string }

export interface DiffRow {
  left_line: number | null
  right_line: number | null
  kind: 'added' | 'removed' | 'unchanged' | 'changed'
  left_text: string | null
  right_text: string | null
}
export interface RepairDiff { repair_id: string; file: string; rows: DiffRow[]; truncated: boolean }

const JSON_HEADERS = { 'Content-Type': 'application/json' }
const wp = (id: string) => `/api/workshop/projects/${encodeURIComponent(id)}`
const wr = (id: string) => `/api/workshop/repairs/${encodeURIComponent(id)}`

export interface DemoWorkshopResult { project_id: string; created: boolean; state: WorkshopState }
export const startDemoWorkspace = () => apiFetch<DemoWorkshopResult>('/api/demo/workshop', 120_000, { method: 'POST' })

/** Whether repository uploads are enabled. Defaults to true when the field is absent or the request fails. */
export async function getUploadsEnabled(): Promise<boolean> {
  try {
    const res = await fetch(`${BASE}/api/session`, { credentials: 'include' })
    if (!res.ok) return true
    const body = await res.json() as { uploads_enabled?: unknown }
    return body.uploads_enabled !== false
  } catch {
    return true
  }
}

export const getWorkshopState = (projectId: string) => apiFetch<WorkshopState>(wp(projectId))
export const createWorkspace = (file: File, name: string) =>
  apiFetch<WorkshopState>(`/api/workshop/workspace?name=${encodeURIComponent(name)}`, 120_000, { method: 'POST', headers: { 'Content-Type': 'application/zip' }, body: file })
export const listWorkspaceFiles = (projectId: string) => apiFetch<{ workspace_id: string; files: WorkspaceFile[] }>(`${wp(projectId)}/files`)
export const readWorkspaceFile = (projectId: string, path: string) =>
  apiFetch<WorkspaceFileContent>(`${wp(projectId)}/files/${path.split('/').map(encodeURIComponent).join('/')}`)
export const generateRepairs = (projectId: string) =>
  apiFetch<RepairListResult>(`${wp(projectId)}/repairs/generate`, 60_000, { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({}) })
export const listRepairs = (projectId: string, filter: { status?: RepairStatus; file?: string } = {}) => {
  const query = new URLSearchParams()
  if (filter.status) query.set('status', filter.status)
  if (filter.file) query.set('file', filter.file)
  const suffix = query.toString()
  return apiFetch<RepairListResult>(`${wp(projectId)}/repairs${suffix ? `?${suffix}` : ''}`)
}
export const acceptRepair = (repairId: string, confirmBehaviourImpact: boolean) =>
  apiFetch<Repair>(`${wr(repairId)}/accept`, 30_000, { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ confirm_behaviour_impact: confirmBehaviourImpact }) })
export const rejectRepair = (repairId: string) => apiFetch<Repair>(`${wr(repairId)}/reject`, 30_000, { method: 'POST' })
export const rollbackRepair = (repairId: string) => apiFetch<Repair>(`${wr(repairId)}/rollback`, 30_000, { method: 'POST' })
export const regenerateStaleRepairs = (projectId: string) =>
  apiFetch<RepairListResult>(`${wp(projectId)}/repairs/regenerate-stale`, 60_000, { method: 'POST' })
export const reanalyzeWorkspace = (projectId: string) =>
  apiFetch<{ recovered_project_id: string }>(`${wp(projectId)}/reanalyze`, 120_000, { method: 'POST' })
export const getRepairDiff = (repairId: string) => apiFetch<RepairDiff>(`${wr(repairId)}/diff`)
export const getAiStatus = () => getAIAvailability()

async function downloadBlob(path: string, fallbackName: string): Promise<void> {
  const response = await fetch(`${BASE}${path}`, { credentials: 'include' })
  if (!response.ok) throw apiErrorFrom(response.status, await response.json().catch(() => null))
  const disposition = response.headers.get('Content-Disposition') ?? ''
  const match = /filename="?([^";]+)"?/i.exec(disposition)
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = match?.[1] ?? fallbackName
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export const downloadWorkspaceExport = (projectId: string) => downloadBlob(`${wp(projectId)}/export`, 'recovered-repository.zip')
export const downloadWorkspaceReport = (projectId: string, recoveredId: string, format: 'json' | 'markdown') =>
  downloadBlob(`${wp(projectId)}/report?recovered_id=${encodeURIComponent(recoveredId)}&format=${format}`, `resurrection-report.${format === 'json' ? 'json' : 'md'}`)

export interface ResurrectionProgress {
  available: boolean
  status: 'measured' | 'not_applicable' | string
  reason?: string
  resolved?: number
  persistent?: number
  new_findings?: number
  percent?: number | null
  net_findings_delta?: number
  file_removed?: number
  unverifiable?: number
  non_comparable_rules?: string[]
  label?: string
  note?: string
}

export interface ProgressComparisonResult extends ComparisonResult {
  resurrection_progress?: ResurrectionProgress | null
}

export interface VerifiedReport {
  available?: boolean
  verification_type: string
  what_was_verified: string[]
  what_was_not_verified: string[]
  repair_disclaimer?: string
  documentation_stub_statement?: string
  health_score: { original: number | null; recovered: number | null; delta: number | null }
  resurrection_progress: ResurrectionProgress
}

export const getComparisonWithProgress = (original: string, recovered: string) =>
  apiFetch<ProgressComparisonResult>(`/api/projects/${encodeURIComponent(original)}/comparisons/${encodeURIComponent(recovered)}?include_progress=true`, 30_000)
export const getWorkspaceReport = (projectId: string, recoveredId: string) =>
  apiFetch<VerifiedReport>(`${wp(projectId)}/report?recovered_id=${encodeURIComponent(recoveredId)}&format=json`, 30_000)
