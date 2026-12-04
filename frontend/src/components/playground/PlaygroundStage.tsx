'use client'

import './playground.css'

import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { Download, X } from 'lucide-react'
import { toast } from 'sonner'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import {
  useClearBoard,
  useCreateBoard,
  useDeleteBoard,
  useDeletePane,
  useDuplicateBoard,
  usePlaygroundBoard,
  usePlaygroundBoards,
  usePlaygroundChat,
  useRestorePanes,
  useUpdateBoard,
  useUpdatePane,
} from '@/lib/hooks/use-playground'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useTheme } from '@/lib/stores/theme-store'
import {
  bounds,
  centerOn,
  clampScale,
  fitCamera,
  isInView,
  latticeTile,
  type Rect,
  zoomAt,
} from '@/lib/utils/playground-camera'
import type { PlaygroundPane, PlaygroundViewport } from '@/lib/types/playground'
import { AgentPane } from './AgentPane'
import { ArtifactFrame } from './ArtifactFrame'
import { BoardMenu } from './BoardMenu'
import { BoardPane, downloadArtifact, KIND_LABEL } from './BoardPane'

const HEX = 28 // the lattice's hexagon, centre to corner, at 100%
const LAST_BOARD = 'playground-last-board'
const SIDE_OPEN = 'playground-agent-open'
const NEW_CAMERA: PlaygroundViewport = { x: 48, y: 96, s: 1 }

function readStore(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}
function writeStore(key: string, value: string) {
  try {
    localStorage.setItem(key, value)
  } catch {
    /* storage is a convenience */
  }
}

const reducedMotion = () =>
  typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

