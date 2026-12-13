import { useMemo, useState } from 'react';
import { StatusBadge } from '../components/StatusBadge';
import { TicketDetailPanel } from '../components/TicketDetailPanel';
import { DetailTab, ExecutionMode, TicketItem } from '../types/factory';

interface TicketsViewProps {
  tickets: TicketItem[];
  selectedTicketId: string;
  onSelectTicket: (id: string) => void;
  globalExecutionMode: ExecutionMode;
  onRefresh: () => void;
  isRefreshing: boolean;
  onAcceptAndLaunch: (id: string) => void;
  onIgnore: (id: string) => void;
  onRestore: (id: string) => void;
  onCancelRun: (id: string) => void;
  onResumeRun: (id: string) => void;
  onValidateLocally: (id: string) => void;
  onRequestFix: (id: string, feedback: string) => void;
  onOpenExternalPreview: (kind: 'ticket' | 'board', ticket: TicketItem) => void;
  onNotify: (msg: string) => void;
}

type TicketFilter = 'all' | 'examiner' | 'revoir';

export function TicketsView({
  tickets,
  selectedTicketId,
  onSelectTicket,
  globalExecutionMode,
  onRefresh,
  isRefreshing,
  onAcceptAndLaunch,
  onIgnore,
  onRestore,
  onCancelRun,
  onResumeRun,
  onValidateLocally,
  onRequestFix,
  onOpenExternalPreview,
  onNotify,
}: TicketsViewProps) {
  const [filter, setFilter] = useState<TicketFilter>('all');
  const [activeTab, setActiveTab] = useState<DetailTab>('ticket');

  const counts = useMemo(() => {
    const examiner = tickets.filter((t) => t.status === 'À examiner').length;
    const running = tickets.filter(
      (t) => t.status === 'En cours' || t.status === 'En file'
    ).length;
    const revoir = tickets.filter((t) => t.status === 'À revoir').length;
    return {
      total: tickets.length,
      examiner,
      running,
      revoir,
    };
  }, [tickets]);

  const filteredTickets = useMemo(() => {
    if (filter === 'examiner') {
      return tickets.filter((t) => t.status === 'À examiner');
    }
    if (filter === 'revoir') {
      return tickets.filter((t) => t.status === 'À revoir');
    }
    return tickets;
  }, [tickets, filter]);

  const selectedTicket = useMemo(() => {
    return (
      filteredTickets.find((t) => t.id === selectedTicketId) ??
      tickets.find((t) => t.id === selectedTicketId) ??
      filteredTickets[0] ??
      null
    );
  }, [filteredTickets, tickets, selectedTicketId]);

  return (
    <main className="flex-1 px-page-margin py-gutter-xl flex flex-col gap-gutter-lg">
      {/* En-tête de page */}
      <header className="flex flex-wrap items-start justify-between gap-gutter-xl">
        <div className="flex flex-col gap-gutter-xs">
          <span className="font-mono text-mono-xs text-light-primary tracking-wider uppercase">
            DU TICKET AU CHANGEMENT REVU
          </span>
          <h1 className="font-headline text-headline-lg text-light-on-surface text-balance">
            Le prochain changement commence ici.
          </h1>
          <p className="font-body text-body-md text-light-on-surface-variant text-pretty">
            Examinez vos tickets. Lancez ceux qui sont prêts. Gardez la main sur le résultat.
          </p>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={isRefreshing}
          className="shrink-0 inline-flex items-center justify-center gap-gutter-sm px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary"
        >
          <span
            className={`material-symbols-outlined text-[16px] ${
              isRefreshing ? 'animate-spin' : ''
            }`}
            aria-hidden="true"
          >
            refresh
          </span>
          <span>{isRefreshing ? 'Actualisation...' : 'Actualiser'}</span>
        </button>
      </header>

      {/* Rangée d'indicateurs */}
      <section
        aria-label="Indicateurs de file"
        className="flex flex-wrap items-center justify-between gap-gutter-md px-gutter-lg py-gutter-md rounded-md bg-light-surface-container-lowest border border-light-outline-variant"
      >
        <div className="flex flex-wrap items-center gap-gutter-xl">
          <div className="flex items-center gap-gutter-sm">
            <span
              className="inline-block w-2 h-2 rounded-full bg-status-neutral-fg"
              aria-hidden="true"
            />
            <span className="font-label text-label-lg text-light-on-surface tabular-nums">
              {counts.examiner} {counts.examiner > 1 ? 'tickets à examiner' : 'ticket à examiner'}
            </span>
          </div>
          <div className="flex items-center gap-gutter-sm">
            <span
              className={`inline-block w-2 h-2 rounded-full bg-status-info-fg ${
                counts.running > 0 ? 'animate-pulse' : ''
              }`}
              aria-hidden="true"
            />
            <span className="font-label text-label-lg text-light-on-surface tabular-nums">
              {counts.running} en cours
            </span>
          </div>
          <div className="flex items-center gap-gutter-sm">
            <span
              className="inline-block w-2 h-2 rounded-full bg-status-attention-fg"
              aria-hidden="true"
            />
            <span className="font-label text-label-lg text-light-on-surface tabular-nums">
              {counts.revoir} {counts.revoir > 1 ? 'résultats à revoir' : 'résultat à revoir'}
            </span>
          </div>
        </div>
        <div className="flex items-center gap-gutter-xs text-light-primary font-label text-label-md">
          <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
            check
          </span>
          <span>Accord humain avant chaque lancement</span>
        </div>
      </section>

      {/* Mise en page deux colonnes (40% / 60%) */}
      <section
        aria-label="Espace de revue des tickets"
        className="grid grid-cols-12 gap-gutter-lg items-start flex-1"
      >
        {/* Colonne gauche : Liste des tickets */}
        <div className="col-span-12 lg:col-span-5 rounded-md bg-light-surface-container-lowest border border-light-outline-variant flex flex-col overflow-hidden">
          {/* Filtres */}
          <div className="px-gutter-lg py-gutter-md border-b border-light-outline-variant bg-light-surface-container-low flex items-center justify-between gap-gutter-sm">
            <div role="group" aria-label="Filtrer les tickets" className="flex flex-wrap items-center gap-gutter-xs">
              <button
                type="button"
                onClick={() => setFilter('all')}
                className={`px-gutter-md py-gutter-xs rounded-sm font-label text-label-md whitespace-nowrap transition-colors duration-100 ${
                  filter === 'all'
                    ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                    : 'text-light-on-surface-variant hover:bg-light-surface-container'
                }`}
              >
                Tous ({counts.total})
              </button>
              <button
                type="button"
                onClick={() => setFilter('examiner')}
                className={`px-gutter-md py-gutter-xs rounded-sm font-label text-label-md whitespace-nowrap transition-colors duration-100 ${
                  filter === 'examiner'
                    ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                    : 'text-light-on-surface-variant hover:bg-light-surface-container'
                }`}
              >
                À examiner ({counts.examiner})
              </button>
              <button
                type="button"
                onClick={() => setFilter('revoir')}
                className={`px-gutter-md py-gutter-xs rounded-sm font-label text-label-md whitespace-nowrap transition-colors duration-100 ${
                  filter === 'revoir'
                    ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                    : 'text-light-on-surface-variant hover:bg-light-surface-container'
                }`}
              >
                À revoir ({counts.revoir})
              </button>
            </div>
          </div>

          {/* Liste */}
          <div className="divide-y divide-light-outline-variant">
            {filteredTickets.length === 0 ? (
              <div className="p-gutter-xl text-center flex flex-col gap-gutter-xs">
                <p className="font-title text-title-sm text-light-on-surface">
                  Aucun ticket dans ce filtre
                </p>
                <p className="font-body text-body-sm text-light-on-surface-variant">
                  Modifiez le filtre ci-dessus pour consulter les autres tickets.
                </p>
              </div>
            ) : (
              filteredTickets.map((ticket) => {
                const isSelected = selectedTicket?.id === ticket.id;
                return (
                  <button
                    key={ticket.id}
                    type="button"
                    onClick={() => onSelectTicket(ticket.id)}
                    className={`w-full text-left px-gutter-lg py-gutter-md flex flex-col gap-gutter-xs transition-colors duration-100 ${
                      isSelected
                        ? 'bg-light-secondary-container/35 border-l-2 border-light-primary'
                        : 'hover:bg-light-surface-container-low'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-gutter-sm">
                      <span className="font-mono text-mono-sm text-light-on-surface font-medium">
                        {ticket.id}
                      </span>
                      <StatusBadge status={ticket.status} />
                    </div>
                    <p className="font-title text-title-sm text-light-on-surface">
                      {ticket.title}
                    </p>
                    <div className="flex items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
                      <span className="font-mono text-mono-xs">{ticket.source}</span>
                      <span>·</span>
                      <span>{ticket.boardStatus}</span>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Colonne droite : Détail du ticket sélectionné */}
        <TicketDetailPanel
          ticket={selectedTicket}
          activeTab={activeTab}
          onTabChange={setActiveTab}
          globalExecutionMode={globalExecutionMode}
          variant="tickets"
          onAcceptAndLaunch={onAcceptAndLaunch}
          onIgnore={onIgnore}
          onRestore={onRestore}
          onCancelRun={onCancelRun}
          onResumeRun={onResumeRun}
          onValidateLocally={onValidateLocally}
          onRequestFix={onRequestFix}
          onOpenExternalPreview={onOpenExternalPreview}
          onNotify={onNotify}
        />
      </section>
    </main>
  );
}
