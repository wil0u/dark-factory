import { useState } from 'react';
import { TicketItem } from '../types/factory';
import { StatusBadge } from './StatusBadge';

interface ExternalPreviewModalProps {
  preview: { kind: 'ticket' | 'board'; ticket: TicketItem } | null;
  onClose: () => void;
}

export function ExternalPreviewModal({ preview, onClose }: ExternalPreviewModalProps) {
  const [copied, setCopied] = useState(false);

  if (!preview) return null;

  const { kind, ticket } = preview;
  const targetUrl =
    kind === 'ticket' ? ticket.externalTicketUrl : ticket.externalBoardUrl;
  const title =
    kind === 'ticket'
      ? `Fiche externe du ticket ${ticket.id}`
      : `Board associé à ${ticket.source}`;

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(targetUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/35"
      role="dialog"
      aria-modal="true"
      aria-labelledby="external-modal-title"
    >
      <div className="w-full max-w-lg rounded-md bg-light-surface-container-lowest border border-light-outline-variant p-gutter-xl flex flex-col gap-gutter-lg">
        <div className="flex items-start justify-between gap-gutter-md">
          <div className="flex flex-col gap-gutter-xs">
            <div className="flex items-center gap-gutter-sm">
              <span className="font-mono text-mono-sm text-light-on-surface font-medium">
                {ticket.id}
              </span>
              <StatusBadge status={ticket.status} />
            </div>
            <h2
              id="external-modal-title"
              className="font-headline text-headline-md text-light-on-surface"
            >
              {title}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Fermer la fenêtre"
            className="p-1 rounded text-light-on-surface-variant hover:bg-light-surface-container"
          >
            <span className="material-symbols-outlined text-[20px]" aria-hidden="true">
              close
            </span>
          </button>
        </div>

        <div className="p-gutter-md rounded bg-light-surface-container-low border border-light-outline-variant flex flex-col gap-gutter-sm">
          <span className="font-label text-label-sm text-light-on-surface-variant">
            Référence distante (mode démonstration locale)
          </span>
          <code className="font-mono text-mono-xs text-light-on-surface break-all">
            {targetUrl}
          </code>
        </div>

        <div className="flex flex-col gap-gutter-xs font-body text-body-sm text-light-on-surface-variant">
          <p>
            <strong className="font-medium text-light-on-surface">Source :</strong>{' '}
            <span className="font-mono text-mono-xs">{ticket.source}</span> · État board :{' '}
            {ticket.boardStatus}
          </p>
          <p>
            <strong className="font-medium text-light-on-surface">Branche locale :</strong>{' '}
            <span className="font-mono text-mono-xs">{ticket.branch}</span>
          </p>
        </div>

        <div className="flex items-center justify-end gap-gutter-sm pt-gutter-sm border-t border-light-outline-variant">
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center justify-center gap-gutter-xs px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md hover:bg-light-surface-container-low transition-colors"
          >
            <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
              {copied ? 'check' : 'content_copy'}
            </span>
            <span>{copied ? 'Lien copié' : 'Copier l’URL'}</span>
          </button>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex items-center justify-center px-gutter-lg py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-md hover:bg-light-primary-container transition-colors"
          >
            Fermer
          </button>
        </div>
      </div>
    </div>
  );
}
