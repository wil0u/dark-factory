import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import { Icon } from '../components/Icon';
import { useOpenItem } from '../components/Layout';
import { FilterButton, Indicator, IndicatorRow, PageHeader, plural } from '../components/common';
import { TicketBadge } from '../components/StatusBadge';
import { MasterDetail, listCardClass } from '../components/MasterDetail';
import { TicketDetailPanel, type Decision } from '../components/TicketDetailPanel';
import type { DetailTab, FactoryState, Plan, Run, Ticket } from '../types/factory';
import type { PlanHandlers } from '../components/plan/PlanDetailPanel';
import { ACTIVE_STATUSES, TO_EXAMINE_STATUSES } from '../utils/formatters';
import { ticketSources } from '../utils/ticketSources';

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
  onAssigned?: (ticket: Ticket) => Promise<void>;
}

type TicketFilter = 'all' | 'examiner' | 'revoir';

function matchesStatus(ticket: Ticket, filter: TicketFilter) {
  if (filter === 'examiner') return !ticket.assignment && TO_EXAMINE_STATUSES.includes(ticket.status);
  if (filter === 'revoir') return ticket.status === 'awaiting_review';
  return true;
}

const initialFilters = { board: '', repository: '', status: 'all' as TicketFilter, includeOthers: false };
const selectClass = 'min-w-0 flex-1 w-full px-gutter-sm py-gutter-xs rounded border border-light-outline-variant bg-light-surface-container-lowest font-body text-body-md';

export function TicketsView({
  tickets: personal,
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
  onAssigned,
}: TicketsViewProps) {
  const [filters, setFilters] = useState(initialFilters);
  const openItem = useOpenItem(onSelectTicket);
  const { board, repository, status: filter, includeOthers } = filters;
  const [others, setOthers] = useState<Ticket[]>([]);
  const [boardError, setBoardError] = useState('');
  useEffect(() => {
    setBoardError('');
    if (!includeOthers) {
      setOthers([]);
      return;
    }
    let active = true;
    api<Ticket[]>('/board/others').then(
      (items) => { if (active) setOthers(items); },
      () => {
        if (active) {
          setOthers([]);
          setBoardError('Impossible de charger les autres tickets. Actualisez le tableau.');
        }
      }
    );
    return () => { active = false; };
  }, [includeOthers, personal]);
  const tickets = useMemo(() => {
    if (!includeOthers) return personal;
    const mine = new Set(personal.map((ticket) => ticket.id));
    return [...personal, ...others.filter((ticket) => !mine.has(ticket.id))];
  }, [includeOthers, personal, others]);
  const [activeTab, setActiveTab] = useState<DetailTab>('ticket');
  const catalog = useMemo(() => ticketSources(tickets, sources), [tickets, sources]);
  const scoped = useMemo(() => tickets.filter((t) => catalog.matches(t, board, repository)), [tickets, catalog, board, repository]);

  const counts = useMemo(
    () => ({
      total: scoped.length,
      examiner: scoped.filter((t) => matchesStatus(t, 'examiner')).length,
      running: scoped.filter((t) => ACTIVE_STATUSES.includes(t.status)).length,
      revoir: scoped.filter((t) => matchesStatus(t, 'revoir')).length,
    }),
    [scoped]
  );

  const filteredTickets = scoped.filter((t) => matchesStatus(t, filter));
  function changeFilters(change: Partial<typeof filters>) {
    const next = { ...filters, ...change };
    const current = tickets.find((t) => t.id === selectedTicketId);
    if (current && ((!next.includeOthers && current.assignment) ||
        !catalog.matches(current, next.board, next.repository) || !matchesStatus(current, next.status))) {
      onSelectTicket(null);
    }
    setFilters(next);
  }

  const selectedTicket =
    filteredTickets.find((t) => t.id === selectedTicketId) ??
    filteredTickets.find((t) => t.id === fallbackTicketId) ??
    filteredTickets[0] ??
    null;
  const opened = Boolean(selectedTicketId && selectedTicket?.id === selectedTicketId);
  // A new route (e.g. after creating a ticket) may point outside the current filters.
  const previousId = useRef(selectedTicketId);
  useEffect(() => {
    if (previousId.current !== selectedTicketId && selectedTicketId && !opened) setFilters(initialFilters);
    previousId.current = selectedTicketId;
  }, [selectedTicketId, opened]);

  return (
    <main className="flex-1 px-page-margin py-gutter-xl flex flex-col gap-gutter-lg">
      <div className={opened ? 'hidden md:contents' : 'contents'}>
        <PageHeader
          title={includeOthers ? 'Tickets du tableau' : 'Mes tickets'}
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
            <div className="px-gutter-lg py-gutter-md border-b border-light-outline-variant bg-light-surface-container-low flex flex-col gap-gutter-sm">
              <div className="flex items-center gap-gutter-sm">
                <select aria-label="Source" className={selectClass} value={board} onChange={(event) => changeFilters({ board: event.target.value })}>
                  <option value="">Toutes les sources</option>
                  {catalog.boards.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
                </select>
                <select aria-label="Dépôt" className={selectClass} value={repository} onChange={(event) => changeFilters({ repository: event.target.value })}>
                  <option value="">Tous les dépôts</option>
                  {catalog.repositories.map(({ path, label }) => <option key={path} value={path}>{label}</option>)}
                </select>
              </div>
              <label className="flex items-center gap-gutter-sm cursor-pointer font-label text-label-lg">
                <input type="checkbox" className="accent-light-primary" checked={includeOthers}
                  onChange={(event) => changeFilters({ includeOthers: event.target.checked })} />
                Inclure les tickets des autres et les tickets non assignés
              </label>
              {boardError && <p role="alert" className="text-status-error-fg text-body-sm">{boardError}</p>}
              <div role="group" aria-label="Filtrer les tickets" className="flex flex-wrap items-center gap-gutter-xs">
                <FilterButton selected={filter === 'all'} onClick={() => changeFilters({ status: 'all' })}>
                  Tous ({counts.total})
                </FilterButton>
                <FilterButton selected={filter === 'examiner'} onClick={() => changeFilters({ status: 'examiner' })}>
                  À examiner ({counts.examiner})
                </FilterButton>
                <FilterButton selected={filter === 'revoir'} onClick={() => changeFilters({ status: 'revoir' })}>
                  À revoir ({counts.revoir})
                </FilterButton>
                {(board || repository || filter !== 'all' || includeOthers) && (
                  <button type="button" className="ml-auto font-label text-label-md text-light-primary hover:underline" onClick={() => changeFilters(initialFilters)}>
                    Réinitialiser
                  </button>
                )}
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
                      onClick={() => openItem(ticket.id)}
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
                        <TicketBadge ticket={ticket} />
                      </div>
                      <p className="font-title text-title-sm text-light-on-surface break-words">{ticket.issue.title}</p>
                      <div className="font-body text-body-sm text-light-on-surface-variant [overflow-wrap:anywhere]">
                        {catalog.describe(ticket)} · {ticket.issue.state}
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
            assignmentSource={board || (selectedTicket?.source_ids?.length === 1 ? selectedTicket.source_id : undefined)}
            onAssigned={onAssigned}
            sourceKind={sources?.find((source) => source.id === selectedTicket?.source_id)?.kind}
            sourceLabel={selectedTicket ? catalog.describe(selectedTicket) : undefined}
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
