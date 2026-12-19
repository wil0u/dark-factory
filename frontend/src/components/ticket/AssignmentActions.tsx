import { useState } from 'react';
import { api } from '../../api';
import type { Ticket } from '../../types/factory';
import { primaryButton } from './buttons';

export function AssignmentActions({ ticket, source, onAssigned }: {
  ticket: Ticket;
  source?: string;
  onAssigned?: (ticket: Ticket) => Promise<void>;
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  if (ticket.assignment !== 'unassigned' || !onAssigned) return null;

  async function assign() {
    if (!source || !onAssigned) return;
    setPending(true);
    setError('');
    try {
      const path = `/sources/${encodeURIComponent(source)}/issues/${encodeURIComponent(ticket.id)}/assign`;
      await onAssigned(await api<Ticket>(path, 'POST'));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setPending(false);
    }
  }
  return (
    <div className="px-gutter-lg py-gutter-md border-t border-light-outline-variant bg-light-surface-container-low flex flex-wrap items-center justify-between gap-gutter-md">
      <p className="font-body text-body-sm text-light-on-surface-variant">
        {source ? 'L’attribution modifie le ticket sur le tracker sans lancer d’agent.' : 'Sélectionnez une source pour choisir le compte à utiliser.'}
      </p>
      {source && (
        <button type="button" className={primaryButton} disabled={pending} onClick={assign}>
          {pending ? 'Attribution…' : 'M’attribuer'}
        </button>
      )}
      {error && <p role="alert" className="text-status-error-fg text-body-sm">{error}</p>}
    </div>
  );
}
