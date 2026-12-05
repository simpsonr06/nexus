import * as React from "react";
import { cn } from "@/lib/utils";

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "ghost";
  size?: "sm" | "md";
}

export function Button({
  className,
  variant = "secondary",
  size = "md",
  ...props
}: ButtonProps) {
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center gap-1.5 rounded-md border text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accentPrimary disabled:pointer-events-none disabled:opacity-50",
        variant === "primary" &&
          "border-sky-500/40 bg-sky-500/15 text-sky-300 hover:bg-sky-500/25",
        variant === "secondary" &&
          "border-borderSubtle bg-surfaceElevated text-foreground hover:border-borderStrong",
        variant === "ghost" &&
          "border-transparent bg-transparent text-mutedForeground hover:bg-surfaceElevated hover:text-foreground",
        size === "sm" ? "h-8 px-2.5" : "h-9 px-3.5",
        className,
      )}
      {...props}
    />
  );
}

