import { useMemo, useState } from 'react';
import { Icon } from '../components/Icon';
import { FilterButton, Indicator, IndicatorRow, PageHeader, plural } from '../components/common';
import { StatusBadge } from '../components/StatusBadge';
import { MasterDetail, listCardClass } from '../components/MasterDetail';
import { TicketDetailPanel, type Decision } from '../components/TicketDetailPanel';
import type { DetailTab, FactoryState, Plan, Run, Ticket } from '../types/factory';
import type { PlanHandlers } from '../components/plan/PlanDetailPanel';
import { ACTIVE_STATUSES, TO_EXAMINE_STATUSES } from '../utils/formatters';

interface TicketsViewProps {
  tickets: Ticket[];
  sources?: FactoryState['sources'];
  runs: Record<string, Run>;
  runTicks: Record<string, number>;
  /** The ticket opened by the route, if any. */
  selectedTicketId?: string;
  /** Default selection on large screens when none is opened. */
  fallbackTicketId?: string | null;
  onSelectTicket: (id: string | null) => void;
  globalExecutionMode: string;
  onRefresh: () => void;
  isRefreshing: boolean;
  busy: boolean;
  onDecision: (ticket: Ticket, action: Decision, message?: string, model?: string) => Promise<boolean>;
  onGoToConfiguration: () => void;
  plans?: Plan[];
  planHandlers?: PlanHandlers;
  onNewTicket?: () => void;
}

type TicketFilter = 'all' | 'examiner' | 'revoir';

