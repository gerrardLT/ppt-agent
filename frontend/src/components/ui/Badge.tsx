import type { ReactNode } from 'react'

type BadgeVariant = 'default' | 'coral' | 'success' | 'warning' | 'error' | 'muted'

interface BadgeProps {
  variant?: BadgeVariant
  children: ReactNode
  className?: string
}

const variantStyles: Record<BadgeVariant, string> = {
  default: 'bg-surface-card text-ink',
  coral: 'bg-primary text-on-primary',
  success: 'bg-success/15 text-success',
  warning: 'bg-warning/15 text-warning',
  error: 'bg-error/15 text-error',
  muted: 'bg-surface-soft text-muted',
}

export function Badge({ variant = 'default', children, className = '' }: BadgeProps) {
  return (
    <span className={`inline-flex items-center px-3 py-0.5 rounded-pill text-xs font-medium ${variantStyles[variant]} ${className}`}>
      {children}
    </span>
  )
}
