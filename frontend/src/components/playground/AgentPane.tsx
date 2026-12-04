'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowUp, Square } from 'lucide-react'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import { useModalManager } from '@/lib/hooks/use-modal-manager'
import { useTranslation } from '@/lib/hooks/use-translation'
import {
  convertReferencesToCompactMarkdown,
  createCompactReferenceLinkComponent,
} from '@/lib/utils/source-references'
import type { PlaygroundMessage, PlaygroundPane } from '@/lib/types/playground'
import { ScopePicker } from './ScopePicker'

interface AgentPaneProps {
  messages: PlaygroundMessage[]
  panes: PlaygroundPane[]
  scope: string[]
  onScope: (ids: string[]) => void
  onSend: (text: string) => void
  onStop: () => void
  onShowPane: (pane: PlaygroundPane) => void
  isStreaming: boolean
  status: string | null
}

function Reply({ content }: { content: string }) {
  const { t } = useTranslation()
  const { openModal } = useModalManager()
  const onRef = useCallback(
    (type: string, id: string) => {
      openModal(type === 'source_insight' ? 'insight' : (type as 'source' | 'note' | 'insight'), id)
    },
    [openModal]
  )
  return (
    <MarkdownRenderer components={{ a: createCompactReferenceLinkComponent(onRef) }}>
      {convertReferencesToCompactMarkdown(content, t('common.references'))}
    </MarkdownRenderer>
  )
}

/** The agent: the conversation, which notebooks it may use, and the box to ask in. */
export function AgentPane({
  messages,
  panes,
  scope,
  onScope,
  onSend,
  onStop,
  onShowPane,
  isStreaming,
  status,
}: AgentPaneProps) {
  const { t } = useTranslation()
  const [draft, setDraft] = useState('')
  const threadRef = useRef<HTMLDivElement>(null)
  const byId = new Map(panes.map((p) => [p.id, p]))

  useEffect(() => {
    const el = threadRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages.length, status])

  const submit = () => {
    const text = draft.trim()
    if (!text || isStreaming) return
    onSend(text)
    setDraft('')
  }

  return (
    <aside className="pg-side glass" aria-label={t('playground.agent')}>
      <div className="pg-side-top">
        <h2>{t('playground.agent')}</h2>
        <ScopePicker value={scope} onChange={onScope} />
      </div>

      <div className="pg-thread" ref={threadRef} aria-live="polite">
        {messages.length === 0 && !isStreaming && (
          <p className="pg-thread-empty">{t('playground.threadEmpty')}</p>
        )}
        {messages.map((m, i) =>
          m.role === 'user' ? (
            <p key={i} className="pg-msg-user">
              {m.content}
            </p>
          ) : (
            <div key={i} className="pg-msg-ai">
              <Reply content={m.content} />
              {!!m.panes?.length && (
                <div className="pg-made">
                  {m.panes
                    .map((id) => byId.get(id))
                    .filter((p): p is PlaygroundPane => !!p)
                    .map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        className="pg-chip glass"
                        data-glass="clear"
                        title={t('playground.showOnBoard')}
                        onClick={() => onShowPane(p)}
                      >
                        <i className="pg-hex" aria-hidden />
                        <span>{p.title}</span>
                      </button>
                    ))}
                </div>
              )}
            </div>
          )
        )}
        {isStreaming && (
          <div className="pg-status">
            <LoadingSpinner size="sm" />
            <span>{status ?? t('playground.thinking')}…</span>
          </div>
        )}
      </div>

      <form
        className="pg-compose"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <textarea
          id="playground-ask"
          rows={1}
          value={draft}
          placeholder={t('playground.askPlaceholder')}
          aria-label={t('playground.askPlaceholder')}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              submit()
            }
          }}
        />
        {isStreaming ? (
          <button
            type="button"
            className="pg-send glass"
            data-glass="smoke"
            aria-label={t('playground.stop')}
            title={t('playground.stop')}
            onClick={onStop}
          >
            <Square className="h-4 w-4" />
          </button>
        ) : (
          <button
            type="submit"
            className="pg-send glass"
            data-glass="smoke"
            aria-label={t('playground.send')}
            title={t('playground.send')}
            disabled={!draft.trim()}
          >
            <ArrowUp className="h-4 w-4" />
          </button>
        )}
      </form>
    </aside>
  )
}
