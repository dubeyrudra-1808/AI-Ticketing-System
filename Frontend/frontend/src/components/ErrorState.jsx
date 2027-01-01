import { CircleAlert } from 'lucide-react'

export const ErrorState = ({ error, onRetry, children }) => (
  <div role="alert" className="flex flex-wrap items-center gap-3 rounded border border-bad bg-bad-soft p-3">
    <CircleAlert size={18} aria-hidden="true" className="shrink-0 text-bad" />
    <p className="min-w-0 flex-1 basis-48 break-words">{error.message}</p>
    {onRetry && (
      <button type="button" className="btn" onClick={onRetry}>
        Try again
      </button>
    )}
    {children}
  </div>
)
