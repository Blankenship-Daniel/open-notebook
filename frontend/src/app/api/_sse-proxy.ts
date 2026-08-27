import type { NextRequest } from 'next/server'
import { getServerApiTimeoutMs } from '@/lib/api-timeout'

const INTERNAL_API_URL = process.env.INTERNAL_API_URL || 'http://localhost:5055'

// These requests carry a question/message plus a few model ids - a few KB at
// most. Anything larger is not a legitimate client. The cap is checked on
// Content-Length up front and enforced again while streaming, because a
// chunked body carries no Content-Length. Note this handler runs *before*
// authentication (FastAPI checks the bearer), so it must never buffer the
// body: the request stream is piped straight through to the upstream fetch.
export const MAX_BODY_BYTES = 1024 * 1024

function limitBody(body: ReadableStream<Uint8Array>, limit: number): ReadableStream<Uint8Array> {
  let seen = 0
  return body.pipeThrough(
    new TransformStream<Uint8Array, Uint8Array>({
      transform(chunk, controller) {
        seen += chunk.byteLength
        if (seen > limit) {
          controller.error(new BodyTooLargeError())
          return
        }
        controller.enqueue(chunk)
      },
    })
  )
}

class BodyTooLargeError extends Error {
  constructor() {
    super('Request body exceeds limit')
    this.name = 'BodyTooLargeError'
  }
}

function jsonError(status: number, detail: string) {
  return Response.json({ detail }, { status })
}

export async function sseProxy(req: NextRequest, upstreamPath: string) {
  const declaredLength = Number(req.headers.get('content-length'))
  if (Number.isFinite(declaredLength) && declaredLength > MAX_BODY_BYTES) {
    return jsonError(413, 'Request body too large')
  }

  const auth = req.headers.get('authorization')

  // Abort the upstream request when the browser goes away (req.signal) or
  // when the stream goes idle for longer than the configured budget. Like
  // the browser-side watchdog in use-ask.ts this is an *idle* timeout,
  // re-armed on every upstream chunk - not a wall-clock cap - so a slow but
  // healthy LLM stream is never cut off, while an abandoned one stops
  // burning the LLM run server-side. 0 disables it.
  const idleTimeoutMs = getServerApiTimeoutMs()
  const idleAbort = new AbortController()
  let idleTimer: ReturnType<typeof setTimeout> | null = null
  const clearIdle = () => {
    if (idleTimer) {
      clearTimeout(idleTimer)
      idleTimer = null
    }
  }
  const armIdle = () => {
    clearIdle()
    if (idleTimeoutMs <= 0) return
    idleTimer = setTimeout(() => idleAbort.abort(new Error('Upstream idle timeout')), idleTimeoutMs)
  }
  const signal = AbortSignal.any([req.signal, idleAbort.signal])

  armIdle()
  let upstream: Response
  try {
    upstream = await fetch(`${INTERNAL_API_URL}${upstreamPath}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(auth ? { Authorization: auth } : {}),
        Accept: 'text/event-stream',
      },
      body: req.body ? limitBody(req.body, MAX_BODY_BYTES) : null,
      // Required by Node's fetch (undici) to send a streaming request body.
      duplex: 'half',
      cache: 'no-store',
      signal,
    } as RequestInit)
  } catch (error) {
    clearIdle()
    if (error instanceof BodyTooLargeError || (error as { cause?: unknown })?.cause instanceof BodyTooLargeError) {
      return jsonError(413, 'Request body too large')
    }
    if (idleAbort.signal.aborted) {
      return jsonError(504, 'Upstream request timed out')
    }
    if (req.signal.aborted) {
      // Client disconnected; nobody is listening for this response.
      return new Response(null, { status: 499 })
    }
    console.error('[sse-proxy] upstream request failed:', error)
    return jsonError(502, 'Upstream request failed')
  }

  if (!upstream.ok || !upstream.body) {
    // Forward errors (including 401/403 from the auth middleware) unchanged.
    clearIdle()
    const headers: Record<string, string> = {
      'Content-Type': upstream.headers.get('content-type') ?? 'application/json',
    }
    const wwwAuthenticate = upstream.headers.get('www-authenticate')
    if (wwwAuthenticate) headers['WWW-Authenticate'] = wwwAuthenticate
    return new Response(upstream.body, { status: upstream.status, headers })
  }

  const body = upstream.body.pipeThrough(
    new TransformStream<Uint8Array, Uint8Array>({
      transform(chunk, controller) {
        armIdle()
        controller.enqueue(chunk)
      },
      flush() {
        clearIdle()
      },
    })
  )

  return new Response(body, {
    status: 200,
    headers: {
      'Content-Type': 'text/event-stream; charset=utf-8',
      'Cache-Control': 'no-cache, no-transform',
      Connection: 'keep-alive',
      'X-Accel-Buffering': 'no',
    },
  })
}
