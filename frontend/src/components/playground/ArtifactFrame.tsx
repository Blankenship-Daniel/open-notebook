'use client'

import { useEffect, useRef } from 'react'
import type { PaneKind } from '@/lib/types/playground'

interface ArtifactFrameProps {
  kind: PaneKind
  content: string
  title: string
  dark: boolean
  onError?: (message: string) => void
}

/**
 * One artifact, run in /playground-frame.html. The sandbox has no
 * allow-same-origin, so the artifact gets a null origin: it cannot read the
 * app's storage (the auth token) or call the API, and the frame's own CSP
 * keeps it off the network. allow-downloads lets a sheet save its .xlsx.
 *
 * The frame says "ready", is sent the artifact once, and writes it over
 * itself; a change of content mounts a new frame (the caller keys it).
 */
export function ArtifactFrame({ kind, content, title, dark, onError }: ArtifactFrameProps) {
  const ref = useRef<HTMLIFrameElement>(null)
  const onErrorRef = useRef(onError)
  useEffect(() => {
    onErrorRef.current = onError
  }, [onError])

  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      const win = ref.current?.contentWindow
      if (!win || e.source !== win) return
      const data = e.data as { type?: string; message?: string } | null
      if (data?.type === 'ready') {
        // The frame is on a null origin, so '*' is the only target that reaches it;
        // the message goes to this frame's window alone.
        win.postMessage({ type: 'render', kind, content, title, dark }, '*')
      } else if (data?.type === 'pg-error' && typeof data.message === 'string') {
        onErrorRef.current?.(data.message)
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [kind, content, title, dark])

  return (
    <iframe
      ref={ref}
      src="/playground-frame.html"
      title={title}
      sandbox="allow-scripts allow-downloads"
      style={{ colorScheme: dark ? 'dark' : 'light' }}
    />
  )
}
