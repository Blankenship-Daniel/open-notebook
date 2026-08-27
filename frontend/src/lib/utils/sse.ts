/**
 * Incremental parser for the `data:` lines of a server-sent-event byte stream.
 *
 * Network reads don't align with event boundaries: a chunk can end in the
 * middle of a multi-byte UTF-8 sequence or in the middle of a `data:` line.
 * The parser therefore keeps a persistent decoder (`{ stream: true }`) and a
 * text buffer, only emitting lines that have been terminated by `\n`, and
 * holding the trailing partial line until the next chunk (or `flush()` at end
 * of stream). Blank lines, comments (`: keepalive`) and other fields are
 * ignored - the API only ever sends JSON payloads on `data:` lines.
 */
export interface SseParser {
  /** Feed one chunk; returns the payload of every complete `data:` line. */
  push(chunk: Uint8Array): string[]
  /** End of stream: decode any buffered bytes and return a final unterminated `data:` line, if any. */
  flush(): string[]
}

function extractData(lines: string[]): string[] {
  const out: string[] = []
  for (const line of lines) {
    if (!line.startsWith('data:')) continue
    const payload = line.slice(5).trim()
    if (payload) out.push(payload)
  }
  return out
}

export function createSseParser(): SseParser {
  const decoder = new TextDecoder()
  let buffer = ''

  return {
    push(chunk) {
      buffer += decoder.decode(chunk, { stream: true })
      const lines = buffer.split('\n')
      // Keep the last (possibly incomplete) line in the buffer.
      buffer = lines.pop() || ''
      return extractData(lines)
    },
    flush() {
      buffer += decoder.decode()
      const rest = buffer
      buffer = ''
      return rest ? extractData([rest]) : []
    },
  }
}
