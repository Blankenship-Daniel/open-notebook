'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { playgroundApi } from '@/lib/api/playground'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { getApiTimeoutMs } from '@/lib/config'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import type {
  PlaygroundBoard,
  PlaygroundBoardUpdate,
  PlaygroundPane,
  PlaygroundPaneUpdate,
  PlaygroundStreamEvent,
} from '@/lib/types/playground'

export function usePlaygroundBoards() {
  return useQuery({
    queryKey: QUERY_KEYS.playgroundBoards,
    queryFn: playgroundApi.listBoards,
  })
}

export function usePlaygroundBoard(id: string | null) {
  return useQuery({
    queryKey: QUERY_KEYS.playgroundBoard(id ?? ''),
    queryFn: () => playgroundApi.getBoard(id as string),
    enabled: !!id,
  })
}

/** Writes into the cached board, so pane moves and agent events show at once. */
export function useBoardCache() {
  const queryClient = useQueryClient()
  return useCallback(
    (id: string, update: (board: PlaygroundBoard) => PlaygroundBoard) => {
      queryClient.setQueryData<PlaygroundBoard>(QUERY_KEYS.playgroundBoard(id), (prev) =>
        prev ? update(prev) : prev
      )
    },
    [queryClient]
  )
}

export function upsertPane(board: PlaygroundBoard, pane: PlaygroundPane): PlaygroundBoard {
  const exists = board.panes.some((p) => p.id === pane.id)
  return {
    ...board,
    panes: exists ? board.panes.map((p) => (p.id === pane.id ? pane : p)) : [...board.panes, pane],
  }
}

function useErrorToast() {
  const { t } = useTranslation()
  return useCallback(
    (error: unknown) => {
      toast.error(t('common.error'), {
        description: getApiErrorMessage(error, (key) => t(key)),
      })
    },
    [t]
  )
}

export function useCreateBoard() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: playgroundApi.createBoard,
    onSuccess: (board) => {
      queryClient.setQueryData(QUERY_KEYS.playgroundBoard(board.id), board)
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.playgroundBoards })
    },
    onError,
  })
}

export function useUpdateBoard() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: PlaygroundBoardUpdate }) =>
      playgroundApi.updateBoard(id, data),
    onSuccess: (board, { data }) => {
      // A camera save must not replace panes being dragged in the cache.
      if (data.viewport && Object.keys(data).length === 1) return
      queryClient.setQueryData<PlaygroundBoard>(QUERY_KEYS.playgroundBoard(board.id), (prev) =>
        prev ? { ...prev, name: board.name, notebook_ids: board.notebook_ids } : board
      )
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.playgroundBoards })
    },
    onError,
  })
}

export function useDuplicateBoard() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: playgroundApi.duplicateBoard,
    onSuccess: (board) => {
      queryClient.setQueryData(QUERY_KEYS.playgroundBoard(board.id), board)
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.playgroundBoards })
    },
    onError,
  })
}

export function useDeleteBoard() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: playgroundApi.deleteBoard,
    onSuccess: (_, id) => {
      queryClient.removeQueries({ queryKey: QUERY_KEYS.playgroundBoard(id) })
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.playgroundBoards })
    },
    onError,
  })
}

export function useClearBoard() {
  const queryClient = useQueryClient()
  const patch = useBoardCache()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: playgroundApi.clearBoard,
    onSuccess: (_, id) => {
      patch(id, (b) => ({ ...b, panes: [] }))
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.playgroundBoards })
    },
    onError,
  })
}

export function useRestorePanes() {
  const queryClient = useQueryClient()
  const patch = useBoardCache()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: ({ boardId, panes }: { boardId: string; panes: PlaygroundPane[] }) =>
      playgroundApi.restorePanes(
        boardId,
        panes.map(({ title, kind, content, x, y, w, h, z, tint }) => ({
          title,
          kind,
          content,
          x,
          y,
          w,
          h,
          z,
          tint: tint ?? null,
        }))
      ),
    onSuccess: (restored, { boardId }) => {
      patch(boardId, (b) => restored.reduce(upsertPane, b))
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.playgroundBoards })
    },
    onError,
  })
}

export function useUpdatePane() {
  const patch = useBoardCache()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: ({ id, data }: { id: string; boardId: string; data: PlaygroundPaneUpdate }) =>
      playgroundApi.updatePane(id, data),
    // Optimistic: the pane is already where the person put it.
    onMutate: ({ id, boardId, data }) => {
      patch(boardId, (b) => ({
        ...b,
        panes: b.panes.map((p) => (p.id === id ? { ...p, ...data } : p)),
      }))
    },
    onError,
  })
}

