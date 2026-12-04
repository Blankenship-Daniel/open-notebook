import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'

import { EpisodeCard, episodeAudioFilename } from './EpisodeCard'
import type { PodcastEpisode } from '@/lib/types/podcasts'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const apiGet = vi.fn()
vi.mock('@/lib/api/client', () => ({
  default: { get: (...args: unknown[]) => apiGet(...args) },
}))

vi.mock('@/lib/api/podcasts', () => ({
  resolvePodcastAssetUrl: vi.fn(async (path?: string | null) => (path ? `http://api.test${path}` : null)),
}))

beforeEach(() => {
  apiGet.mockReset()
})

function makeEpisode(overrides: Partial<PodcastEpisode> = {}): PodcastEpisode {
  return {
    id: 'episode:1',
    name: 'Test Episode',
    episode_profile: {
      id: 'episode_profile:1',
      name: 'default',
      description: '',
      speaker_config: null,
      default_briefing: '',
      num_segments: 5,
    },
    speaker_profile: {
      id: 'speaker_profile:1',
      name: 'default',
      description: '',
      speakers: [],
    },
    briefing: 'briefing',
    job_status: 'completed',
    ...overrides,
  }
}

function renderAndOpenDetails(episode: PodcastEpisode) {
  render(<EpisodeCard episode={episode} onDelete={vi.fn()} />)
  fireEvent.click(screen.getByText('podcasts.details'))
}

describe('EpisodeCard model details', () => {
  it('renders API-resolved model display fields for new episodes', () => {
    renderAndOpenDetails(
      makeEpisode({
        episode_profile: {
          id: 'episode_profile:1',
          name: 'modern',
          description: '',
          speaker_config: null,
          default_briefing: '',
          num_segments: 5,
          outline_llm: 'model:outline',
          transcript_llm: 'model:transcript',
          outline_model_provider: 'openai',
          outline_model_name: 'gpt-4o',
          transcript_model_provider: 'anthropic',
          transcript_model_name: 'claude-sonnet',
        },
        speaker_profile: {
          id: 'speaker_profile:1',
          name: 'modern',
          description: '',
          speakers: [],
          voice_model: 'model:voice',
          voice_model_provider: 'elevenlabs',
          voice_model_name: 'eleven_turbo',
        },
      })
    )

    expect(screen.getByText('openai / gpt-4o')).toBeInTheDocument()
    expect(screen.getByText('anthropic / claude-sonnet')).toBeInTheDocument()
    expect(screen.getByText('elevenlabs / eleven_turbo')).toBeInTheDocument()
  })

  it('falls back to legacy snapshot strings for old episodes', () => {
    renderAndOpenDetails(
      makeEpisode({
        episode_profile: {
          id: 'episode_profile:1',
          name: 'legacy',
          description: '',
          speaker_config: null,
          default_briefing: '',
          num_segments: 5,
          outline_provider: 'openai',
          outline_model: 'gpt-3.5-turbo',
          transcript_provider: 'openai',
          transcript_model: 'gpt-4',
        },
        speaker_profile: {
          id: 'speaker_profile:1',
          name: 'legacy',
          description: '',
          speakers: [],
          tts_provider: 'openai',
          tts_model: 'tts-1',
        },
      })
    )

    expect(screen.getByText('openai / gpt-3.5-turbo')).toBeInTheDocument()
    expect(screen.getByText('openai / gpt-4')).toBeInTheDocument()
    expect(screen.getByText('openai / tts-1')).toBeInTheDocument()
  })

  it('degrades to dashes when references are unresolvable and no legacy strings exist', () => {
    renderAndOpenDetails(
      makeEpisode({
        episode_profile: {
          id: 'episode_profile:1',
          name: 'orphaned',
          description: '',
          speaker_config: null,
          default_briefing: '',
          num_segments: 5,
          outline_llm: 'model:deleted',
          transcript_llm: 'model:deleted',
        },
        speaker_profile: {
          id: 'speaker_profile:1',
          name: 'orphaned',
          description: '',
          speakers: [],
          voice_model: 'model:deleted',
        },
      })
    )

    expect(screen.getAllByText('— / —')).toHaveLength(3)
  })
})

