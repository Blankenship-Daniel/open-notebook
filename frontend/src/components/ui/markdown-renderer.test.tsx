import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'

import { MarkdownRenderer } from './markdown-renderer'

describe('MarkdownRenderer', () => {
  it('renders basic markdown', () => {
    const { container } = render(<MarkdownRenderer>{'# Title\n\nSome **bold** text'}</MarkdownRenderer>)
    expect(container.querySelector('h1')?.textContent).toBe('Title')
    expect(container.querySelector('strong')?.textContent).toBe('bold')
  })

  it('highlights fenced code blocks for registered languages', () => {
    const { container } = render(
      <MarkdownRenderer>{'```python\ndef hello():\n    return 42\n```'}</MarkdownRenderer>
    )
    // PrismLight emits token spans when the grammar is registered; a plain
    // fallback would leave the code block without any token markup.
    expect(container.querySelectorAll('span[class*="token"]').length).toBeGreaterThan(0)
  })

  it('falls back to plain text for unknown languages without crashing', () => {
    const { container } = render(
      <MarkdownRenderer>{'```notalanguage\nsome content\n```'}</MarkdownRenderer>
    )
    expect(container.textContent).toContain('some content')
  })

  it('renders inline code without a highlighter block', () => {
    const { container } = render(<MarkdownRenderer>{'Use `npm ci` here'}</MarkdownRenderer>)
    expect(container.querySelector('code')?.textContent).toBe('npm ci')
    expect(container.querySelectorAll('span[class*="token"]').length).toBe(0)
  })

  it('renders KaTeX math (inline and display) through the sanitize step', () => {
    const { container } = render(
      <MarkdownRenderer>{'Inline $x^2 + y^2 = z^2$ and display:\n\n$$\n\\int_0^1 f(x)\\,dx\n$$'}</MarkdownRenderer>
    )
    expect(container.querySelectorAll('.katex').length).toBe(2)
    expect(container.querySelector('.katex-mathml math')).not.toBeNull()
    expect(container.querySelector('.katex-display')).not.toBeNull()
  })

  it('keeps reference links (#ref-…) and their hrefs intact', () => {
    const { container } = render(<MarkdownRenderer>{'See [source:abc](#ref-source-abc)'}</MarkdownRenderer>)
    expect(container.querySelector('a')?.getAttribute('href')).toBe('#ref-source-abc')
  })
})

// Every consumer renders LLM output or scraped pages and the auth token lives
// in localStorage, so raw HTML must never become live markup here. These
// pin the invariant so that adding rehype-raw (or reordering plugins) fails
// loudly instead of silently turning the renderer into a stored-XSS sink.
describe('MarkdownRenderer sanitization', () => {
  it('renders a <script> tag inert', () => {
    const { container } = render(<MarkdownRenderer>{'before <script>window.__pwned = true</script> after'}</MarkdownRenderer>)
    // The tag itself must not exist as an element; its body surviving as
    // plain, escaped text is fine (that is what "inert" means here).
    expect(container.querySelector('script')).toBeNull()
    expect(container.innerHTML).not.toContain('<script')
  })

  it('never emits an inline event handler', () => {
    const { container } = render(<MarkdownRenderer>{'<img src="x" onerror="window.__pwned = true">'}</MarkdownRenderer>)
    expect(container.querySelector('img[onerror]')).toBeNull()
    expect(container.innerHTML).not.toContain('onerror')
  })

  it('strips javascript: URLs from links', () => {
    const { container } = render(<MarkdownRenderer>{'[x](javascript:alert(1))'}</MarkdownRenderer>)
    const link = container.querySelector('a')
    expect(link?.getAttribute('href') ?? '').not.toContain('javascript:')
  })

  it('renders a raw <iframe> inert', () => {
    const { container } = render(<MarkdownRenderer>{'<iframe src="https://evil.example"></iframe>'}</MarkdownRenderer>)
    expect(container.querySelector('iframe')).toBeNull()
  })
})
