import axios, { AxiosResponse } from 'axios'
import { getApiUrl, getApiTimeoutMs } from '@/lib/config'
import { getAuthToken } from '@/lib/auth-token'

// API client with runtime-configurable base URL and timeout.
// Both are fetched from the runtime config endpoint on first request.
//
// Request timeout defaults to 10 minutes (600000ms) to accommodate slow LLM
// operations (transformations, insights, synchronous chat) on slower hardware
// (Ollama, LM Studio). Configure it via OPEN_NOTEBOOK_API_TIMEOUT_MS on the
// *container* (served through /config - see lib/api-timeout.ts) for models
// that can take longer than 10 minutes to respond (#880). An explicit 0
// disables the timeout entirely. Streaming consumers align their idle
// watchdogs to the same budget via getApiTimeoutMs().
export const apiClient = axios.create({
  headers: {
    'Content-Type': 'application/json',
  },
  withCredentials: false,
})

// Request interceptor to add base URL and auth header
apiClient.interceptors.request.use(async (config) => {
  // Set the base URL dynamically from runtime config
  if (!config.baseURL) {
    const apiUrl = await getApiUrl()
    config.baseURL = `${apiUrl}/api`
  }

  // No explicit per-request timeout -> apply the runtime-configured budget
  // (axios's own default is 0 = disabled, which is what getApiTimeoutMs()
  // returns when the operator disables it).
  if (!config.timeout) {
    config.timeout = getApiTimeoutMs()
  }

  // getAuthToken() already maps the auth-disabled sentinel ('not-required')
  // to null, so it is never sent as a bearer credential.
  const token = getAuthToken()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }

  // Handle FormData vs JSON content types
  if (config.data instanceof FormData) {
    // Remove any Content-Type header to let browser set multipart boundary
    delete config.headers['Content-Type']
  } else if (config.method && ['post', 'put', 'patch'].includes(config.method.toLowerCase())) {
    config.headers['Content-Type'] = 'application/json'
  }

  return config
})

// Response interceptor for error handling
apiClient.interceptors.response.use(
  (response: AxiosResponse) => response,
  (error) => {
    if (error.response?.status === 401) {
      // Clear auth and redirect to login
      if (typeof window !== 'undefined') {
        localStorage.removeItem('auth-storage')
        // Full navigation (not the App Router) so all in-memory state is
        // dropped with the token; an absolute URL keeps the destination
        // unambiguous for the interceptor, which has no router access.
        window.location.href = new URL('/login', window.location.origin).toString()
      }
    }
    return Promise.reject(error)
  }
)

export default apiClient