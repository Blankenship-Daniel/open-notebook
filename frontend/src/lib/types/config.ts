/**
 * Backend configuration response from Python API /api/config endpoint.
 * Note: apiUrl is determined by the Next.js runtime-config endpoint,
 * not returned by the Python backend.
 *
 * `version`, `latestVersion` and `hasUpdate` are only present when the
 * request carried a valid bearer (or auth is disabled); anonymous callers
 * get `dbStatus` alone, so every field but dbStatus must be treated as
 * optional pre-auth.
 */
export interface BackendConfigResponse {
  version?: string
  latestVersion?: string | null
  hasUpdate?: boolean
  dbStatus?: "online" | "offline"
}

/**
 * Complete application configuration used by the frontend.
 * This is constructed from the backend response + runtime-config.
 */
export interface AppConfig {
  apiUrl: string
  /** Request timeout budget in ms (0 = disabled), served at runtime by /config. */
  apiTimeoutMs: number
  version: string
  buildTime: string
  latestVersion?: string | null
  hasUpdate?: boolean
  dbStatus?: "online" | "offline"
}

/**
 * Connection error state
 */
export interface ConnectionError {
  type: "api-unreachable" | "database-offline"
  details?: {
    message?: string
    technicalMessage?: string
    stack?: string
    attemptedUrl?: string
  }
}