describe('EpisodeCard audio', () => {
  const createObjectURL = vi.fn(() => 'blob:mock-audio')
  const revokeObjectURL = vi.fn()

  beforeEach(() => {
    createObjectURL.mockClear()
    revokeObjectURL.mockClear()
    Object.defineProperty(URL, 'createObjectURL', { value: createObjectURL, writable: true, configurable: true })
    Object.defineProperty(URL, 'revokeObjectURL', { value: revokeObjectURL, writable: true, configurable: true })
  })

  it('does not download the audio on mount, only on the first play click', async () => {
    apiGet.mockResolvedValue({ data: new Blob(['audio']) })
    const { container } = render(
      <EpisodeCard episode={makeEpisode({ audio_url: '/api/podcasts/episodes/1/audio' })} onDelete={vi.fn()} />
    )

    expect(apiGet).not.toHaveBeenCalled()
    expect(container.querySelector('audio')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'podcasts.playAudio' }))

    await waitFor(() => expect(container.querySelector('audio')).not.toBeNull())
    expect(apiGet).toHaveBeenCalledTimes(1)
    expect(apiGet).toHaveBeenCalledWith('http://api.test/api/podcasts/episodes/1/audio', { responseType: 'blob' })
    expect(container.querySelector('audio')?.getAttribute('src')).toBe('blob:mock-audio')
  })

  it('leaves no object URL behind when the card unmounts before the download resolves', async () => {
    let resolveGet: (value: { data: Blob }) => void = () => {}
    apiGet.mockReturnValue(new Promise((resolve) => { resolveGet = resolve }))
    const { unmount } = render(
      <EpisodeCard episode={makeEpisode({ audio_url: '/api/podcasts/episodes/1/audio' })} onDelete={vi.fn()} />
    )

    fireEvent.click(screen.getByRole('button', { name: 'podcasts.playAudio' }))
    await waitFor(() => expect(apiGet).toHaveBeenCalledTimes(1))
    unmount()
    resolveGet({ data: new Blob(['audio']) })
    await new Promise((resolve) => setTimeout(resolve, 0))

    expect(createObjectURL).not.toHaveBeenCalled()
  })

  it('revokes the object URL when the card unmounts after the audio loaded', async () => {
    apiGet.mockResolvedValue({ data: new Blob(['audio']) })
    const { container, unmount } = render(
      <EpisodeCard episode={makeEpisode({ audio_url: '/api/podcasts/episodes/1/audio' })} onDelete={vi.fn()} />
    )

    fireEvent.click(screen.getByRole('button', { name: 'podcasts.playAudio' }))
    await waitFor(() => expect(container.querySelector('audio')).not.toBeNull())
    unmount()

    expect(revokeObjectURL).toHaveBeenCalledWith('blob:mock-audio')
  })

  it('offers no player without a protected audio_url (audio_file alone is not playable)', () => {
    render(<EpisodeCard episode={makeEpisode({ audio_file: '/data/podcasts/1.mp3' })} onDelete={vi.fn()} />)
    expect(screen.queryByRole('button', { name: 'podcasts.playAudio' })).toBeNull()
    expect(apiGet).not.toHaveBeenCalled()
  })

  it('shows the unavailable message when the download fails', async () => {
    apiGet.mockRejectedValue(new Error('403'))
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})
    render(<EpisodeCard episode={makeEpisode({ audio_url: '/api/podcasts/episodes/1/audio' })} onDelete={vi.fn()} />)

    fireEvent.click(screen.getByRole('button', { name: 'podcasts.playAudio' }))

    expect(await screen.findByText('podcasts.audioUnavailable')).toBeInTheDocument()
    consoleError.mockRestore()
  })

  it('ignores audio that arrives after the episode changed', async () => {
    let resolveOld: (value: { data: Blob }) => void = () => {}
    apiGet
      .mockImplementationOnce(() => new Promise((resolve) => { resolveOld = resolve }))
      .mockResolvedValueOnce({ data: new Blob(['new']) })
    createObjectURL.mockImplementation(
      ((blob: Blob) => (blob.size === 3 ? 'blob:new' : 'blob:old')) as unknown as () => string
    )

    const { container, rerender } = render(
      <EpisodeCard episode={makeEpisode({ audio_url: '/api/podcasts/episodes/1/audio' })} onDelete={vi.fn()} />
    )
    fireEvent.click(screen.getByRole('button', { name: 'podcasts.playAudio' }))
    await waitFor(() => expect(apiGet).toHaveBeenCalledTimes(1))

    rerender(
      <EpisodeCard episode={makeEpisode({ audio_url: '/api/podcasts/episodes/2/audio' })} onDelete={vi.fn()} />
    )
    await waitFor(() => expect(container.querySelector('audio')?.getAttribute('src')).toBe('blob:new'))

    resolveOld({ data: new Blob(['old audio']) })
    await new Promise((resolve) => setTimeout(resolve, 0))

    expect(container.querySelector('audio')?.getAttribute('src')).toBe('blob:new')
    expect(createObjectURL).toHaveBeenCalledTimes(1)
    createObjectURL.mockImplementation(() => 'blob:mock-audio')
  })
})

