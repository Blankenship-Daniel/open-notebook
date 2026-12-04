// The Playground board's camera: a pan (x, y, in screen px) and a scale (s).
// A board point p appears on screen at (p.x * s + x, p.y * s + y).

import type { PlaygroundViewport } from '@/lib/types/playground'

export const MIN_SCALE = 0.2
export const MAX_SCALE = 2.5

export interface Rect {
  x: number
  y: number
  w: number
  h: number
}

export const clampScale = (s: number) => Math.min(MAX_SCALE, Math.max(MIN_SCALE, s))

/** Zoom by `factor` about a screen point, so the board under it stays put. */
export function zoomAt(cam: PlaygroundViewport, factor: number, px: number, py: number): PlaygroundViewport {
  const s = clampScale(cam.s * factor)
  const k = s / cam.s
  return { s, x: px - (px - cam.x) * k, y: py - (py - cam.y) * k }
}

/** The box that holds every rect, or null for none. */
export function bounds(rects: Rect[]): Rect | null {
  if (!rects.length) return null
  const left = Math.min(...rects.map((r) => r.x))
  const top = Math.min(...rects.map((r) => r.y))
  const right = Math.max(...rects.map((r) => r.x + r.w))
  const bottom = Math.max(...rects.map((r) => r.y + r.h))
  return { x: left, y: top, w: right - left, h: bottom - top }
}

/**
 * The camera that shows `content` whole inside `view` (the part of the screen
 * the glass leaves free), centred, never zoomed in past 100%.
 */
export function fitCamera(content: Rect, view: Rect, pad = 32): PlaygroundViewport {
  const vw = Math.max(1, view.w - pad * 2)
  const vh = Math.max(1, view.h - pad * 2)
  const s = clampScale(Math.min(1, vw / Math.max(1, content.w), vh / Math.max(1, content.h)))
  return {
    s,
    x: view.x + pad + (vw - content.w * s) / 2 - content.x * s,
    y: view.y + pad + (vh - content.h * s) / 2 - content.y * s,
  }
}

/** Keep the scale, and centre `target` in `view`. */
export function centerOn(cam: PlaygroundViewport, target: Rect, view: Rect): PlaygroundViewport {
  return {
    s: cam.s,
    x: view.x + view.w / 2 - (target.x + target.w / 2) * cam.s,
    y: view.y + view.h / 2 - (target.y + target.h / 2) * cam.s,
  }
}

/** Whether `target` is wholly on screen inside `view`. */
export function isInView(cam: PlaygroundViewport, target: Rect, view: Rect): boolean {
  const x = target.x * cam.s + cam.x
  const y = target.y * cam.s + cam.y
  return x >= view.x && y >= view.y && x + target.w * cam.s <= view.x + view.w && y + target.h * cam.s <= view.y + view.h
}

/**
 * One tile of the hex lattice (Harmonics, packages/grid/src/lattice.ts):
 * pointy-top hexagons of size `size` (centre to corner) repeat every √3·size
 * across and 3·size down, so one tile of edges covers the whole plane.
 */
export function latticeTile(size: number): { w: number; h: number; d: string } {
  const s = size
  const w = Math.sqrt(3) * s
  const a = w / 2
  return {
    w,
    h: 3 * s,
    d: `M ${a} 0 V ${0.5 * s} L 0 ${s} V ${2 * s} L ${a} ${2.5 * s} V ${3 * s} M ${a} ${0.5 * s} L ${w} ${s} V ${2 * s} L ${a} ${2.5 * s}`,
  }
}

/** File name and type for downloading an artifact as it is stored. */
export function artifactFile(title: string, kind: string): { name: string; type: string } {
  const base = title.replace(/[\\/:*?"<>|]+/g, ' ').trim() || 'artifact'
  switch (kind) {
    case 'html':
      return { name: `${base}.html`, type: 'text/html' }
    case 'markdown':
      return { name: `${base}.md`, type: 'text/markdown' }
    case 'mermaid':
      return { name: `${base}.mmd`, type: 'text/plain' }
    case 'svg':
      return { name: `${base}.svg`, type: 'image/svg+xml' }
    case 'sheet':
      return { name: `${base}.csv`, type: 'text/csv' }
    default:
      return { name: `${base}.txt`, type: 'text/plain' }
  }
}
