import { AlertTriangle, Inbox, Loader2, ServerOff } from "lucide-react";
import { Button } from "./button";

interface StatePanelProps {
  kind: "loading" | "empty" | "error" | "unavailable";
  title: string;
  description: string;
  onRetry?: () => void;
}

export function StatePanel({
  kind,
  title,
  description,
  onRetry,
}: StatePanelProps) {
  const Icon =
    kind === "loading"
      ? Loader2
      : kind === "empty"
        ? Inbox
        : kind === "unavailable"
          ? ServerOff
          : AlertTriangle;

  return (
    <div
      role={kind === "error" || kind === "unavailable" ? "alert" : "status"}
      className="flex flex-col items-center justify-center rounded-lg border border-borderSubtle bg-surface p-8 text-center"
    >
      <Icon
        className={`mb-3 h-7 w-7 ${
          kind === "loading"
            ? "animate-spin text-sky-400"
            : kind === "error" || kind === "unavailable"
              ? "text-amber-400"
              : "text-mutedForeground"
        }`}
      />
      <p className="text-sm font-medium text-foreground">{title}</p>
      <p className="mt-1 max-w-md text-xs text-mutedForeground">{description}</p>
      {onRetry && (
        <Button onClick={onRetry} size="sm" className="mt-4">
          Retry
        </Button>
      )}
    </div>
  );
}

