/**
 * Client-side file download helpers.
 *
 * Notes are plain Markdown held in the database; there is no server-side
 * export endpoint, so "save locally" is a Blob download built from data the
 * frontend already has (same mechanism as the source file download in
 * SourceDetailContent).
 */

export interface NoteLike {
  id: string
  title: string | null
  content: string | null
}

const MAX_SLUG_LENGTH = 80

/** Trigger a browser download of `text` under `filename`. */
export function downloadTextFile(
  filename: string,
  text: string,
  mime = 'text/markdown;charset=utf-8'
): void {
  const blob = new Blob([text], { type: mime })
  const blobUrl = window.URL.createObjectURL(blob)
  downloadUrlAs(filename, blobUrl)
  window.URL.revokeObjectURL(blobUrl)
}

/**
 * Trigger a browser download of `url` under `filename`. The name is only
 * honoured for same-origin, blob: and data: URLs; the caller owns the URL.
 */
export function downloadUrlAs(filename: string, url: string): void {
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
}

/**
 * Markdown body for a note export. The title is prepended as an H1 unless the
 * content already starts with that exact heading, so nothing is lost on export.
 */
export function noteToMarkdown(note: Pick<NoteLike, 'title' | 'content'>): string {
  const content = (note.content ?? '').replace(/^\s+/, '')
  const title = note.title?.trim()
  if (!title) return content
  const heading = `# ${title}`
  if (content.split('\n', 1)[0].trim() === heading) return content
  return content ? `${heading}\n\n${content}` : `${heading}\n`
}

/** `<slugified-title>.md`, or `note-<id>.md` when the note has no usable title. */
export function noteFilename(note: Pick<NoteLike, 'id' | 'title'>): string {
  const slug = (note.title ?? '')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, MAX_SLUG_LENGTH)
    .replace(/-+$/g, '')
  if (slug) return `${slug}.md`
  const id = note.id.replace(/^note:/, '').replace(/[^\p{L}\p{N}_-]+/gu, '-') || 'new'
  return `note-${id}.md`
}
