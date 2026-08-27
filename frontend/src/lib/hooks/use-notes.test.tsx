import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { ReactNode } from 'react'
import { useDownloadNote } from './use-notes'
import { notesApi } from '@/lib/api/notes'
import { downloadTextFile } from '@/lib/utils/download'

// useTranslation is mocked globally in setup.ts (t returns the key string)

vi.mock('@/lib/api/notes', () => ({
  notesApi: { get: vi.fn() },
}))

const toast = vi.fn()
vi.mock('@/lib/hooks/use-toast', () => ({
  useToast: () => ({ toast }),
}))

vi.mock('@/lib/utils/download', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/utils/download')>()
  return { ...actual, downloadTextFile: vi.fn() }
})

const mockGet = vi.mocked(notesApi.get)
const mockDownload = vi.mocked(downloadTextFile)

function wrapper({ children }: { children: ReactNode }) {
  const queryClient = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
}

describe('useDownloadNote', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('fetches the full note before downloading, since list items have no content', async () => {
    // Regression: the list endpoint omits `content`, so downloading straight
    // from the list item produced a file containing only the title.
    mockGet.mockResolvedValue({
      id: 'note:abc',
      title: 'My note',
      content: 'Full body from GET /notes/{id}',
      note_type: 'human',
      created: '2026-01-01T00:00:00Z',
      updated: '2026-01-01T00:00:00Z',
    })

    const { result } = renderHook(() => useDownloadNote(), { wrapper })
    result.current.mutate('abc')

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(mockGet).toHaveBeenCalledWith('note:abc')
    expect(mockDownload).toHaveBeenCalledWith('my-note.md', '# My note\n\nFull body from GET /notes/{id}')
    expect(toast).not.toHaveBeenCalled()
  })

  it('keeps an id that already carries the table prefix', async () => {
    mockGet.mockResolvedValue({
      id: 'note:abc',
      title: null,
      content: 'body',
      note_type: 'ai',
      created: '',
      updated: '',
    })

    const { result } = renderHook(() => useDownloadNote(), { wrapper })
    result.current.mutate('note:abc')

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(mockGet).toHaveBeenCalledWith('note:abc')
    expect(mockDownload).toHaveBeenCalledWith('note-abc.md', 'body')
  })

  it('shows an error toast and downloads nothing when the fetch fails', async () => {
    mockGet.mockRejectedValue(new Error('Network Error'))

    const { result } = renderHook(() => useDownloadNote(), { wrapper })
    result.current.mutate('abc')

    await waitFor(() => expect(result.current.isError).toBe(true))
    expect(mockDownload).not.toHaveBeenCalled()
    expect(toast).toHaveBeenCalledWith(expect.objectContaining({ variant: 'destructive' }))
  })
})
