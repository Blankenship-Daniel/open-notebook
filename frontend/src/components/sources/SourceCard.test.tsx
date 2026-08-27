import { act, render } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { SourceCard } from './SourceCard'
import { useSourceStatus } from '@/lib/hooks/use-sources'
import type { SourceListResponse } from '@/lib/types/api'

// useTranslation is mocked globally in setup.ts (t returns the key string)

vi.mock('@/lib/hooks/use-sources', () => ({
  useSourceStatus: vi.fn(),
}))

const mockUseSourceStatus = vi.mocked(useSourceStatus)

type StatusResult = ReturnType<typeof useSourceStatus>

const statusResult = (status: string | undefined) =>
  ({ data: status ? { status } : undefined, isLoading: false }) as unknown as StatusResult

// A source the list endpoint still reports as running: the card must poll the
// status endpoint until that poll says the job has finished.
const runningSource = {
  id: 'source-1',
  title: 'Quarterly report',
  topics: [],
  asset: null,
  embedded: false,
  embedded_chunks: 0,
  insights_count: 0,
  created: '2026-01-01T00:00:00Z',
  updated: '2026-01-01T00:00:00Z',
  status: 'running',
  command_id: 'cmd-1',
} as SourceListResponse

describe('SourceCard processing → completion', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('polls while processing and fires onRefresh exactly once when the poll reports completion', () => {
    mockUseSourceStatus.mockReturnValue(statusResult('running'))
    const onRefresh = vi.fn()

    const { rerender } = render(
      <SourceCard source={runningSource} onRefresh={onRefresh} className="a" />
    )

    // Polling is enabled for a running source
    expect(mockUseSourceStatus).toHaveBeenLastCalledWith('source-1', true)
    expect(onRefresh).not.toHaveBeenCalled()

    // The status poll now reports completion (the memo comparator ignores
    // callbacks, so a className change forces the re-render react-query would
    // otherwise trigger through its subscription).
    mockUseSourceStatus.mockReturnValue(statusResult('completed'))
    rerender(<SourceCard source={runningSource} onRefresh={onRefresh} className="b" />)

    // Refresh is delayed by 500ms so the API has caught up
    expect(onRefresh).not.toHaveBeenCalled()
    act(() => {
      vi.advanceTimersByTime(500)
    })
    expect(onRefresh).toHaveBeenCalledTimes(1)

    // Later re-renders with the same completed status (even with a new
    // onRefresh identity) must not fire the refresh again
    const laterOnRefresh = vi.fn()
    rerender(<SourceCard source={runningSource} onRefresh={laterOnRefresh} className="c" />)
    rerender(<SourceCard source={runningSource} onRefresh={laterOnRefresh} className="d" />)
    act(() => {
      vi.advanceTimersByTime(5000)
    })
    expect(onRefresh).toHaveBeenCalledTimes(1)
    expect(laterOnRefresh).not.toHaveBeenCalled()
  })

  it('does not poll or refresh a source that was never processing', () => {
    mockUseSourceStatus.mockReturnValue(statusResult(undefined))
    const onRefresh = vi.fn()
    const completedSource = {
      ...runningSource,
      status: 'completed',
      command_id: undefined,
    } as SourceListResponse

    render(<SourceCard source={completedSource} onRefresh={onRefresh} />)

    expect(mockUseSourceStatus).toHaveBeenLastCalledWith('source-1', false)
    act(() => {
      vi.advanceTimersByTime(5000)
    })
    expect(onRefresh).not.toHaveBeenCalled()
  })

  it('fires onRefresh again for a second processing run (e.g. after a retry)', () => {
    mockUseSourceStatus.mockReturnValue(statusResult('running'))
    const onRefresh = vi.fn()

    const { rerender } = render(
      <SourceCard source={runningSource} onRefresh={onRefresh} className="a" />
    )

    mockUseSourceStatus.mockReturnValue(statusResult('completed'))
    rerender(<SourceCard source={runningSource} onRefresh={onRefresh} className="b" />)
    act(() => {
      vi.advanceTimersByTime(500)
    })
    expect(onRefresh).toHaveBeenCalledTimes(1)

    // Retry: back to running, then finished again
    mockUseSourceStatus.mockReturnValue(statusResult('queued'))
    rerender(<SourceCard source={runningSource} onRefresh={onRefresh} className="c" />)
    mockUseSourceStatus.mockReturnValue(statusResult('failed'))
    rerender(<SourceCard source={runningSource} onRefresh={onRefresh} className="d" />)
    act(() => {
      vi.advanceTimersByTime(500)
    })
    expect(onRefresh).toHaveBeenCalledTimes(2)
  })
})
