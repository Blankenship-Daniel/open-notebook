import { defaultSchema, type Options as Schema } from 'rehype-sanitize'

// Shared rehype-sanitize schema for every markdown surface (MarkdownRenderer,
// MarkdownEditor preview). All of them render LLM output or scraped pages,
// and the auth bearer token lives in localStorage, so any raw HTML that
// reaches the DOM live is a stored-XSS -> credential-theft chain. The default
// schema already strips <script>/<iframe>/<style>, event handlers and
// javascript: URLs; the additions below re-admit exactly the markup our own
// pipeline produces and nothing an attacker could use.
//
// Ordering is load-bearing: sanitize must run *before* rehypeKatex. KaTeX's
// generated markup (katex-html spans with inline styles, MathML) is not in
// this schema on purpose - allowing `style` on spans would let user HTML do
// CSS-based UI redress - so it only survives because it is produced after
// sanitize has run. The math *input* that remark-math emits
// (<code class="language-math math-inline|math-display">) does pass through
// sanitize, hence the extra `code` class values; without them display math
// would silently render inline.
//
// The remaining additions exist for @uiw/react-md-editor: its rehypeRewrite
// injects a copy button into code blocks (div.copied[data-code] + two octicon
// SVGs) *before* user plugins run, so the default schema would strip it. The
// div keys must be the literal lowercase 'class'/'data-code' the library sets
// (hast-util-sanitize matches raw property keys); the SVGs are authored in
// camelCase, so camelCase is correct there. Worst case this permits from
// user-authored raw HTML: a decoy div that copies attacker-chosen text on
// click, plus inert static SVGs.
export const SANITIZE_SCHEMA: Schema = {
  ...defaultSchema,
  tagNames: [...(defaultSchema.tagNames ?? []), 'svg', 'path'],
  attributes: {
    ...defaultSchema.attributes,
    code: [['className', /^language-./, 'math-inline', 'math-display']],
    div: [...(defaultSchema.attributes?.div ?? []), ['class', 'copied'], 'data-code'],
    svg: [['className', 'octicon-copy', 'octicon-check'], 'ariaHidden', 'viewBox', 'fill', 'height', 'width'],
    path: ['fillRule', 'd'],
  },
}
