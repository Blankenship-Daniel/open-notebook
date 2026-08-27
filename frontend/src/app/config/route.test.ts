import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { NextRequest } from 'next/server'
import { GET } from './route'

/**
 * Host and X-Forwarded-Proto are client-controlled. Behind a reverse proxy
 * that forwards them untrusted, an unvalidated value here could redirect
 * the browser's subsequent API traffic (including the auth bearer token)
 * to an attacker-chosen host - see lib/api/client.ts for how apiUrl is
 * used app-wide once fetched.
 */
describe('GET /config', () => {
  const originalEnv = process.env

  beforeEach(() => {
    process.env = { ...originalEnv }
    delete process.env.API_URL
    delete process.env.NEXT_PUBLIC_API_URL
    delete process.env.OPEN_NOTEBOOK_DIRECT_API
    delete process.env.OPEN_NOTEBOOK_API_TIMEOUT_MS
    delete process.env.NEXT_PUBLIC_API_TIMEOUT_MS
  })

  afterEach(() => {
    process.env = originalEnv
  })

  function makeRequest(headers: Record<string, string>) {
    return new NextRequest('http://ignored.example/config', { headers })
  }

  it('uses API_URL env var when explicitly set, ignoring headers', async () => {
    process.env.API_URL = 'https://configured.example.com'
    const request = makeRequest({ host: 'evil.example.com', 'x-forwarded-proto': 'https' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('https://configured.example.com')
  })

  it('defaults to the same-origin rewrite (empty apiUrl) and ignores the Host header', async () => {
    const request = makeRequest({ host: 'evil.example.com', 'x-forwarded-proto': 'https' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('')
  })

  it('serves the default request timeout budget', async () => {
    const body = await (await GET(makeRequest({}))).json()
    expect(body.apiTimeoutMs).toBe(600000)
  })

  it('reads OPEN_NOTEBOOK_API_TIMEOUT_MS at request time (0 disables)', async () => {
    process.env.OPEN_NOTEBOOK_API_TIMEOUT_MS = '0'
    expect((await (await GET(makeRequest({}))).json()).apiTimeoutMs).toBe(0)

    process.env.OPEN_NOTEBOOK_API_TIMEOUT_MS = '1200000'
    expect((await (await GET(makeRequest({}))).json()).apiTimeoutMs).toBe(1200000)
  })

  it('falls back to the legacy NEXT_PUBLIC_API_TIMEOUT_MS and then to the default for invalid values', async () => {
    process.env.NEXT_PUBLIC_API_TIMEOUT_MS = '90000'
    expect((await (await GET(makeRequest({}))).json()).apiTimeoutMs).toBe(90000)

    process.env.OPEN_NOTEBOOK_API_TIMEOUT_MS = 'soon'
    delete process.env.NEXT_PUBLIC_API_TIMEOUT_MS
    expect((await (await GET(makeRequest({}))).json()).apiTimeoutMs).toBe(600000)

    process.env.OPEN_NOTEBOOK_API_TIMEOUT_MS = ''
    expect((await (await GET(makeRequest({}))).json()).apiTimeoutMs).toBe(600000)
  })
})

/**
 * OPEN_NOTEBOOK_DIRECT_API=true opts into the historical zero-config
 * behavior: derive `${proto}://${host}:5055` from the request. This is where
 * the Host validation matters, so every malformed-Host case is asserted in
 * this mode.
 */
describe('GET /config with OPEN_NOTEBOOK_DIRECT_API=true', () => {
  const originalEnv = process.env

  beforeEach(() => {
    process.env = { ...originalEnv }
    delete process.env.API_URL
    delete process.env.NEXT_PUBLIC_API_URL
    process.env.OPEN_NOTEBOOK_DIRECT_API = 'true'
  })

  afterEach(() => {
    process.env = originalEnv
  })

  function makeRequest(headers: Record<string, string>) {
    return new NextRequest('http://ignored.example/config', { headers })
  }

  it('still prefers an explicit API_URL over header detection', async () => {
    process.env.API_URL = 'https://configured.example.com'
    const body = await (await GET(makeRequest({ host: 'evil.example.com' }))).json()
    expect(body.apiUrl).toBe('https://configured.example.com')
  })

  it('auto-detects from a well-formed Host header', async () => {
    const request = makeRequest({ host: 'notebook.example.com', 'x-forwarded-proto': 'https' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('https://notebook.example.com:5055')
  })

  it('strips the port from the Host header before rebuilding the URL', async () => {
    const request = makeRequest({ host: 'notebook.example.com:3000' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('http://notebook.example.com:5055')
  })

  it('accepts a bare IPv4 Host header', async () => {
    const request = makeRequest({ host: '192.168.1.50' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('http://192.168.1.50:5055')
  })

  it('accepts a bracketed IPv6 literal Host header', async () => {
    const request = makeRequest({ host: '[2001:db8::1]' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('http://[2001:db8::1]:5055')
  })

  it('strips the port from a bracketed IPv6 Host header and keeps the brackets', async () => {
    const request = makeRequest({ host: '[::1]:3000' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('http://[::1]:5055')
  })

  it('falls back to localhost for a bracketed IPv6 literal with trailing junk', async () => {
    const request = makeRequest({ host: '[::1]@evil.example.com' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('http://localhost:5055')
  })

  it('falls back to localhost for an unclosed IPv6 bracket', async () => {
    const request = makeRequest({ host: '[::1' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('http://localhost:5055')
  })

  it('falls back to localhost for a path-like payload inside IPv6 brackets', async () => {
    const request = makeRequest({ host: '[::1]/../../attacker' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('http://localhost:5055')
  })

  it('falls back to localhost for a Host header containing a path-like payload', async () => {
    const request = makeRequest({ host: 'evil.example.com/../../attacker' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('http://localhost:5055')
  })

  it('falls back to localhost for a Host header containing an @ (userinfo confusion)', async () => {
    const request = makeRequest({ host: 'legit.example.com@evil.example.com' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('http://localhost:5055')
  })

  it('falls back to localhost for a Host header with embedded whitespace', async () => {
    const request = makeRequest({ host: 'evil.example.com foo' })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('http://localhost:5055')
  })

  it('never trusts an X-Forwarded-Proto value other than http/https', async () => {
    const request = makeRequest({
      host: 'notebook.example.com',
      'x-forwarded-proto': 'javascript',
    })

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('http://notebook.example.com:5055')
  })

  it('falls back to localhost when no Host header is present', async () => {
    const request = makeRequest({})

    const response = await GET(request)
    const body = await response.json()

    expect(body.apiUrl).toBe('http://localhost:5055')
  })
})
