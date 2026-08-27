import { describe, it, expect, vi, beforeEach } from 'vitest'
import { downloadTextFile, noteToMarkdown, noteFilename } from './download'

describe('noteToMarkdown', () => {
  it('prepends the title as an H1', () => {
    expect(noteToMarkdown({ title: 'My Note', content: 'body' })).toBe('# My Note\n\nbody')
  })

  it('does not duplicate a heading the content already starts with', () => {
    expect(noteToMarkdown({ title: 'My Note', content: '# My Note\n\nbody' })).toBe('# My Note\n\nbody')
  })

  it('returns the bare content when there is no title', () => {
    expect(noteToMarkdown({ title: null, content: 'body' })).toBe('body')
    expect(noteToMarkdown({ title: '   ', content: 'body' })).toBe('body')
  })

  it('handles empty content', () => {
    expect(noteToMarkdown({ title: 'T', content: null })).toBe('# T\n')
    expect(noteToMarkdown({ title: null, content: null })).toBe('')
  })
})

describe('noteFilename', () => {
  it('slugifies the title', () => {
    expect(noteFilename({ id: 'note:abc', title: 'Meeting Notes: Q3 / Planning!' })).toBe(
      'meeting-notes-q3-planning.md'
    )
  })

  it('keeps non-latin letters', () => {
    expect(noteFilename({ id: 'note:abc', title: 'ノート テスト' })).toBe('ノート-テスト.md')
  })

  it('truncates long titles', () => {
    const name = noteFilename({ id: 'note:abc', title: 'a'.repeat(200) })
    expect(name).toBe(`${'a'.repeat(80)}.md`)
  })

  it('falls back to the id without the table prefix', () => {
    expect(noteFilename({ id: 'note:abc123', title: null })).toBe('note-abc123.md')
    expect(noteFilename({ id: 'abc123', title: '!!!' })).toBe('note-abc123.md')
    expect(noteFilename({ id: '', title: null })).toBe('note-new.md')
  })
})

describe('downloadTextFile', () => {
  const createObjectURL = vi.fn<(blob: Blob) => string>(() => 'blob:mock-note')
  const revokeObjectURL = vi.fn()

  beforeEach(() => {
    createObjectURL.mockClear()
    revokeObjectURL.mockClear()
    Object.defineProperty(URL, 'createObjectURL', { value: createObjectURL, writable: true, configurable: true })
    Object.defineProperty(URL, 'revokeObjectURL', { value: revokeObjectURL, writable: true, configurable: true })
  })

  it('clicks a temporary anchor with the download name and revokes the blob URL', () => {
    const clicked: HTMLAnchorElement[] = []
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(function (this: HTMLAnchorElement) {
        clicked.push(this)
      })

    downloadTextFile('my-note.md', '# hi')

    expect(createObjectURL).toHaveBeenCalledTimes(1)
    const blob = createObjectURL.mock.calls[0][0]
    expect(blob.type).toBe('text/markdown;charset=utf-8')
    expect(clicked).toHaveLength(1)
    expect(clicked[0].download).toBe('my-note.md')
    expect(clicked[0].getAttribute('href')).toBe('blob:mock-note')
    expect(document.body.contains(clicked[0])).toBe(false)
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:mock-note')

    clickSpy.mockRestore()
  })
})