export function useDeletePane() {
  const patch = useBoardCache()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: ({ id }: { id: string; boardId: string }) => playgroundApi.deletePane(id),
    onMutate: ({ id, boardId }) => {
      patch(boardId, (b) => ({ ...b, panes: b.panes.filter((p) => p.id !== id) }))
    },
    onError,
  })
}

interface ChatState {
  isStreaming: boolean
  status: string | null
}

/**
 * One agent turn at a time, streamed. Panes the agent makes are written into
 * the cached board as they arrive (and passed to onPane, so the page can show
 * them); the user's and the agent's messages are appended the same way.
 */
export function usePlaygroundChat(onPane?: (pane: PlaygroundPane, op: 'created' | 'updated') => void) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const patch = useBoardCache()
  const [state, setState] = useState<ChatState>({ isStreaming: false, status: null })
  const abortRef = useRef<AbortController | null>(null)
  const idleRef = useRef<NodeJS.Timeout | null>(null)
  const mountedRef = useRef(true)
  const onPaneRef = useRef(onPane)
  useEffect(() => {
    onPaneRef.current = onPane
  }, [onPane])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      if (idleRef.current) clearTimeout(idleRef.current)
      abortRef.current?.abort()
    }
  }, [])

  const finish = useCallback(() => {
    if (idleRef.current) clearTimeout(idleRef.current)
    idleRef.current = null
    if (mountedRef.current) setState({ isStreaming: false, status: null })
  }, [])

  // Idle watchdog, re-armed on every chunk (same budget as the API client; 0 disables).
  const armIdle = useCallback(() => {
    if (idleRef.current) clearTimeout(idleRef.current)
    const ms = getApiTimeoutMs()
    if (ms <= 0) return
    idleRef.current = setTimeout(() => {
      abortRef.current?.abort()
      finish()
      // The server sends keepalives while the model works, so silence this long
      // means the stream is truly stuck: say so instead of just dropping the spinner.
      toast.error(t('playground.agentFailed'), { description: t('playground.timedOut') })
    }, ms)
  }, [finish, t])

  const stop = useCallback(() => {
    abortRef.current?.abort()
    finish()
  }, [finish])

  const send = useCallback(
    async (boardId: string, message: string) => {
      const text = message.trim()
      if (!text) return
      abortRef.current?.abort()
      const controller = new AbortController()
      abortRef.current = controller
      setState({ isStreaming: true, status: t('playground.thinking') })
      patch(boardId, (b) => ({
        ...b,
        messages: [...b.messages, { role: 'user', content: text, at: new Date().toISOString() }],
      }))
      armIdle()

      try {
        const body = await playgroundApi.chat(boardId, text, controller.signal)
        const reader = body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        while (true) {
          const { done, value } = await reader.read()
          if (done) break
          armIdle()
          buffer += decoder.decode(value, { stream: true })
          const lines = buffer.split('\n')
          // The last line may be incomplete: keep it for the next read.
          buffer = lines.pop() || ''
          for (const line of lines) {
            if (!line.startsWith('data: ')) continue
            const json = line.slice(6).trim()
            if (!json) continue
            let event: PlaygroundStreamEvent
            try {
              event = JSON.parse(json)
            } catch {
              continue // an incomplete or malformed event; skip it
            }
            if (event.type === 'status') {
              if (mountedRef.current) setState({ isStreaming: true, status: event.label })
            } else if (event.type === 'pane') {
              patch(boardId, (b) => upsertPane(b, event.pane))
              onPaneRef.current?.(event.pane, event.op)
            } else if (event.type === 'message') {
              patch(boardId, (b) => ({
                ...b,
                messages: [
                  ...b.messages,
                  { role: 'assistant', content: event.content, panes: event.panes, at: new Date().toISOString() },
                ],
              }))
            } else if (event.type === 'error') {
              toast.error(t('playground.agentFailed'), { description: event.message })
            }
          }
        }
      } catch (error) {
        if (!(error instanceof DOMException && error.name === 'AbortError')) {
          toast.error(t('playground.agentFailed'), {
            description: getApiErrorMessage(error, (key) => t(key)),
          })
        }
      } finally {
        if (abortRef.current === controller) {
          finish()
          queryClient.invalidateQueries({ queryKey: QUERY_KEYS.playgroundBoards })
        }
      }
    },
    [armIdle, finish, patch, queryClient, t]
  )

  return { ...state, send, stop }
}
