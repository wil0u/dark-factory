import { getStatusBadgeStyle, statusLabel } from '../utils/formatters';

export function StatusBadge({ status }: { status: string }) {
  const style = getStatusBadgeStyle(status);
  return (
    <span
      className={`inline-flex items-center gap-gutter-xs px-gutter-sm py-0.5 rounded-sm font-label text-label-sm whitespace-nowrap ${style.bgClass} ${style.fgClass}`}
    >
      {style.pulse && style.dotClass && (
        <span className={`inline-block w-1.5 h-1.5 rounded-full ${style.dotClass} animate-pulse`} aria-hidden="true" />
      )}
      <span>{statusLabel[status] || status}</span>
    </span>
  );
}