// The download shares the player's lazily fetched blob: nothing is fetched on
// mount, the first click loads the audio and saves it, and from then on the
// control is a plain named link.
describe('EpisodeCard download', () => {
  const AUDIO_URL = '/api/podcasts/episodes/episode:1/audio'
  const BLOB_URL = 'blob:http://localhost/audio-1'
  const createObjectURL = vi.fn(() => BLOB_URL)
  let saved: Array<{ href: string; download: string }> = []
  let clickSpy: ReturnType<typeof vi.spyOn>

  beforeEach(() => {
    apiGet.mockResolvedValue({ data: new Blob(['mp3']) })
    createObjectURL.mockClear()
    Object.defineProperty(URL, 'createObjectURL', { value: createObjectURL, writable: true, configurable: true })
    Object.defineProperty(URL, 'revokeObjectURL', { value: vi.fn(), writable: true, configurable: true })
    saved = []
    // jsdom cannot navigate; record what a programmatic save would download.
    clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      saved.push({ href: this.getAttribute('href') ?? '', download: this.download })
    })
    return () => clickSpy.mockRestore()
  })

  it('fetches nothing on mount and saves the audio as a named mp3 on click', async () => {
    render(
      <EpisodeCard
        episode={makeEpisode({ name: 'AI: news / week 3', audio_url: AUDIO_URL })}
        onDelete={vi.fn()}
      />
    )
    expect(apiGet).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'podcasts.downloadEpisode' }))

    // Once loaded the control is a link to the same blob.
    const link = await screen.findByRole('link', { name: 'podcasts.downloadEpisode' })
    expect(link).toHaveAttribute('href', BLOB_URL)
    expect(link).toHaveAttribute('download', 'AI news week 3.mp3')
    expect(link).toHaveTextContent('common.download')
    expect(apiGet).toHaveBeenCalledTimes(1)
    expect(apiGet).toHaveBeenCalledWith('http://api.test' + AUDIO_URL, { responseType: 'blob' })
    expect(saved).toEqual([{ href: BLOB_URL, download: 'AI news week 3.mp3' }])
  })

  it('does not autoplay or save again when the audio was loaded by the player', async () => {
    const { container } = render(
      <EpisodeCard episode={makeEpisode({ audio_url: AUDIO_URL })} onDelete={vi.fn()} />
    )
    fireEvent.click(screen.getByRole('button', { name: 'podcasts.playAudio' }))

    const link = await screen.findByRole('link', { name: 'podcasts.downloadEpisode' })
    expect(link).toHaveAttribute('download', 'Test Episode.mp3')
    expect(container.querySelector('audio')).not.toBeNull()
    expect(saved).toEqual([])
  })

  it('also shows the download control in the Details dialog', async () => {
    render(<EpisodeCard episode={makeEpisode({ audio_url: AUDIO_URL })} onDelete={vi.fn()} />)
    fireEvent.click(screen.getByText('podcasts.details'))

    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'podcasts.downloadEpisode' }))

    const link = await within(dialog).findByRole('link', { name: 'podcasts.downloadEpisode' })
    expect(link).toHaveAttribute('download', 'Test Episode.mp3')
  })

  it('has no download control when the episode has no audio', () => {
    render(<EpisodeCard episode={makeEpisode({ job_status: 'running' })} onDelete={vi.fn()} />)

    expect(screen.queryByRole('button', { name: 'podcasts.downloadEpisode' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'podcasts.downloadEpisode' })).not.toBeInTheDocument()
  })

  it('has no download control when the audio cannot be fetched', async () => {
    apiGet.mockRejectedValue(new Error('network'))
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})

    try {
      render(<EpisodeCard episode={makeEpisode({ audio_url: AUDIO_URL })} onDelete={vi.fn()} />)
      fireEvent.click(screen.getByRole('button', { name: 'podcasts.downloadEpisode' }))

      expect(await screen.findByText('podcasts.audioUnavailable')).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'podcasts.downloadEpisode' })).not.toBeInTheDocument()
      expect(screen.queryByRole('link', { name: 'podcasts.downloadEpisode' })).not.toBeInTheDocument()
      expect(saved).toEqual([])
    } finally {
      consoleError.mockRestore()
    }
  })
})

describe('episodeAudioFilename', () => {
  it('keeps a plain episode name', () => {
    expect(episodeAudioFilename('Weekly digest')).toBe('Weekly digest.mp3')
  })

  it('removes characters that are not allowed in file names', () => {
    expect(episodeAudioFilename('Q&A: "LLMs" <2026>?')).toBe('Q&A LLMs 2026.mp3')
  })

  it('prefixes names that Windows reserves for devices', () => {
    expect(episodeAudioFilename('CON')).toBe('_CON.mp3')
    expect(episodeAudioFilename('nul.backup')).toBe('_nul.backup.mp3')
    expect(episodeAudioFilename('Com1')).toBe('_Com1.mp3')
    expect(episodeAudioFilename('Console talk')).toBe('Console talk.mp3')
  })

  it('falls back when nothing usable is left', () => {
    expect(episodeAudioFilename('')).toBe('podcast-episode.mp3')
    expect(episodeAudioFilename(null)).toBe('podcast-episode.mp3')
    expect(episodeAudioFilename('...')).toBe('podcast-episode.mp3')
  })
})
