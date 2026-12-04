import type { NextConfig } from "next";
import { PROXY_MAX_UPLOAD_MB } from "./src/lib/upload-limits";

// Next.js dev server blocks cross-origin requests (including the HMR
// websocket) from any host not in this list, to guard against DNS
// rebinding. Set NEXT_ALLOWED_DEV_ORIGINS (comma-separated hostnames, no
// protocol/port) to access the dev server from a LAN IP or custom hostname.
const allowedDevOrigins = process.env.NEXT_ALLOWED_DEV_ORIGINS
  ? process.env.NEXT_ALLOWED_DEV_ORIGINS.split(",").map((s) => s.trim()).filter(Boolean)
  : undefined;

const nextConfig: NextConfig = {
  // Enable standalone output for optimized Docker deployment
  output: "standalone",

  ...(allowedDevOrigins && allowedDevOrigins.length > 0 ? { allowedDevOrigins } : {}),

  // Experimental features
  experimental: {
    // Increase proxy body size limit for file uploads (default is 10MB)
    // This allows larger files to be uploaded through the /api/* rewrite proxy to FastAPI.
    // The Add Source dialog checks against the same value before uploading.
    proxyClientMaxBodySize: `${PROXY_MAX_UPLOAD_MB}mb`,
    // The rewrites proxy defaults to 30s (proxyTimeout || 30000 in
    // router-utils/proxy-request.js), which is shorter than the browser
    // client's own budget (DEFAULT_API_TIMEOUT_MS = 600000 in
    // src/lib/api/client.ts). Slow text searches then abort with
    // "Failed to proxy ... socket hang up" even though the API finishes.
    proxyTimeout: 600_000,
  } as NextConfig['experimental'],

  // Static security headers. The Content-Security-Policy is NOT here: it
  // needs a per-request nonce for Next's own inline scripts, so it is set in
  // src/proxy.ts (see the rationale there). Everything below is
  // request-independent and applies to every response, assets included.
  async headers() {
    return [
      {
        source: '/(.*)',
        headers: [
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
          // Legacy equivalent of CSP frame-ancestors 'self'.
          { key: 'X-Frame-Options', value: 'SAMEORIGIN' },
          // Nothing in the app uses these. Sensors/autoplay/PiP are left
          // unrestricted so the YouTube embed's `allow` list keeps working.
          { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=(), payment=(), usb=()' },
        ],
      },
      {
        // The Playground artifact frame. It is loaded only in a sandbox
        // without allow-same-origin (ArtifactFrame.tsx), so it runs on a null
        // origin and cannot read the app's storage or reach its API. Its own
        // policy lets the artifact run inline script (it is the artifact) and
        // load the bundled libraries, and keeps it off the network.
        source: '/playground-frame.html',
        headers: [
          {
            key: 'Content-Security-Policy',
            value: [
              "default-src 'none'",
              "script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:",
              "style-src 'self' 'unsafe-inline'",
              "img-src 'self' data: blob:",
              "font-src 'self' data:",
              "media-src 'self' data: blob:",
              "worker-src 'self' blob:",
              "connect-src data: blob:",
              // CSP does not cover WebRTC ICE (STUN hostnames leak data via DNS); block it.
              "webrtc 'block'",
              "form-action 'none'",
              "base-uri 'none'",
              "frame-ancestors 'self'",
            ].join('; '),
          },
          { key: 'Cache-Control', value: 'no-store' },
        ],
      },
      {
        // Module scripts and fonts fetched from a null-origin frame are
        // cross-origin requests: without this, three.js and KaTeX fonts fail.
        source: '/playground-libs/:path*',
        headers: [{ key: 'Access-Control-Allow-Origin', value: '*' }],
      },
    ]
  },

  // API Rewrites: Proxy /api/* requests to FastAPI backend
  // This simplifies reverse proxy configuration - users only need to proxy to port 8502
  // Next.js handles internal routing to the API backend on port 5055
  async rewrites() {
    // INTERNAL_API_URL: Where Next.js server-side should proxy API requests
    // Default: http://localhost:5055 (single-container deployment)
    // Override for multi-container: INTERNAL_API_URL=http://api-service:5055
    const internalApiUrl = process.env.INTERNAL_API_URL || 'http://localhost:5055'

    console.log(`[Next.js Rewrites] Proxying /api/* to ${internalApiUrl}/api/*`)

    // `fallback`, not a plain array: a plain array is applied *before* dynamic
    // routes, so it shadowed every route handler with a [param] in its path
    // (the streaming chats in src/app/api/**/[...]/route.ts) and sent them
    // through this proxy instead, which cuts responses off at 30 seconds.
    // As a fallback it only proxies what no route handler claims.
    return {
      beforeFiles: [],
      afterFiles: [],
      fallback: [
        {
          source: '/api/:path*',
          destination: `${internalApiUrl}/api/:path*`,
        },
      ],
    }
  },

  // Redirect the legacy credentials route to the canonical "Models" route so
  // existing bookmarks and links keep working.
  async redirects() {
    return [
      {
        source: '/settings/api-keys',
        destination: '/settings/models',
        permanent: true,
      },
    ]
  },
};

export default nextConfig;
