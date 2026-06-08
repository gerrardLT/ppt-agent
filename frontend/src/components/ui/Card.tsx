import { HTMLAttributes, forwardRef } from 'react'

type CardVariant = 'cream' | 'dark' | 'outline'

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  variant?: CardVariant
}

const variantStyles: Record<CardVariant, string> = {
  cream: 'bg-surface-card text-ink',
  dark: 'bg-surface-dark text-on-dark',
  outline: 'bg-canvas text-ink border border-hairline',
}

export const Card = forwardRef<HTMLDivElement, CardProps>(
  ({ variant = 'cream', className = '', children, ...props }, ref) => {
    return (
      <div
        ref={ref}
        className={`rounded-lg p-8 ${variantStyles[variant]} ${className}`}
        {...props}
      >
        {children}
      </div>
    )
  }
)

Card.displayName = 'Card'
