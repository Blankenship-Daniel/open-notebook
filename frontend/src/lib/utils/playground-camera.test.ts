import { describe, expect, it } from 'vitest'
import {
  artifactFile,
  bounds,
  centerOn,
  fitCamera,
  isInView,
  latticeTile,
  MAX_SCALE,
  MIN_SCALE,
  zoomAt,
} from './playground-camera'

describe('zoomAt', () => {
  it('keeps the board point under the cursor fixed', () => {
    const cam = { x: 100, y: 50, s: 1 }
    const px = 400
    const py = 300
    const boardX = (px - cam.x) / cam.s
    const boardY = (py - cam.y) / cam.s
    const next = zoomAt(cam, 2, px, py)
    expect(next.s).toBe(2)
    expect(boardX * next.s + next.x).toBeCloseTo(px)
    expect(boardY * next.s + next.y).toBeCloseTo(py)
  })

  it('clamps the scale', () => {
    expect(zoomAt({ x: 0, y: 0, s: 1 }, 100, 0, 0).s).toBe(MAX_SCALE)
    expect(zoomAt({ x: 0, y: 0, s: 1 }, 0.001, 0, 0).s).toBe(MIN_SCALE)
  })
})

describe('bounds', () => {
  it('is null for nothing and holds every rect otherwise', () => {
    expect(bounds([])).toBeNull()
    expect(
      bounds([
        { x: 10, y: 20, w: 100, h: 50 },
        { x: -40, y: 100, w: 20, h: 20 },
      ])
    ).toEqual({ x: -40, y: 20, w: 150, h: 100 })
  })
})

describe('fitCamera', () => {
  it('centres small content at 100%, never zooming in', () => {
    const cam = fitCamera({ x: 0, y: 0, w: 100, h: 100 }, { x: 0, y: 0, w: 1000, h: 800 })
    expect(cam.s).toBe(1)
    expect(cam.x).toBeCloseTo(450)
    expect(cam.y).toBeCloseTo(350)
  })

  it('zooms out so wide content fits the free view', () => {
    const view = { x: 0, y: 100, w: 1000, h: 600 }
    const content = { x: 0, y: 0, w: 3000, h: 400 }
    const cam = fitCamera(content, view, 0)
    expect(cam.s).toBeCloseTo(1000 / 3000)
    expect(isInView(cam, content, { x: -0.01, y: 99.99, w: 1000.02, h: 600.02 })).toBe(true)
  })
})

describe('centerOn', () => {
  it('puts the target in the middle of the view at the same scale', () => {
    const cam = centerOn({ x: 0, y: 0, s: 0.5 }, { x: 1000, y: 1000, w: 200, h: 100 }, { x: 0, y: 0, w: 800, h: 600 })
    expect(cam.s).toBe(0.5)
    expect(1100 * cam.s + cam.x).toBeCloseTo(400)
    expect(1050 * cam.s + cam.y).toBeCloseTo(300)
  })
})

describe('latticeTile', () => {
  it('is √3·size by 3·size', () => {
    const tile = latticeTile(10)
    expect(tile.w).toBeCloseTo(17.3205, 3)
    expect(tile.h).toBe(30)
    expect(tile.d.startsWith('M ')).toBe(true)
  })
})

describe('artifactFile', () => {
  it('names the file by kind and strips path characters', () => {
    expect(artifactFile('Q3: sales/region', 'sheet')).toEqual({ name: 'Q3  sales region.csv', type: 'text/csv' })
    expect(artifactFile('  ', 'markdown').name).toBe('artifact.md')
    expect(artifactFile('Map', 'mermaid').name).toBe('Map.mmd')
  })
})
