import type { Ticket } from '../types/factory';
import { getStatusBadgeStyle, statusLabel } from '../utils/formatters';

export function TicketBadge({ ticket }: { ticket: Ticket }) {
  if (!ticket.assignment) return <StatusBadge status={ticket.status} />;
  const free = ticket.assignment === 'unassigned';
  return (
    <span className={`px-gutter-sm py-0.5 rounded-sm font-label text-label-sm ${free
      ? 'bg-status-info-bg text-status-info-fg' : 'bg-status-neutral-bg text-status-neutral-fg'}`}>
      {free ? 'Non assigné' : 'Assigné à un autre compte'}
    </span>
  );
}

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