export function TicketsView({
  tickets,
  sources,
  runs,
  runTicks,
  selectedTicketId,
  fallbackTicketId = null,
  onSelectTicket,
  globalExecutionMode,
  onRefresh,
  isRefreshing,
  busy,
  onDecision,
  onGoToConfiguration,
  plans,
  planHandlers,
  onNewTicket,
}: TicketsViewProps) {
  const [filter, setFilter] = useState<TicketFilter>('all');
  const [activeTab, setActiveTab] = useState<DetailTab>('ticket');

  const counts = useMemo(
    () => ({
      total: tickets.length,
      examiner: tickets.filter((t) => TO_EXAMINE_STATUSES.includes(t.status)).length,
      running: tickets.filter((t) => ACTIVE_STATUSES.includes(t.status)).length,
      revoir: tickets.filter((t) => t.status === 'awaiting_review').length,
    }),
    [tickets]
  );

  const filteredTickets = useMemo(() => {
    if (filter === 'examiner') return tickets.filter((t) => TO_EXAMINE_STATUSES.includes(t.status));
    if (filter === 'revoir') return tickets.filter((t) => t.status === 'awaiting_review');
    return tickets;
  }, [tickets, filter]);

  const selectedTicket =
    tickets.find((t) => t.id === selectedTicketId) ??
    filteredTickets.find((t) => t.id === fallbackTicketId) ??
    filteredTickets[0] ??
    null;
  const opened = Boolean(selectedTicketId && selectedTicket?.id === selectedTicketId);

  return (
    <main className="flex-1 px-page-margin py-gutter-xl flex flex-col gap-gutter-lg">
      <div className={opened ? 'hidden lg:contents' : 'contents'}>
        <PageHeader
          eyebrow="DU TICKET AU CHANGEMENT REVU"
          title="Le prochain changement commence ici."
          subtitle="Examinez vos tickets. Lancez ceux qui sont prêts. Gardez la main sur le résultat."
          onRefresh={onRefresh}
          isRefreshing={isRefreshing}
          actions={
            onNewTicket && (
              <button
                type="button"
                onClick={onNewTicket}
                className="shrink-0 inline-flex items-center justify-center gap-gutter-xs px-gutter-md py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100"
              >
                <Icon name="add" size={16} />
                <span>Nouveau ticket</span>
              </button>
            )
          }
        />

        <IndicatorRow label="Indicateurs de file">
          <Indicator dotClass="bg-status-neutral-fg">{plural(counts.examiner, 'ticket à examiner', 'tickets à examiner')}</Indicator>
          <Indicator dotClass="bg-status-info-fg" pulse={counts.running > 0}>
            {counts.running} en cours
          </Indicator>
          <Indicator dotClass="bg-status-attention-fg">{plural(counts.revoir, 'résultat à revoir', 'résultats à revoir')}</Indicator>
        </IndicatorRow>
      </div>

      <MasterDetail
        label="Espace de revue des tickets"
        showDetail={opened}
        onBack={() => onSelectTicket(null)}
        backLabel="Tous les tickets"
        list={
          <div className={listCardClass}>
            <div className="px-gutter-lg py-gutter-md border-b border-light-outline-variant bg-light-surface-container-low flex items-center justify-between gap-gutter-sm">
              <div role="group" aria-label="Filtrer les tickets" className="flex flex-wrap items-center gap-gutter-xs">
                <FilterButton selected={filter === 'all'} onClick={() => setFilter('all')}>
                  Tous ({counts.total})
                </FilterButton>
                <FilterButton selected={filter === 'examiner'} onClick={() => setFilter('examiner')}>
                  À examiner ({counts.examiner})
                </FilterButton>
                <FilterButton selected={filter === 'revoir'} onClick={() => setFilter('revoir')}>
                  À revoir ({counts.revoir})
                </FilterButton>
              </div>
            </div>

            <div className="divide-y divide-light-outline-variant">
              {filteredTickets.length === 0 ? (
                <div className="p-gutter-xl text-center flex flex-col items-center gap-gutter-xs">
                  <p className="font-title text-title-sm text-light-on-surface">
                    {tickets.length ? 'Aucun ticket dans ce filtre' : 'Votre atelier est prêt'}
                  </p>
                  <p className="font-body text-body-sm text-light-on-surface-variant">
                    {tickets.length
                      ? 'Modifiez le filtre ci-dessus pour consulter les autres tickets.'
                      : 'Ajoutez une source dans Configuration ou lancez le mode démonstration.'}
                  </p>
                  {!tickets.length && (
                    <button
                      type="button"
                      onClick={onGoToConfiguration}
                      className="mt-gutter-sm inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md hover:bg-light-surface-container-low"
                    >
                      Configurer une source
                    </button>
                  )}
                </div>
              ) : (
                filteredTickets.map((ticket) => {
                  const isSelected = selectedTicket?.id === ticket.id;
                  return (
                    <button
                      key={ticket.id}
                      type="button"
                      onClick={() => onSelectTicket(ticket.id)}
                      aria-current={isSelected ? 'true' : undefined}
                      className={`w-full text-left px-gutter-lg py-gutter-md flex flex-col gap-gutter-xs transition-colors duration-100 ${
                        isSelected && opened
                          ? 'bg-light-secondary-container/35 border-l-2 border-light-primary'
                          : isSelected
                            ? 'hover:bg-light-surface-container-low lg:bg-light-secondary-container/35 lg:border-l-2 lg:border-light-primary'
                            : 'hover:bg-light-surface-container-low'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-gutter-sm">
                        <span className="font-mono text-mono-sm text-light-on-surface font-medium">{ticket.issue.identifier}</span>
                        <StatusBadge status={ticket.status} />
                      </div>
                      <p className="font-title text-title-sm text-light-on-surface break-words">{ticket.issue.title}</p>
                      <div className="flex items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
                        <span className="font-mono text-mono-xs">{ticket.source_id}</span>
                        <span>·</span>
                        <span>{ticket.issue.state}</span>
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          </div>
        }
        detail={
          <TicketDetailPanel
            ticket={selectedTicket}
            sourceKind={sources?.find((source) => source.id === selectedTicket?.source_id)?.kind}
            runSummary={selectedTicket?.run_id ? runs[selectedTicket.run_id] : undefined}
            runTick={selectedTicket?.run_id ? runTicks[selectedTicket.run_id] : 0}
            activeTab={activeTab}
            onTabChange={setActiveTab}
            globalExecutionMode={globalExecutionMode}
            variant="tickets"
            busy={busy}
            onDecision={onDecision}
            plans={plans}
            planHandlers={planHandlers}
          />
        }
      />
    </main>
  );
}
