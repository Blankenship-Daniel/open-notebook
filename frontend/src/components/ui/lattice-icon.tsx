"use client"

import type {} from "@harmonics/lattice-ui/react"
import type { IconName } from "@harmonics/lattice-ui"
import * as React from "react"

import { cn } from "@/lib/utils"

// One of Harmonics' marks (<lattice-icon>), drawn from the lattice's hexagons, triangles and
// diamonds in the text's colour. The element is registered once, in the browser only; until then
// it is an empty box of the same size, so nothing shifts when it draws.
let registering: Promise<void> | null = null
function register() {
  // The elements draw with constructable stylesheets; where there are none (jsdom, an old
  // browser) the mark stays an empty box rather than throwing.
  if (typeof CSSStyleSheet === "undefined" || !("replaceSync" in CSSStyleSheet.prototype)) {
    return Promise.resolve()
  }
  registering ??= import("@harmonics/lattice-ui").then((m) => {
    m.defineLatticeIcon()
  })
  return registering
}

function LatticeIcon({
  name,
  label,
  className,
  ...props
}: Omit<React.ComponentProps<"lattice-icon">, "name"> & { name: IconName; label?: string }) {
  React.useEffect(() => {
    void register()
  }, [])
  return (
    <lattice-icon
      data-slot="lattice-icon"
      name={name}
      label={label}
      aria-hidden={label ? undefined : true}
      className={cn("inline-block size-4 shrink-0 [--lattice-icon-size:1rem]", className)}
      {...props}
    />
  )
}

export { LatticeIcon }
