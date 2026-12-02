import type { LucideIcon } from 'lucide-react'

interface EmptyStateProps {
  /** a mark above the title; `art` takes its place when given */
  icon?: LucideIcon
  /** a drawing in place of the icon (a lattice piece) */
  art?: React.ReactNode
  title: string
  description: string
  action?: React.ReactNode
}

// An empty screen is an invitation to act: what is missing, in words, and the one thing to do.
export function EmptyState({ icon: Icon, art, title, description, action }: EmptyStateProps) {
  return (
    <div className="text-center py-12">
      {art ? (
        <div className="mb-5 flex justify-center">{art}</div>
      ) : Icon ? (
        <Icon className="h-12 w-12 mx-auto text-muted-foreground/60 mb-4" />
      ) : null}
      <h3 className="font-display text-lg font-medium text-foreground mb-2">{title}</h3>
      <p className="text-muted-foreground mb-4">{description}</p>
      {action}
    </div>
  )
}
