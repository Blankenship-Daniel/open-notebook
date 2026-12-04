'use client'

import { memo, useCallback, useMemo, useRef, useState } from 'react'
import { AlertTriangle, Download, Maximize2, X } from 'lucide-react'
import { useTranslation } from '@/lib/hooks/use-translation'
import { artifactFile } from '@/lib/utils/playground-camera'
import type { PlaygroundPane } from '@/lib/types/playground'
import { ArtifactFrame } from './ArtifactFrame'

const MIN_W = 220
const MIN_H = 140

export interface PaneActions {
  onPlace: (pane: PlaygroundPane, data: Partial<Pick<PlaygroundPane, 'x' | 'y' | 'w' | 'h'>>) => void
  onFront: (pane: PlaygroundPane) => void
  onRemove: (pane: PlaygroundPane) => void
  onLarge: (pane: PlaygroundPane) => void
  onFix: (pane: PlaygroundPane, error: string) => void
  setBusy: (busy: boolean) => void
}

interface BoardPaneProps extends PaneActions {
  pane: PlaygroundPane
  scale: number
  dark: boolean
}

/** Literal keys, so the locale scanner sees each one used. */
export const KIND_LABEL = {
  html: 'playground.kinds.html',
  markdown: 'playground.kinds.markdown',
  mermaid: 'playground.kinds.mermaid',
  svg: 'playground.kinds.svg',
  sheet: 'playground.kinds.sheet',
} as const

type Drag = { mode: 'move' | 'size'; px: number; py: number; dx: number; dy: number }

export function downloadArtifact(pane: PlaygroundPane) {
  const { name, type } = artifactFile(pane.title, pane.kind)
  const url = URL.createObjectURL(new Blob([pane.content], { type }))
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** One artifact lying on the board: a glass pane with a bar to drag it by. */
export const BoardPane = memo(function BoardPane({
  pane,
  scale,
  dark,
  onPlace,
  onFront,
  onRemove,
  onLarge,
  onFix,
  setBusy,
}: BoardPaneProps) {
  const { t } = useTranslation()
  const [drag, setDrag] = useState<Drag | null>(null)
  const dragRef = useRef<Drag | null>(null)
  // An error belongs to the frame that reported it: a new version of the artifact starts clean.
  // Hash the content: an edit that keeps the length (a colour swap) must still remount the frame.
  const contentHash = useMemo(() => hashString(pane.content), [pane.content])
  const frameKey = `${pane.kind}:${contentHash}:${dark}`
  const [reported, setReported] = useState<{ key: string; message: string } | null>(null)
  const error = reported?.key === frameKey ? reported.message : null
  const onFrameError = useCallback((message: string) => setReported({ key: frameKey, message }), [frameKey])

  const start = useCallback(
    (mode: Drag['mode']) => (e: React.PointerEvent<HTMLElement>) => {
      if (e.button !== 0) return
      if ((e.target as HTMLElement).closest('button') && mode === 'move') return
      e.stopPropagation()
      e.currentTarget.setPointerCapture(e.pointerId)
      const d = { mode, px: e.clientX, py: e.clientY, dx: 0, dy: 0 }
      dragRef.current = d
      setDrag(d)
      setBusy(true)
      onFront(pane)
    },
    [onFront, pane, setBusy]
  )

  const move = useCallback(
    (e: React.PointerEvent<HTMLElement>) => {
      const d = dragRef.current
      if (!d) return
      const next = { ...d, dx: (e.clientX - d.px) / scale, dy: (e.clientY - d.py) / scale }
      dragRef.current = next
      setDrag(next)
    },
    [scale]
  )

  const end = useCallback(() => {
    const d = dragRef.current
    dragRef.current = null
    setDrag(null)
    setBusy(false)
    if (!d || (Math.abs(d.dx) < 1 && Math.abs(d.dy) < 1)) return
    if (d.mode === 'move') {
      onPlace(pane, { x: Math.round(pane.x + d.dx), y: Math.round(pane.y + d.dy) })
    } else {
      onPlace(pane, {
        w: Math.round(Math.max(MIN_W, pane.w + d.dx)),
        h: Math.round(Math.max(MIN_H, pane.h + d.dy)),
      })
    }
  }, [onPlace, pane, setBusy])

  const x = pane.x + (drag?.mode === 'move' ? drag.dx : 0)
  const y = pane.y + (drag?.mode === 'move' ? drag.dy : 0)
  const w = Math.max(MIN_W, pane.w + (drag?.mode === 'size' ? drag.dx : 0))
  const h = Math.max(MIN_H, pane.h + (drag?.mode === 'size' ? drag.dy : 0))

  return (
    <section
      className="pg-pane glass"
      data-glass={pane.tint ?? 'frost'}
      style={{ left: x, top: y, width: w, height: h, zIndex: pane.z }}
      aria-label={pane.title}
      onPointerDown={(e) => {
        // Anywhere on a pane is the pane's, not the board's (no panning through it).
        e.stopPropagation()
      }}
    >
      <div
        className="pg-pane-bar"
        onPointerDown={start('move')}
        onPointerMove={move}
        onPointerUp={end}
        onPointerCancel={end}
        onDoubleClick={() => onLarge(pane)}
      >
        <span className="pg-pane-title" title={pane.title}>
          {pane.title}
        </span>
        <span className="pg-pane-kind">{t(KIND_LABEL[pane.kind])}</span>
        {error && (
          <button
            type="button"
            className="pg-icon"
            data-tone="warn"
            title={`${t('playground.scriptError')}: ${error}. ${t('playground.askToFix')}`}
            aria-label={t('playground.askToFix')}
            onClick={() => onFix(pane, error)}
          >
            <AlertTriangle className="h-4 w-4" />
          </button>
        )}
        <button
          type="button"
          className="pg-icon"
          title={t('playground.openLarge')}
          aria-label={t('playground.openLarge')}
          onClick={() => onLarge(pane)}
        >
          <Maximize2 className="h-4 w-4" />
        </button>
        <button
          type="button"
          className="pg-icon"
          title={t('common.download')}
          aria-label={t('common.download')}
          onClick={() => downloadArtifact(pane)}
        >
          <Download className="h-4 w-4" />
        </button>
        <button
          type="button"
          className="pg-icon"
          title={t('playground.removePane')}
          aria-label={t('playground.removePane')}
          onClick={() => onRemove(pane)}
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="pg-pane-body">
        <ArtifactFrame
          key={frameKey}
          kind={pane.kind}
          content={pane.content}
          title={pane.title}
          dark={dark}
          onError={onFrameError}
        />
      </div>
      <div
        className="pg-resize"
        role="presentation"
        title={t('playground.resize')}
        onPointerDown={start('size')}
        onPointerMove={move}
        onPointerUp={end}
        onPointerCancel={end}
      />
    </section>
  )
})

function hashString(text: string): string {
  let h = 5381
  for (let i = 0; i < text.length; i++) h = ((h << 5) + h + text.charCodeAt(i)) | 0
  return `${text.length}.${(h >>> 0).toString(36)}`
}
