/**
 * Request-timeout budget shared by the API client, the SSE idle watchdogs and
 * the Next.js SSE proxy.
 *
 * The value is a *runtime* setting: the Next server reads it from the
 * container environment on every `/config` request and the browser consumes
 * it from that response (see `app/config/route.ts` and `lib/config.ts`). It
 * used to be `NEXT_PUBLIC_API_TIMEOUT_MS`, which `next build` inlines into the
 * client bundle, so setting it on the container had no effect (ON-33).
 *
 * Semantics: milliseconds; `0` disables the timeout; empty/invalid falls back
 * to the default so a present-but-empty variable doesn't silently disable it.
 */
export const DEFAULT_API_TIMEOUT_MS = 600000 // 10 minutes, for slow local LLMs

export function parseApiTimeoutMs(raw: unknown): number | null {
  if (raw === null || raw === undefined) return null
  if (typeof raw === 'number') {
    return Number.isFinite(raw) && raw >= 0 ? raw : null
  }
  if (typeof raw !== 'string') return null
  const trimmed = raw.trim()
  if (trimmed === '') return null
  const parsed = Number(trimmed)
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null
}

/**
 * Server-side only: resolve the timeout from the process environment at call
 * time. `OPEN_NOTEBOOK_API_TIMEOUT_MS` is the primary name; the legacy
 * `NEXT_PUBLIC_API_TIMEOUT_MS` is honored too. Both are read through an
 * indexed lookup rather than `process.env.NEXT_PUBLIC_*` so the bundler never
 * inlines a build-time value here.
 */
export function getServerApiTimeoutMs(): number {
  const env = process.env as Record<string, string | undefined>
  return (
    parseApiTimeoutMs(env['OPEN_NOTEBOOK_API_TIMEOUT_MS']) ??
    parseApiTimeoutMs(env['NEXT_PUBLIC_API_TIMEOUT_MS']) ??
    DEFAULT_API_TIMEOUT_MS
  )
}
