import type { ButtonHTMLAttributes } from 'react';
import { cn } from '@/lib/utils';

type Variant = 'primary' | 'live' | 'secondary' | 'danger' | 'ghost';

const VARIANTS: Record<Variant, string> = {
  primary: 'bg-primary text-primary-foreground hover:bg-primary/90',
  live: 'bg-success text-success-foreground hover:bg-success/90',
  secondary: 'bg-background text-foreground shadow-[0_0_0_1px_hsl(var(--border))] hover:bg-accent',
  danger: 'bg-destructive text-destructive-foreground hover:bg-destructive/90',
  ghost: 'text-muted-foreground hover:bg-accent hover:text-foreground',
};

interface PanelButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant: Variant;
  size?: 'sm' | 'md';
}

/** The panel's compact button: menu-sized, so it fits a 340px column. */
export function PanelButton({ variant, size = 'md', className, ...props }: PanelButtonProps) {
  return (
    <button
      type="button"
      className={cn(
        'inline-flex shrink-0 select-none items-center justify-center gap-1.5 rounded-[7px] font-medium transition-colors duration-150',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-popover',
        'active:scale-[0.97] disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-3.5 [&_svg]:shrink-0',
        size === 'md' ? 'h-7 px-2.5 text-[12px]' : 'h-6 px-2 text-[11.5px]',
        VARIANTS[variant],
        className
      )}
      {...props}
    />
  );
}
