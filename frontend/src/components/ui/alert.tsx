import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/lib/utils"

const alertVariants = cva(
  // Harmonics' status line (page.css › .status): what is loading, saved or went wrong, in words,
  // with no box round it. Destructive is the alert crimson, kept for what asks for a decision.
  "relative w-full py-1 [&>svg~*]:pl-7 [&>svg]:absolute [&>svg]:left-0 [&>svg]:top-[0.4rem] [&>svg]:text-(--color-ink-soft)",
  {
    variants: {
      variant: {
        default: "text-foreground",
        destructive:
          "text-(--color-alert) [&>svg]:text-(--color-alert) [&_[data-slot=alert-description]]:text-(--color-alert)",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
)

const Alert = React.forwardRef<
  HTMLDivElement,
  React.HTMLAttributes<HTMLDivElement> & VariantProps<typeof alertVariants>
>(({ className, variant, ...props }, ref) => (
  <div
    ref={ref}
    role="alert"
    className={cn(alertVariants({ variant }), className)}
    {...props}
  />
))
Alert.displayName = "Alert"

const AlertTitle = React.forwardRef<
  HTMLParagraphElement,
  React.HTMLAttributes<HTMLHeadingElement>
>(({ className, ...props }, ref) => (
  <h5
    ref={ref}
    className={cn("mb-1 font-medium leading-none tracking-tight", className)}
    {...props}
  />
))
AlertTitle.displayName = "AlertTitle"

const AlertDescription = React.forwardRef<
  HTMLParagraphElement,
  React.HTMLAttributes<HTMLParagraphElement>
>(({ className, ...props }, ref) => (
  <div
    ref={ref}
    data-slot="alert-description"
    className={cn("text-sm text-(--color-ink-soft) [&_p]:leading-relaxed", className)}
    {...props}
  />
))
AlertDescription.displayName = "AlertDescription"

export { Alert, AlertTitle, AlertDescription }