'use client'

import { useState, useCallback, useRef, useEffect } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { useTranslation } from '@/lib/hooks/use-translation'
import { sourceChatApi } from '@/lib/api/source-chat'
import { createSseParser } from '@/lib/utils/sse'
import {
  SourceChatSession,
  SourceChatMessage,
  SourceChatContextIndicator,
  CreateSourceChatSessionRequest,
  UpdateSourceChatSessionRequest
} from '@/lib/types/api'

export function useSourceChat(sourceId: string) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null)
  const [messages, setMessages] = useState<SourceChatMessage[]>([])
  const [isStreaming, setIsStreaming] = useState(false)
  // Same as isStreaming, but readable from the session effect without re-running it
  const streamingRef = useRef(false)
  const [contextIndicators, setContextIndicators] = useState<SourceChatContextIndicator | null>(null)
  const abortControllerRef = useRef<AbortController | null>(null)
  const mountedRef = useRef(true)

  // Abort an in-flight stream when the panel unmounts so the LLM run stops
  // server-side and no state updates land on an unmounted component.
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      abortControllerRef.current?.abort()
      abortControllerRef.current = null
    }
  }, [])

  // Fetch sessions
  const { data: sessions = [], isLoading: loadingSessions, refetch: refetchSessions } = useQuery<SourceChatSession[]>({
    queryKey: ['sourceChatSessions', sourceId],
    queryFn: () => sourceChatApi.listSessions(sourceId),
    enabled: !!sourceId
  })

  // Fetch current session with messages
  const { data: currentSession, refetch: refetchCurrentSession } = useQuery({
    queryKey: ['sourceChatSession', sourceId, currentSessionId],
    queryFn: () => sourceChatApi.getSession(sourceId, currentSessionId!),
    enabled: !!sourceId && !!currentSessionId
  })

  // Update messages when session changes. Skipped while an answer is
  // streaming: the session can load mid-stream without the new messages, and
  // would hide them until the stream ends (#1391).
  useEffect(() => {
    if (currentSession?.messages && !streamingRef.current) {
      setMessages(currentSession.messages)
    }
  }, [currentSession])

  // The badge follows the session payload, and clears when the session goes
  // away (deleted / switched). Adjusted during render (React's "adjusting
  // state when a prop changes") rather than in the effect above.
  const [prevSession, setPrevSession] = useState(currentSession)
  if (currentSession !== prevSession) {
    setPrevSession(currentSession)
    setContextIndicators(currentSession?.context_indicators ?? null)
  }

  // Auto-select most recent session when sessions are loaded (sessions are
  // sorted by created date desc from API). Conditional, so it settles after
  // one extra render instead of an effect round-trip.
  if (sessions.length > 0 && !currentSessionId) {
    setCurrentSessionId(sessions[0].id)
  }

  // Create session mutation
  const createSessionMutation = useMutation({
    mutationFn: (data: Omit<CreateSourceChatSessionRequest, 'source_id'>) => 
      sourceChatApi.createSession(sourceId, data),
    onSuccess: (newSession) => {
      queryClient.invalidateQueries({ queryKey: ['sourceChatSessions', sourceId] })
      setCurrentSessionId(newSession.id)
      toast.success(t('chat.sessionCreated'))
    },
    onError: (err: unknown) => {
      const error = err as { response?: { data?: { detail?: string } }, message?: string };
      toast.error(getApiErrorMessage(error.response?.data?.detail || error.message, (key) => t(key), 'apiErrors.failedToCreateSession'))
    }
  })

  // Update session mutation
  const updateSessionMutation = useMutation({
    mutationFn: ({ sessionId, data }: { sessionId: string, data: UpdateSourceChatSessionRequest }) =>
      sourceChatApi.updateSession(sourceId, sessionId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sourceChatSessions', sourceId] })
      queryClient.invalidateQueries({ queryKey: ['sourceChatSession', sourceId, currentSessionId] })
      toast.success(t('chat.sessionUpdated'))
    },
    onError: (err: unknown) => {
      const error = err as { response?: { data?: { detail?: string } }, message?: string };
      toast.error(getApiErrorMessage(error.response?.data?.detail || error.message, (key) => t(key), 'apiErrors.failedToUpdateSession'))
    }
  })

  // Delete session mutation
  const deleteSessionMutation = useMutation({
    mutationFn: (sessionId: string) => 
      sourceChatApi.deleteSession(sourceId, sessionId),
    onSuccess: (_, deletedId) => {
      queryClient.invalidateQueries({ queryKey: ['sourceChatSessions', sourceId] })
      if (currentSessionId === deletedId) {
        setCurrentSessionId(null)
        setMessages([])
      }
      toast.success(t('chat.sessionDeleted'))
    },
    onError: (err: unknown) => {
      const error = err as { response?: { data?: { detail?: string } }, message?: string };
      toast.error(getApiErrorMessage(error.response?.data?.detail || error.message, (key) => t(key), 'apiErrors.failedToDeleteSession'))
    }
  })

  // Send message with streaming
  const sendMessage = useCallback(async (message: string, modelOverride?: string) => {
    // Mark streaming before any await (including session creation) so the
    // composer and session switcher stay disabled for the whole send (#1597).
    streamingRef.current = true
    setIsStreaming(true)
    let sessionId = currentSessionId

    // Abort any previous in-flight stream and own a fresh controller.
    abortControllerRef.current?.abort()
    const controller = new AbortController()
    abortControllerRef.current = controller

    try {
      // Auto-create session if none exists
      if (!sessionId) {
        try {
          const defaultTitle = message.length > 30 ? `${message.substring(0, 30)}...` : message
          const newSession = await sourceChatApi.createSession(sourceId, { title: defaultTitle })
          sessionId = newSession.id
          setCurrentSessionId(sessionId)
          queryClient.invalidateQueries({ queryKey: ['sourceChatSessions', sourceId] })
        } catch (err: unknown) {
          const error = err as { response?: { data?: { detail?: string } }, message?: string };
          console.error('Failed to create chat session:', error)
          toast.error(getApiErrorMessage(error.response?.data?.detail || error.message, (key) => t(key), 'apiErrors.failedToCreateSession'))
          return false
        }
      }

      // Add user message optimistically
      const userMessage: SourceChatMessage = {
        id: `temp-${Date.now()}`,
        type: 'human',
        content: message,
        timestamp: new Date().toISOString()
      }
      setMessages(prev => [...prev, userMessage])

      const response = await sourceChatApi.sendMessage(sourceId, sessionId, {
        message,
        model_override: modelOverride
      }, controller.signal)

      if (!response) {
        throw new Error('No response body')
      }

      // The AI reply being assembled; created on the first content chunk to
      // avoid an empty bubble.
      const reply: { id: string | null; content: string } = { id: null, content: '' }

      const handleEvent = (payload: string) => {
        let data: { type?: string; content?: string; data?: SourceChatContextIndicator; message?: string }
        try {
          data = JSON.parse(payload)
        } catch (e) {
          // Incomplete/garbled JSON on a single line: log and keep streaming.
          console.error('Error parsing SSE data:', e, 'Line:', payload)
          return
        }

        if (data.type === 'ai_message') {
          reply.content += data.content || ''
          const content = reply.content
          if (reply.id === null) {
            const created: SourceChatMessage = {
              id: `ai-${Date.now()}`,
              type: 'ai',
              content,
              timestamp: new Date().toISOString()
            }
            reply.id = created.id
            setMessages(prev => [...prev, created])
          } else {
            const id = reply.id
            setMessages(prev => prev.map(msg => (msg.id === id ? { ...msg, content } : msg)))
          }
        } else if (data.type === 'context_indicators') {
          setContextIndicators(data.data ?? null)
        } else if (data.type === 'error') {
          throw new Error(data.message || 'Stream error')
        }
      }

      // Same reader discipline as use-ask.ts: persistent decoder + buffer so a
      // multi-byte character or a `data:` line split across reads is never
      // dropped or rendered as U+FFFD (see lib/utils/sse.ts).
      const reader = response.getReader()
      const parser = createSseParser()

      while (true) {
        const { done, value } = await reader.read()
        if (done) {
          for (const payload of parser.flush()) handleEvent(payload)
          break
        }
        for (const payload of parser.push(value)) handleEvent(payload)
      }
      return true
    } catch (err: unknown) {
      // Cancelled by the user (cancelStreaming) or by unmount: not an error.
      const isAbort = (err instanceof DOMException && err.name === 'AbortError') || controller.signal.aborted
      if (isAbort) {
        return false
      }
      if (!mountedRef.current) return false
      const error = err as { response?: { data?: { detail?: string } }, message?: string };
      console.error('Error sending message:', error)
      toast.error(getApiErrorMessage(error.response?.data?.detail || error.message, (key) => t(key), 'apiErrors.failedToSendMessage'))
      // Remove optimistic messages on error
      setMessages(prev => prev.filter(msg => !msg.id.startsWith('temp-')))
      return false
    } finally {
      // A newer send owns the ref (and the streaming flag) when it replaced this one.
      const superseded = abortControllerRef.current !== null && abortControllerRef.current !== controller
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null
      }
      if (!superseded) {
        streamingRef.current = false
        if (mountedRef.current) {
          setIsStreaming(false)
          // Refetch session to get persisted messages (none exists if creating it failed)
          if (sessionId) refetchCurrentSession()
        }
      }
    }
  }, [sourceId, currentSessionId, refetchCurrentSession, queryClient, t])

  // Cancel streaming: aborts the fetch, which also ends the LLM run upstream
  // (the SSE proxy forwards the abort). The finally block in sendMessage
  // clears the streaming flag and refetches the persisted session.
  const cancelStreaming = useCallback(() => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort()
      abortControllerRef.current = null
      setIsStreaming(false)
    }
  }, [])

  // Switch session
  const switchSession = useCallback((sessionId: string) => {
    setCurrentSessionId(sessionId)
    setContextIndicators(null)
  }, [])

  // Create session
  const createSession = useCallback((data: Omit<CreateSourceChatSessionRequest, 'source_id'>) => {
    return createSessionMutation.mutate(data)
  }, [createSessionMutation])

  // Update session
  const updateSession = useCallback((sessionId: string, data: UpdateSourceChatSessionRequest) => {
    return updateSessionMutation.mutate({ sessionId, data })
  }, [updateSessionMutation])

  // Delete session
  const deleteSession = useCallback((sessionId: string) => {
    return deleteSessionMutation.mutate(sessionId)
  }, [deleteSessionMutation])

  return {
    // State
    sessions,
    currentSession: sessions.find(s => s.id === currentSessionId),
    currentSessionId,
    messages,
    isStreaming,
    contextIndicators,
    loadingSessions,
    
    // Actions
    createSession,
    updateSession,
    deleteSession,
    switchSession,
    sendMessage,
    cancelStreaming,
    refetchSessions
  }
}
