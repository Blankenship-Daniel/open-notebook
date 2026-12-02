import { cn } from '@/lib/utils'

// How much is inside, drawn as Harmonics draws it (DESIGN.md › Elevation & Depth › Cubes): a
// stack of the lattice's cubes, each a hexagon covered in three diamonds, lit from the upper left
// (top in the first depth tone, left mid, right deepest). Nothing is in it: the inside corner of an
// empty box, in the empty tone. The count is always said in words beside it as well, so the stack
// is hidden from screen readers.

const ROOT3 = Math.sqrt(3)

// Where each cube stands, in the order they fill: the bottom row, then the row behind and above
// it, then the top. Units are the cube's side; y grows downward.
const PLACES: ReadonlyArray<readonly [number, number]> = [
  [0, 0], [2, 0], [4, 0],
  [1, -1.5], [3, -1.5],
  [2, -3],
]

/** 0 → none; then one cube per doubling: 1, 3, 6, 11, 21, 41 items and up. */
export function cubesFor(count: number): number {
  if (count <= 0) return 0
  const steps = [1, 3, 6, 11, 21, 41]
  return steps.filter((n) => count >= n).length
}

function cube(cx: number, cy: number, s: number, key: string) {
  const w = (s * ROOT3) / 2
  const T = `${cx},${cy - s}`
  const UR = `${cx + w},${cy - s / 2}`
  const LR = `${cx + w},${cy + s / 2}`
  const B = `${cx},${cy + s}`
  const LL = `${cx - w},${cy + s / 2}`
  const UL = `${cx - w},${cy - s / 2}`
  const C = `${cx},${cy}`
  return (
    <g key={key}>
      <polygon points={`${T} ${UR} ${C} ${UL}`} fill="var(--color-depth-1)" />
      <polygon points={`${UL} ${C} ${B} ${LL}`} fill="var(--color-depth-3)" />
      <polygon points={`${C} ${UR} ${LR} ${B}`} fill="var(--color-depth-5)" />
    </g>
  )
}

export function CubeStack({
  count,
  side = 7,
  className,
}: {
  /** how many things are inside */
  count: number
  /** a cube's side, in pixels */
  side?: number
  className?: string
}) {
  const s = side
  const w = (s * ROOT3) / 2
  const n = cubesFor(count)

  if (n === 0) {
    // the inside corner of an empty box: three diamonds turned, in the empty tone, its seams ruled
    const cx = w
    const cy = s
    const T = `${cx},${cy - s}`
    const UR = `${cx + w},${cy - s / 2}`
    const LR = `${cx + w},${cy + s / 2}`
    const B = `${cx},${cy + s}`
    const LL = `${cx - w},${cy + s / 2}`
    const UL = `${cx - w},${cy - s / 2}`
    const C = `${cx},${cy}`
    return (
      <svg
        aria-hidden
        className={cn('shrink-0', className)}
        width={2 * w}
        height={2 * s}
        viewBox={`0 0 ${2 * w} ${2 * s}`}
      >
        <polygon points={`${UL} ${T} ${C} ${LL}`} fill="var(--color-cell-empty)" />
        <polygon points={`${T} ${UR} ${LR} ${C}`} fill="color-mix(in srgb, var(--color-cell-empty), var(--color-ink) 8%)" />
        <polygon points={`${LL} ${C} ${LR} ${B}`} fill="color-mix(in srgb, var(--color-cell-empty) 92%, var(--color-paper))" />
        <polyline
          points={`${T} ${C} ${LL}`}
          fill="none"
          stroke="var(--color-rule)"
          strokeWidth={1}
          strokeLinejoin="round"
        />
        <line x1={cx} y1={cy} x2={cx + w} y2={cy + s / 2} stroke="var(--color-rule)" strokeWidth={1} />
      </svg>
    )
  }

  // the stack's box: six sides across, four tall at most
  const width = 6 * w
  const height = 5 * s
  const ox = w // the first cube's centre
  const oy = 4 * s
  const placed = PLACES.slice(0, n)
  // back rows first, so the row in front covers where they meet
  const order = [...placed].sort((a, b) => a[1] - b[1])
  return (
    <svg
      aria-hidden
      className={cn('shrink-0', className)}
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
    >
      {order.map(([x, y]) => cube(ox + x * w, oy + y * s, s, `${x}:${y}`))}
    </svg>
  )
}
