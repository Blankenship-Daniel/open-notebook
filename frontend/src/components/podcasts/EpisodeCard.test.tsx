import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

import { EpisodeCard } from './EpisodeCard'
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

  it('revokes the object URL when the card unmounts before the download resolves', async () => {
    let resolveGet: (value: { data: Blob }) => void = () => {}
    apiGet.mockReturnValue(new Promise((resolve) => { resolveGet = resolve }))
    const { unmount } = render(
      <EpisodeCard episode={makeEpisode({ audio_url: '/api/podcasts/episodes/1/audio' })} onDelete={vi.fn()} />
    )

    fireEvent.click(screen.getByRole('button', { name: 'podcasts.playAudio' }))
    await waitFor(() => expect(apiGet).toHaveBeenCalledTimes(1))
    unmount()
    resolveGet({ data: new Blob(['audio']) })

    await waitFor(() => expect(revokeObjectURL).toHaveBeenCalledWith('blob:mock-audio'))
  })

  it('offers no player without a protected audio_url (audio_file alone is not playable)', () => {
    render(<EpisodeCard episode={makeEpisode({ audio_file: '/data/podcasts/1.mp3' })} onDelete={vi.fn()} />)
    expect(screen.queryByRole('button', { name: 'podcasts.playAudio' })).toBeNull()
    expect(apiGet).not.toHaveBeenCalled()
  })

  it('shows the unavailable message when the download fails', async () => {
    apiGet.mockRejectedValue(new Error('403'))
    render(<EpisodeCard episode={makeEpisode({ audio_url: '/api/podcasts/episodes/1/audio' })} onDelete={vi.fn()} />)

    fireEvent.click(screen.getByRole('button', { name: 'podcasts.playAudio' }))

    expect(await screen.findByText('podcasts.audioUnavailable')).toBeInTheDocument()
  })
})
