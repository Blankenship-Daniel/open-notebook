import { NextResponse } from 'next/server'
import type { NextRequest } from 'next/server'

const isDev = process.env.NODE_ENV !== 'production'

// Content-Security-Policy, built per request around a nonce.
//
// Why a nonce and not a static hash in next.config.ts `headers()`: the only
// inline script we author (the theme bootstrap in lib/theme-script.ts) is
// hashable, but the App Router also inlines its own per-page RSC payload
// scripts (`self.__next_f.push(...)`) which cannot be hashed ahead of time.
// A hash-only `script-src` would block those and break hydration; adding
// 'unsafe-inline' next to a hash makes CSP3 browsers ignore the
// 'unsafe-inline' anyway. Next.js reads the nonce from this request header
// and stamps it on every script it emits; app/layout.tsx applies it to the
// theme script. Reading `headers()` there forces dynamic rendering, which the
// nonce requires (a prerendered page would carry a stale nonce).
//
// Rationale for the broad bits:
// - connect-src allows any http(s)/ws(s) origin because API_URL is a runtime
//   setting and the API may live on another origin/port (the default is the
//   same-origin rewrite, but a static policy can't know). Pinning it would
//   need the policy to be derived from API_URL; the token-theft protection
//   we actually want here comes from script-src, so this is an accepted
//   trade-off.
// - style-src 'unsafe-inline': Tailwind runtime utilities, KaTeX, Radix and
//   Next itself all set inline styles.
// - img-src allows remote http(s) images because markdown from scraped
//   sources and LLM answers embeds them.
// - media-src blob: is the podcast audio object URL (EpisodeCard.tsx).
// - frame-src is the YouTube embed (SourceDetailContent.tsx) and 'self' for the
//   Playground artifact frame (/playground-frame.html, ArtifactFrame.tsx).
// - 'unsafe-eval' is required by the dev server (source maps / HMR) only.
function buildCsp(nonce: string): string {
  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}'${isDev ? " 'unsafe-eval'" : ''}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: http: https:",
    "media-src 'self' blob:",
    "font-src 'self' data:",
    "connect-src 'self' http: https: ws: wss:",
    "frame-src 'self' https://www.youtube.com https://www.youtube-nocookie.com",
    "frame-ancestors 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "worker-src 'self' blob:",
  ].join('; ')
}

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl

  const nonce = btoa(crypto.randomUUID())
  const csp = buildCsp(nonce)

  // Redirect root to notebooks
  if (pathname === '/') {
    const redirect = NextResponse.redirect(new URL('/notebooks', request.url))
    redirect.headers.set('Content-Security-Policy', csp)
    return redirect
  }

  // Next.js picks the nonce up from the CSP *request* header; x-nonce is
  // for our own layout. The *response* header is what the browser enforces.
  const requestHeaders = new Headers(request.headers)
  requestHeaders.set('x-nonce', nonce)
  requestHeaders.set('Content-Security-Policy', csp)

  const response = NextResponse.next({ request: { headers: requestHeaders } })
  response.headers.set('Content-Security-Policy', csp)
  return response
}

export const config = {
  matcher: [
    {
      // Documents only: API routes and static assets don't execute scripts
      // in a document context. Prefetches are skipped so a prefetched RSC
      // payload isn't tied to a nonce the eventual document doesn't have.
      // The Playground frame and its libraries carry their own policy
      // (next.config.ts) and must not get this nonce-only one.
      source: '/((?!api|_next/static|_next/image|favicon.ico|playground-frame|playground-libs).*)',
      missing: [
        { type: 'header', key: 'next-router-prefetch' },
        { type: 'header', key: 'purpose', value: 'prefetch' },
      ],
    },
  ],
}
