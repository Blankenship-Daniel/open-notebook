// Copies the libraries Playground artifacts may use into public/playground-libs,
// so artifacts run with no network (the corporate network blocks the CDNs).
// Runs before `next dev` and `next build` (package.json pre-scripts). The
// paths here are the ones prompts/playground/system.jinja tells the agent.
import { cpSync, existsSync, mkdirSync, rmSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const nm = join(root, 'node_modules')
const out = join(root, 'public', 'playground-libs')

const files = [
  ['three/build/three.module.min.js', 'three/three.module.min.js'],
  ['chart.js/dist/chart.umd.js', 'chart.umd.js'],
  ['d3/dist/d3.min.js', 'd3.min.js'],
  ['mermaid/dist/mermaid.min.js', 'mermaid.min.js'],
  ['marked/marked.min.js', 'marked.min.js'],
  ['xlsx/dist/xlsx.full.min.js', 'xlsx.full.min.js'],
  ['katex/dist/katex.min.js', 'katex/katex.min.js'],
  ['katex/dist/katex.min.css', 'katex/katex.min.css'],
]
const dirs = [
  ['katex/dist/fonts', 'katex/fonts'],
  // three.js addons, imported as 'three/addons/<dir>/<file>.js' through the import map
  ...['controls', 'geometries', 'math', 'utils', 'environments', 'postprocessing', 'shaders'].map(
    (d) => [`three/examples/jsm/${d}`, `three/addons/${d}`]
  ),
]

rmSync(out, { recursive: true, force: true })
for (const [from, to] of [...files, ...dirs]) {
  const src = join(nm, from)
  if (!existsSync(src)) {
    console.error(`[playground-libs] missing ${from}; run npm install`)
    process.exit(1)
  }
  mkdirSync(dirname(join(out, to)), { recursive: true })
  cpSync(src, join(out, to), { recursive: true })
}
console.log(`[playground-libs] copied ${files.length} files and ${dirs.length} folders`)
