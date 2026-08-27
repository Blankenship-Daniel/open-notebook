import { render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { NoteEditorDialog } from './NoteEditorDialog'
import { useNote } from '@/lib/hooks/use-notes'

// useTranslation is mocked globally in setup.ts (t returns the key string)

vi.mock('@/lib/hooks/use-notes', () => ({
  useNote: vi.fn(),
  useCreateNote: () => ({ isPending: false, mutateAsync: vi.fn() }),
  useUpdateNote: () => ({ isPending: false, mutateAsync: vi.fn() }),
}))

vi.mock('@/components/ui/markdown-editor', () => ({
  MarkdownEditor: ({ value }: { value: string }) => (
    <textarea data-testid="markdown-editor" defaultValue={value} />
  ),
}))

const mockUseNote = vi.mocked(useNote)

const notFoundError = Object.assign(new Error('Request failed with status code 404'), {
  isAxiosError: true,
  response: { status: 404 },
})

const networkError = Object.assign(new Error('Network Error'), {
  isAxiosError: true,
  response: undefined,
})

type UseNoteResult = ReturnType<typeof useNote>

const asResult = (value: Partial<UseNoteResult>) => value as UseNoteResult

function renderDialog(props: Partial<Parameters<typeof NoteEditorDialog>[0]> = {}) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <NoteEditorDialog
        open={true}
        onOpenChange={vi.fn()}
        notebookId=""
        note={{ id: 'note-1', title: null, content: null }}
        {...props}
      />
    </QueryClientProvider>
  )
}

describe('NoteEditorDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('shows the shared not-found state instead of the editor when the note returns 404', () => {
    mockUseNote.mockReturnValue(
      asResult({ data: undefined, isLoading: false, isError: true, error: notFoundError })
    )

    renderDialog()

    expect(screen.getByTestId('content-unavailable')).toBeInTheDocument()
    expect(screen.getByText('common.contentUnavailable.notFoundTitle')).toBeInTheDocument()
    // The editor is gated: no ghost editing or saving
    expect(screen.queryByTestId('markdown-editor')).not.toBeInTheDocument()
    expect(screen.queryByText('sources.saveNote')).not.toBeInTheDocument()
  })

  it('shows the shared load-error state for non-404 failures', () => {
    mockUseNote.mockReturnValue(
      asResult({ data: undefined, isLoading: false, isError: true, error: networkError })
    )

    renderDialog()

    expect(screen.getByText('common.contentUnavailable.errorTitle')).toBeInTheDocument()
    expect(screen.queryByTestId('markdown-editor')).not.toBeInTheDocument()
  })

  it('closes the dialog from the not-found state close button', () => {
    mockUseNote.mockReturnValue(
      asResult({ data: undefined, isLoading: false, isError: true, error: notFoundError })
    )
    const onOpenChange = vi.fn()

    renderDialog({ onOpenChange })

    within(screen.getByTestId('content-unavailable')).getByText('common.close').click()
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('renders the editor when the note loads successfully', () => {
    mockUseNote.mockReturnValue(
      asResult({
        data: {
          id: 'note-1',
          title: 'My note',
          content: 'Note body',
          note_type: 'human',
          created: '2026-01-01T00:00:00Z',
          updated: '2026-01-01T00:00:00Z',
        } as UseNoteResult['data'],
        isLoading: false,
        isError: false,
        error: null,
      })
    )

    renderDialog()

    expect(screen.getByTestId('markdown-editor')).toBeInTheDocument()
    expect(screen.getByText('sources.saveNote')).toBeInTheDocument()
    expect(screen.queryByTestId('content-unavailable')).not.toBeInTheDocument()
  })

  it('downloads the loaded note as a markdown file without saving', async () => {
    mockUseNote.mockReturnValue(
      asResult({
        data: {
          id: 'note-1',
          title: 'My note',
          content: 'Note body',
          note_type: 'human',
          created: '2026-01-01T00:00:00Z',
          updated: '2026-01-01T00:00:00Z',
        } as UseNoteResult['data'],
        isLoading: false,
        isError: false,
        error: null,
      })
    )
    const createObjectURL = vi.fn<(blob: Blob) => string>(() => 'blob:mock-note')
    const revokeObjectURL = vi.fn()
    Object.defineProperty(URL, 'createObjectURL', { value: createObjectURL, writable: true, configurable: true })
    Object.defineProperty(URL, 'revokeObjectURL', { value: revokeObjectURL, writable: true, configurable: true })
    const clicked: HTMLAnchorElement[] = []
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(function (this: HTMLAnchorElement) {
        clicked.push(this)
      })

    renderDialog()

    const downloadButton = screen.getByRole('button', { name: 'notebooks.downloadNote' })
    await waitFor(() => expect(downloadButton).toBeEnabled())
    downloadButton.click()

    expect(clicked).toHaveLength(1)
    expect(clicked[0].download).toBe('my-note.md')
    const blob = createObjectURL.mock.calls[0][0]
    // jsdom's Blob has no .text(); FileReader is implemented
    const text = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(reader.result as string)
      reader.onerror = () => reject(reader.error)
      reader.readAsText(blob)
    })
    expect(text).toBe('# My note\n\nNote body')
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:mock-note')

    clickSpy.mockRestore()
  })
})
