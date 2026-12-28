import { AlertTriangle } from 'lucide-react';

export function ErrorNotice({
  message,
  onDismiss,
}: {
  message: string;
  onDismiss?: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex items-start gap-2.5 rounded border border-rose-900/70 bg-rose-950/30 px-3 py-2.5 text-sm text-rose-200"
    >
      <AlertTriangle size={16} className="mt-0.5 shrink-0" />
      <div className="min-w-0 flex-1 break-words">{message}</div>
      {onDismiss && (
        <button
          type="button"
          aria-label="Dismiss error"
          onClick={onDismiss}
          className="text-xs text-rose-300 hover:text-white"
        >
          Dismiss
        </button>
      )}
    </div>
  );
}
