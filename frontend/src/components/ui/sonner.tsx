"use client"

import { useThemeStore } from "@/lib/stores/theme-store"
import { Toaster as Sonner, ToasterProps } from "sonner"

// Toasts are Harmonics frost panes (glass.css), like every other thing that floats: ink on frost,
// the secondary line in soft ink, which holds its contrast in light and dark.
const Toaster = ({ ...props }: ToasterProps) => {
  const theme = useThemeStore((state) => state.theme)
  const systemTheme = useThemeStore((state) => state.getSystemTheme())
  const effectiveTheme = theme === 'system' ? systemTheme : theme

  return (
    <Sonner
      theme={effectiveTheme as ToasterProps["theme"]}
      className="toaster group"
      // Bottom-right (the default) covers the chat composer and its send button,
      // and the top-right corner holds page actions (Archive, Delete)
      position="top-center"
      toastOptions={{
        classNames: {
          toast: "glass !border-0 !shadow-none",
          description: "!text-(--color-ink-soft)",
        },
      }}
      style={
        {
          "--normal-bg": "var(--color-glass-frost)",
          "--normal-text": "var(--color-ink)",
          "--normal-border": "transparent",
          "--success-bg": "var(--color-glass-frost)",
          "--success-text": "var(--color-ink)",
          "--success-border": "transparent",
          "--error-bg": "var(--color-glass-frost)",
          "--error-text": "var(--color-alert)",
          "--error-border": "transparent",
          "--border-radius": "var(--radius-universal-soft-large)",
        } as React.CSSProperties
      }
      {...props}
    />
  )
}

export { Toaster }
