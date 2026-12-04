import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { AddExistingSourceDialog } from './AddExistingSourceDialog'
import { sourcesApi } from '@/lib/api/sources'
import { searchApi } from '@/lib/api/search'
import type { SourceListResponse } from '@/lib/types/api'

// useTranslation is mocked globally in setup.ts (t returns the key string)

vi.mock('@/lib/api/sources', () => ({
  sourcesApi: { list: vi.fn() },
}))

vi.mock('@/lib/api/search', () => ({
  searchApi: { search: vi.fn() },
}))

vi.mock('@/lib/hooks/use-sources', () => ({
  useSources: () => ({ data: [] }),
  useAddSourcesToNotebook: () => ({ mutateAsync: vi.fn() }),
}))

// Debounce is irrelevant to the loading/search state machine under test
vi.mock('use-debounce', () => ({
  useDebounce: <T,>(value: T) => [value],
}))

// Radix ScrollArea needs ResizeObserver, which jsdom lacks
vi.mock('@/components/ui/scroll-area', () => ({
  ScrollArea: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))

const mockList = vi.mocked(sourcesApi.list)
const mockSearch = vi.mocked(searchApi.search)

const source = (id: string, title: string): SourceListResponse =>
  ({
    id,
    title,
    topics: [],
    asset: null,
    embedded: false,
    embedded_chunks: 0,
    insights_count: 0,
    created: '2026-01-01T00:00:00Z',
    updated: '2026-01-01T00:00:00Z',
  }) as SourceListResponse

const catalogue = [source('s1', 'Alpha notes'), source('s2', 'Beta paper')]

// Deferred promise so the test controls when a request resolves
function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((res) => {
    resolve = res
  })
  return { promise, resolve }
}

const spinnerCount = () => document.querySelectorAll('.animate-spin').length

describe('AddExistingSourceDialog loading and search state', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('shows loading until the catalogue arrives, then lists every source', async () => {
    const listRequest = deferred<SourceListResponse[]>()
    mockList.mockReturnValue(listRequest.promise)

    render(<AddExistingSourceDialog open onOpenChange={vi.fn()} notebookId="nb-1" />)

    expect(mockList).toHaveBeenCalledTimes(1)
    expect(screen.getByText('common.loading')).toBeInTheDocument()

    listRequest.resolve(catalogue)

    expect(await screen.findByText('Alpha notes')).toBeInTheDocument()
    expect(screen.getByText('Beta paper')).toBeInTheDocument()
    expect(screen.queryByText('common.loading')).not.toBeInTheDocument()
    expect(spinnerCount()).toBe(0)
    expect(mockSearch).not.toHaveBeenCalled()
  })

  it('searches on a query, keeps the current list while searching, and restores the catalogue when cleared', async () => {
    mockList.mockResolvedValue(catalogue)
    const searchRequest = deferred<Awaited<ReturnType<typeof searchApi.search>>>()
    mockSearch.mockReturnValue(searchRequest.promise)

    render(<AddExistingSourceDialog open onOpenChange={vi.fn()} notebookId="nb-1" />)
    await screen.findByText('Alpha notes')

    fireEvent.change(screen.getByPlaceholderText('sources.searchPlaceholder'), {
      target: { value: 'beta' },
    })

    // Search is in flight: indicator shown, previous list still visible
    expect(mockSearch).toHaveBeenCalledTimes(1)
    expect(mockSearch.mock.calls[0][0]).toMatchObject({ query: 'beta', search_sources: true, search_notes: false })
    expect(spinnerCount()).toBeGreaterThan(0)
    expect(screen.getByText('Alpha notes')).toBeInTheDocument()

    searchRequest.resolve({
      results: [
        {
          parent_id: 's2',
          title: 'Beta paper',
          created: '2026-01-01T00:00:00Z',
          updated: '2026-01-01T00:00:00Z',
        },
      ],
    } as unknown as Awaited<ReturnType<typeof searchApi.search>>)

    await waitFor(() => expect(screen.queryByText('Alpha notes')).not.toBeInTheDocument())
    expect(screen.getByText('Beta paper')).toBeInTheDocument()
    expect(spinnerCount()).toBe(0)

    // Clearing the query shows the whole catalogue again without refetching it
    fireEvent.change(screen.getByPlaceholderText('sources.searchPlaceholder'), {
      target: { value: '' },
    })
    expect(await screen.findByText('Alpha notes')).toBeInTheDocument()
    expect(mockList).toHaveBeenCalledTimes(1)
    expect(mockSearch).toHaveBeenCalledTimes(1)
  })

  it('falls back to the full catalogue when the search request fails', async () => {
    mockList.mockResolvedValue(catalogue)
    mockSearch.mockRejectedValue(new Error('search down'))
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})

    render(<AddExistingSourceDialog open onOpenChange={vi.fn()} notebookId="nb-1" />)
    await screen.findByText('Alpha notes')

    fireEvent.change(screen.getByPlaceholderText('sources.searchPlaceholder'), {
      target: { value: 'anything' },
    })

    await waitFor(() => expect(spinnerCount()).toBe(0))
    expect(screen.getByText('Alpha notes')).toBeInTheDocument()
    expect(screen.getByText('Beta paper')).toBeInTheDocument()
    consoleError.mockRestore()
  })

  it('reloads the catalogue each time the dialog is opened', async () => {
    mockList.mockResolvedValue(catalogue)

    const { rerender } = render(
      <AddExistingSourceDialog open={false} onOpenChange={vi.fn()} notebookId="nb-1" />
    )
    expect(mockList).not.toHaveBeenCalled()

    rerender(<AddExistingSourceDialog open onOpenChange={vi.fn()} notebookId="nb-1" />)
    expect(await screen.findByText('Alpha notes')).toBeInTheDocument()
    expect(mockList).toHaveBeenCalledTimes(1)

    rerender(<AddExistingSourceDialog open={false} onOpenChange={vi.fn()} notebookId="nb-1" />)
    rerender(<AddExistingSourceDialog open onOpenChange={vi.fn()} notebookId="nb-1" />)
    await waitFor(() => expect(mockList).toHaveBeenCalledTimes(2))
  })

  // Upstream regression: a source and one of its insights can both match.
  it('shows a source only once when several search hits have the same parent', async () => {
    mockList.mockResolvedValue([])
    mockSearch.mockResolvedValue({
      results: [
        {
          id: 'source:shared',
          parent_id: 'source:shared',
          title: 'Direct source match',
          final_score: 0.9,
          created: '2026-01-01T00:00:00Z',
          updated: '2026-01-01T00:00:00Z',
        },
        {
          id: 'source_insight:child',
          parent_id: 'source:shared',
          title: 'Insight from same source',
          final_score: 0.8,
          created: '2026-01-01T00:00:00Z',
          updated: '2026-01-01T00:00:00Z',
        },
      ],
      total_count: 2,
      search_type: 'text',
    } as unknown as Awaited<ReturnType<typeof searchApi.search>>)

    render(<AddExistingSourceDialog open onOpenChange={vi.fn()} notebookId="notebook:1" />)

    fireEvent.change(screen.getByPlaceholderText('sources.searchPlaceholder'), {
      target: { value: 'shared' },
    })

    expect(await screen.findByText('Direct source match')).toBeInTheDocument()
    expect(screen.queryByText('Insight from same source')).not.toBeInTheDocument()
  })
})
