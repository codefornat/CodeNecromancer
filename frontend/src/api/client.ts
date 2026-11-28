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

/**
 * Typed fetch wrapper. Strips trailing slash from BASE, normalises path to
 * start with '/', and enforces a 10-second timeout via AbortController.
 */
export async function apiFetch<T>(path: string, timeoutMs = 10_000): Promise<T> {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  const controller = new AbortController()
  const id = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const res = await fetch(`${BASE}${normalizedPath}`, { signal: controller.signal })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return res.json() as Promise<T>
  } finally {
    clearTimeout(id)
  }
}
