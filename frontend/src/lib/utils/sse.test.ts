import { describe, it, expect } from 'vitest'
import { createSseParser } from './sse'

const enc = new TextEncoder()

describe('createSseParser', () => {
  it('parses complete data lines and skips blanks, comments and other fields', () => {
    const parser = createSseParser()
    const out = parser.push(enc.encode('event: ping\n: keepalive\n\ndata: {"a":1}\n\ndata:{"b":2}\n'))
    expect(out).toEqual(['{"a":1}', '{"b":2}'])
  })

  it('keeps a data: line split across two chunks intact', () => {
    const parser = createSseParser()
    const first = parser.push(enc.encode('data: {"type":"ai_message","con'))
    expect(first).toEqual([])
    const second = parser.push(enc.encode('tent":"hello"}\n\n'))
    expect(second).toEqual(['{"type":"ai_message","content":"hello"}'])
  })

  it('does not corrupt a multi-byte character split across chunks', () => {
    const parser = createSseParser()
    const bytes = enc.encode('data: {"content":"日本語 🙂"}\n')
    // Find the start of the first multi-byte sequence and cut inside it.
    const cut = Array.from(bytes).findIndex((b) => b >= 0x80) + 1
    const out = [...parser.push(bytes.slice(0, cut)), ...parser.push(bytes.slice(cut))]
    expect(out).toEqual(['{"content":"日本語 🙂"}'])
    expect(JSON.parse(out[0]).content).toBe('日本語 🙂')
    expect(out[0]).not.toContain('�')
  })

  it('tolerates CRLF line endings', () => {
    const parser = createSseParser()
    expect(parser.push(enc.encode('data: {"x":1}\r\n\r\n'))).toEqual(['{"x":1}'])
  })

  it('returns an unterminated trailing line only on flush', () => {
    const parser = createSseParser()
    expect(parser.push(enc.encode('data: {"a":1}\ndata: {"b":2}'))).toEqual(['{"a":1}'])
    expect(parser.flush()).toEqual(['{"b":2}'])
    expect(parser.flush()).toEqual([])
  })
})
