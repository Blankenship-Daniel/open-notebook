import * as React from "react"
import { Slot } from "@radix-ui/react-slot"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/lib/utils"

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm font-medium transition-all disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg:not([class*='size-'])]:size-4 shrink-0 [&_svg]:shrink-0 outline-none focus-visible:outline-(length:--tree-focus-width) focus-visible:outline-solid focus-visible:outline-(--color-ink) focus-visible:outline-offset-(length:--tree-focus-offset-width) aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40 aria-invalid:border-destructive",
  {
    variants: {
      variant: {
        // Harmonics glass keys (@harmonics/lattice-ui/glass.css): `glass` plus the kind in
        // data-glass, set by Button below. A key keeps its frame, the line that says where it is.
        default: "glass border border-(--color-ink)",
        destructive: "glass border border-(--color-error)",
        outline: "glass border border-(--color-frame)",
        secondary: "glass border border-(--color-frame)",
        ghost:
          "hover:bg-accent hover:text-accent-foreground",
        link: "text-primary underline-offset-4 hover:underline",
      },
      size: {
        // Harmonics keys are a finger's target tall (--tree-target-size, 44px) and round as a pill
        default: "h-(--tree-target-size) rounded-full px-5 has-[>svg]:px-4",
        sm: "h-9 rounded-full gap-1.5 px-3.5 has-[>svg]:px-3",
        lg: "h-12 rounded-full px-7 has-[>svg]:px-5",
        icon: "size-(--tree-target-size) rounded-full",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

// The kind of glass each key is cut from; ghost and link stay bare.
const GLASS_KIND: Record<string, string | undefined> = {
  default: "smoke",
  destructive: "clay",
  outline: "clear",
  secondary: "frost",
}

function Button({
  className,
  variant,
  size,
  asChild = false,
  ...props
}: React.ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean
  }) {
  const Comp = asChild ? Slot : "button"
  const glass = GLASS_KIND[variant ?? "default"]

  return (
    <Comp
      data-slot="button"
      data-glass={glass}
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  )
}

export { Button, buttonVariants }
