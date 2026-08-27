// Reads the auth token persisted by the zustand auth store
// (localStorage key `auth-storage`, written by `src/lib/stores/auth-store.ts`).
// Single source of truth for the token-parsing ritual — use this instead of
// re-reading localStorage directly.
//
// When the API reports auth as disabled the store writes the sentinel
// 'not-required' (see auth-store.ts). That is a UI state marker, not a
// credential: it must never be sent as `Authorization: Bearer not-required`,
// so it is mapped to null here for every caller (apiClient, the SSE fetches).
export const AUTH_NOT_REQUIRED_TOKEN = 'not-required'

export function getAuthToken(): string | null {
  if (typeof window === 'undefined') {
    return null
  }

  try {
    // localStorage itself can be absent or throw (storage disabled, some
    // test environments), not just hold malformed JSON.
    const raw = window.localStorage?.getItem('auth-storage')
    if (!raw) {
      return null
    }
    const { state } = JSON.parse(raw)
    const token: unknown = state?.token
    if (typeof token !== 'string' || token === '' || token === AUTH_NOT_REQUIRED_TOKEN) {
      return null
    }
    return token
  } catch (error) {
    console.error('Error parsing auth storage:', error)
    return null
  }
}