export function PlaygroundStage() {
  const { t } = useTranslation()
  const { isDark } = useTheme()
  const router = useRouter()
  const params = useSearchParams()
  const latticeId = useId().replace(/:/g, '')

  // ---- which board ------------------------------------------------------
  const urlId = params.get('board')
  const { data: boards = [], isLoading: boardsLoading } = usePlaygroundBoards()
  const [lastUsed] = useState(() => readStore(LAST_BOARD))
  // The board chosen on this page (null: a new, unsaved board). Until one is chosen, the
  // address decides, then the board last used, then the newest. It is held here, not read
  // back from the address, which only updates after the navigation lands.
  const [selected, setSelected] = useState<string | null | undefined>(undefined)
  const [seenUrl, setSeenUrl] = useState(urlId)
  if (urlId !== seenUrl) {
    // The address changed under us (back/forward, a pasted link): follow it.
    setSeenUrl(urlId)
    if (urlId) setSelected(urlId)
  }
  const boardId =
    selected !== undefined
      ? selected
      : urlId ?? boards.find((b) => b.id === lastUsed)?.id ?? boards[0]?.id ?? null
  const { data: board, isLoading: boardLoading } = usePlaygroundBoard(boardId)
  const [draftName, setDraftName] = useState<string | null>(null)
  const [draftScope, setDraftScope] = useState<string[]>([])

  useEffect(() => {
    if (boardId) writeStore(LAST_BOARD, boardId)
  }, [boardId])

  const go = useCallback(
    (id: string | null) => {
      setSelected(id)
      router.replace(id ? `/playground?board=${encodeURIComponent(id)}` : '/playground')
    },
    [router]
  )

  const panes = useMemo(() => board?.panes ?? [], [board?.panes])
  const name = board?.name ?? draftName ?? t('playground.untitledBoard')
  const scope = board?.notebook_ids ?? draftScope

  // ---- mutations --------------------------------------------------------
  const createBoard = useCreateBoard()
  const updateBoard = useUpdateBoard()
  const duplicateBoard = useDuplicateBoard()
  const deleteBoard = useDeleteBoard()
  const clearBoard = useClearBoard()
  const restorePanes = useRestorePanes()
  const updatePane = useUpdatePane()
  const deletePane = useDeletePane()

  // ---- camera -----------------------------------------------------------
  const rootRef = useRef<HTMLDivElement>(null)
  const boardRef = useRef<HTMLDivElement>(null)
  const headRef = useRef<HTMLElement>(null)
  const keysRef = useRef<HTMLDivElement>(null)
  const [cam, setCam] = useState<PlaygroundViewport>(NEW_CAMERA)
  const camRef = useRef(cam)
  const dirty = useRef(false) // the person moved the camera: save it
  const animRef = useRef<number | null>(null)
  const [sideOpen, setSideOpen] = useState(() => readStore(SIDE_OPEN) !== 'false')
  const [busy, setBusyState] = useState<'pan' | 'drag' | null>(null)
  const [large, setLarge] = useState<string | null>(null)

  const setCamera = useCallback((next: PlaygroundViewport, save = true) => {
    camRef.current = next
    if (save) dirty.current = true
    setCam(next)
  }, [])

  /** The part of the board the glass leaves free, in board-element pixels. */
  const viewRect = useCallback((): Rect => {
    const root = rootRef.current?.getBoundingClientRect()
    if (!root) return { x: 0, y: 0, w: 800, h: 600 }
    const head = headRef.current?.getBoundingClientRect()
    const keys = keysRef.current?.getBoundingClientRect()
    const side = rootRef.current?.querySelector('.pg-side')?.getBoundingClientRect()
    const wide = root.width >= 720
    const top = (head ? head.bottom - root.top : 0) + 8
    let right = root.width - 16
    let bottom = (keys ? keys.top - root.top : root.height) - 8
    if (side && side.width > 0) {
      if (wide) right = side.left - root.left - 16
      else bottom = Math.min(bottom, side.top - root.top - 8)
    }
    return { x: 16, y: top, w: Math.max(80, right - 16), h: Math.max(80, bottom - top) }
  }, [])

  const animateTo = useCallback(
    (target: PlaygroundViewport) => {
      if (animRef.current) cancelAnimationFrame(animRef.current)
      if (reducedMotion()) return setCamera(target)
      const from = camRef.current
      const t0 = performance.now()
      const step = (now: number) => {
        const k = Math.min(1, (now - t0) / 280)
        const e = 1 - Math.pow(1 - k, 3)
        setCamera({
          x: from.x + (target.x - from.x) * e,
          y: from.y + (target.y - from.y) * e,
          s: from.s + (target.s - from.s) * e,
        })
        animRef.current = k < 1 ? requestAnimationFrame(step) : null
      }
      animRef.current = requestAnimationFrame(step)
    },
    [setCamera]
  )

  const fit = useCallback(() => {
    const box = bounds(panes)
    if (box) animateTo(fitCamera(box, viewRect()))
  }, [animateTo, panes, viewRect])

  const showPane = useCallback(
    (pane: PlaygroundPane) => {
      setLarge(null)
      const view = viewRect()
      const s = camRef.current.s
      // Zoom out if the pane would not fit at the current scale.
      const fits = pane.w * s <= view.w && pane.h * s <= view.h
      animateTo(fits ? centerOn(camRef.current, pane, view) : fitCamera(pane, view))
    },
    [animateTo, viewRect]
  )

  // Load the camera the board was left at (or fit its panes) once per board. It runs on the
  // next frame, once the glass has laid out, since fitting measures the free view.
  const loadedFor = useRef<string | null>(null)
  useEffect(() => {
    const key = boardId ?? 'new'
    if (loadedFor.current === key) return
    if (boardId !== null && (!board || board.id !== boardId)) return
    const frame = requestAnimationFrame(() => {
      loadedFor.current = key
      if (!board || boardId === null) return setCamera(NEW_CAMERA, false)
      const v = board.viewport
      const untouched = !v || (v.x === 0 && v.y === 0 && v.s === 1)
      const box = untouched ? bounds(board.panes) : null
      if (box) setCamera(fitCamera(box, viewRect()), false)
      else setCamera(untouched ? NEW_CAMERA : { x: v.x, y: v.y, s: clampScale(v.s) }, false)
    })
    return () => cancelAnimationFrame(frame)
  }, [board, boardId, setCamera, viewRect])

  // Save the camera a moment after the person stops moving it.
  useEffect(() => {
    if (!boardId || !dirty.current) return
    const id = setTimeout(() => {
      dirty.current = false
      const { x, y, s } = camRef.current
      updateBoard.mutate({ id: boardId, data: { viewport: { x: Math.round(x), y: Math.round(y), s } } })
    }, 800)
    return () => clearTimeout(id)
    // updateBoard is a fresh object each render; its mutate is stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cam, boardId])

  // ---- panning and zooming the board ------------------------------------
  const panRef = useRef<{ px: number; py: number; x: number; y: number } | null>(null)
  const onBoardDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return
    if (animRef.current) cancelAnimationFrame(animRef.current)
    e.currentTarget.setPointerCapture(e.pointerId)
    panRef.current = { px: e.clientX, py: e.clientY, x: camRef.current.x, y: camRef.current.y }
    setBusyState('pan')
  }
  const onBoardMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const p = panRef.current
    if (!p) return
    setCamera({ ...camRef.current, x: p.x + e.clientX - p.px, y: p.y + e.clientY - p.py })
  }
  const onBoardUp = () => {
    panRef.current = null
    setBusyState(null)
  }

  useEffect(() => {
    const el = boardRef.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      if (animRef.current) cancelAnimationFrame(animRef.current)
      const r = el.getBoundingClientRect()
      // Trackpad pinches arrive as ctrl+wheel with small deltas; scale them up.
      const delta = e.ctrlKey ? e.deltaY * 8 : e.deltaY
      setCamera(zoomAt(camRef.current, Math.exp(-delta * 0.0015), e.clientX - r.left, e.clientY - r.top))
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [setCamera])

  const resetZoom = () => {
    const v = viewRect()
    animateTo(zoomAt(camRef.current, 1 / camRef.current.s, v.x + v.w / 2, v.y + v.h / 2))
  }

  // ---- the agent ----------------------------------------------------------
  const onPane = useCallback(
    (pane: PlaygroundPane, op: 'created' | 'updated') => {
      if (op === 'created' && !isInView(camRef.current, pane, viewRect())) showPane(pane)
    },
    [showPane, viewRect]
  )
  const chat = usePlaygroundChat(onPane)
  const { stop: stopChat } = chat

  // A turn belongs to its board: switching to another board stops it. (A new board getting
  // its id on its first message is the same board, so that does not.)
  const prevBoard = useRef(boardId)
  useEffect(() => {
    if (prevBoard.current && prevBoard.current !== boardId) stopChat()
    prevBoard.current = boardId
  }, [boardId, stopChat])

  const send = useCallback(
    async (text: string) => {
      let id = boardId
      if (!id) {
        const created = await createBoard.mutateAsync({
          name: draftName ?? t('playground.untitledBoard'),
          notebook_ids: draftScope,
        })
        id = created.id
        loadedFor.current = id // keep the camera where it is
        setDraftName(null)
        setDraftScope([])
        go(id)
      }
      chat.send(id, text)
    },
    [boardId, chat, createBoard, draftName, draftScope, go, t]
  )

  // ---- pane actions -------------------------------------------------------
  const maxZ = useMemo(() => panes.reduce((m, p) => Math.max(m, p.z), 0), [panes])
  const setBusy = useCallback((b: boolean) => setBusyState(b ? 'drag' : null), [])
  const onPlace = useCallback(
    (pane: PlaygroundPane, data: Partial<Pick<PlaygroundPane, 'x' | 'y' | 'w' | 'h'>>) =>
      updatePane.mutate({ id: pane.id, boardId: pane.board, data }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  )
  const maxZRef = useRef(maxZ)
  useEffect(() => {
    maxZRef.current = maxZ
  }, [maxZ])
  const onFront = useCallback(
    (pane: PlaygroundPane) => {
      if (pane.z >= maxZRef.current) return
      const z = maxZRef.current + 1
      maxZRef.current = z
      updatePane.mutate({ id: pane.id, boardId: pane.board, data: { z } })
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  )
  const onRemove = useCallback(
    (pane: PlaygroundPane) => {
      deletePane.mutate(
        { id: pane.id, boardId: pane.board },
        {
          onSuccess: () =>
            toast(t('playground.paneRemoved'), {
              duration: 8000,
              action: {
                label: t('playground.undo'),
                onClick: () => restorePanes.mutate({ boardId: pane.board, panes: [pane] }),
              },
            }),
        }
      )
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [t]
  )
  const onLarge = useCallback((pane: PlaygroundPane) => setLarge(pane.id), [])
  const sendRef = useRef(send)
  useEffect(() => {
    sendRef.current = send
  }, [send])
  const onFix = useCallback(
    (pane: PlaygroundPane, error: string) => {
      if (!sideOpen) setSideOpen(true)
      sendRef.current(t('playground.fixPrompt', { title: pane.title, id: pane.id, error }))
    },
    [sideOpen, t]
  )

  useEffect(() => {
    if (!large) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setLarge(null)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [large])

  // ---- board menu ---------------------------------------------------------
  const onClear = async () => {
    if (!boardId) return
    const removed = await clearBoard.mutateAsync(boardId)
    toast(t('playground.cleared'), {
      duration: 8000,
      action: {
        label: t('playground.undo'),
        onClick: () => restorePanes.mutate({ boardId, panes: removed }),
      },
    })
  }

  const onDelete = async () => {
    if (!boardId) return
    await deleteBoard.mutateAsync(boardId)
    const next = boards.find((b) => b.id !== boardId)
    go(next?.id ?? null)
  }

  const toggleSide = () => {
    setSideOpen((open) => {
      writeStore(SIDE_OPEN, String(!open))
      return !open
    })
  }

  // ---- render -------------------------------------------------------------
  const tile = latticeTile(HEX * cam.s)
  const largePane = large ? panes.find((p) => p.id === large) : undefined
  const loading = (selected === undefined && !urlId && boardsLoading) || (boardId !== null && boardLoading && !board)

  return (
    <div className="pg-root" ref={rootRef}>
      <div
        className="pg-board"
        ref={boardRef}
        data-busy={busy ?? undefined}
        onPointerDown={onBoardDown}
        onPointerMove={onBoardMove}
        onPointerUp={onBoardUp}
        onPointerCancel={onBoardUp}
      >
        <svg className="pg-lattice" aria-hidden>
          <defs>
            <pattern
              id={latticeId}
              patternUnits="userSpaceOnUse"
              width={tile.w}
              height={tile.h}
              patternTransform={`translate(${cam.x} ${cam.y})`}
            >
              <path d={tile.d} fill="none" strokeWidth={1} />
            </pattern>
          </defs>
          <rect width="100%" height="100%" fill={`url(#${latticeId})`} />
        </svg>
        <div className="pg-world" style={{ transform: `translate(${cam.x}px, ${cam.y}px) scale(${cam.s})` }}>
          {panes.map((pane) => (
            <BoardPane
              key={pane.id}
              pane={pane}
              scale={cam.s}
              dark={isDark}
              onPlace={onPlace}
              onFront={onFront}
              onRemove={onRemove}
              onLarge={onLarge}
              onFix={onFix}
              setBusy={setBusy}
            />
          ))}
        </div>
        {loading ? (
          <div className="pg-empty">
            <LoadingSpinner />
          </div>
        ) : (
          panes.length === 0 && (
            <div className="pg-empty glass" data-glass="clear">
              <strong>{t('playground.emptyTitle')}</strong>
              <p>{t('playground.emptyBody')}</p>
            </div>
          )
        )}
      </div>

      <div className="pg-stage" data-side={sideOpen ? 'open' : 'shut'}>
        <header className="pg-head glass" ref={headRef}>
          <h1>{t('playground.title')}</h1>
          <BoardMenu
            name={name}
            saved={!!boardId}
            paneCount={panes.length}
            boards={boards}
            currentId={boardId}
            onRename={(next) =>
              boardId ? updateBoard.mutate({ id: boardId, data: { name: next } }) : setDraftName(next)
            }
            onDuplicate={async () => {
              if (!boardId) return
              const copy = await duplicateBoard.mutateAsync(boardId)
              go(copy.id)
            }}
            onNew={() => {
              setDraftName(null)
              setDraftScope([])
              go(null)
            }}
            onSwitch={(id) => go(id)}
            onClear={onClear}
            onDelete={onDelete}
          />
        </header>

        {sideOpen && (
          <AgentPane
            messages={board?.messages ?? []}
            panes={panes}
            scope={scope}
            onScope={(ids) =>
              boardId ? updateBoard.mutate({ id: boardId, data: { notebook_ids: ids } }) : setDraftScope(ids)
            }
            onSend={send}
            onStop={chat.stop}
            onShowPane={showPane}
            isStreaming={chat.isStreaming || createBoard.isPending}
            status={chat.status}
          />
        )}

        <div className="pg-keys" ref={keysRef}>
          <button
            type="button"
            className="pg-key glass"
            data-glass="clear"
            aria-pressed={!sideOpen}
            onClick={toggleSide}
          >
            {sideOpen ? t('playground.hideAgent') : t('playground.showAgent')}
          </button>
          <button
            type="button"
            className="pg-key glass"
            data-glass="clear"
            onClick={fit}
            disabled={panes.length === 0}
          >
            {t('playground.fit')}
          </button>
          <button
            type="button"
            className="pg-key pg-zoom glass"
            data-glass="clear"
            onClick={resetZoom}
            title={t('playground.resetZoom')}
            aria-label={t('playground.resetZoom')}
          >
            {Math.round(cam.s * 100)}%
          </button>
        </div>
      </div>

      {largePane && (
        <section className="pg-large glass" aria-label={largePane.title}>
          <div className="pg-pane-bar" style={{ cursor: 'default' }}>
            <span className="pg-pane-title">{largePane.title}</span>
            <span className="pg-pane-kind">{t(KIND_LABEL[largePane.kind])}</span>
            <button
              type="button"
              className="pg-icon"
              title={t('common.download')}
              aria-label={t('common.download')}
              onClick={() => downloadArtifact(largePane)}
            >
              <Download className="h-4 w-4" />
            </button>
            <button
              type="button"
              className="pg-icon"
              title={t('playground.backToBoard')}
              aria-label={t('playground.backToBoard')}
              onClick={() => setLarge(null)}
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="pg-pane-body">
            <ArtifactFrame
              key={`${largePane.id}:${largePane.updated ?? ''}:${largePane.content.length}:${isDark}`}
              kind={largePane.kind}
              content={largePane.content}
              title={largePane.title}
              dark={isDark}
            />
          </div>
        </section>
      )}
    </div>
  )
}
