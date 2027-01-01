import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { api } from '../api';
import { Icon } from '../components/Icon';
import { useOpenItem } from '../components/Layout';
import { FilterButton, PageHeader } from '../components/common';
import { SourceBadge } from '../components/SourceBadge';
import { SourceFilter } from '../components/SourceFilter';
import { TicketBadge } from '../components/StatusBadge';
import { MasterDetail, listCardClass } from '../components/MasterDetail';
import { TicketDetailPanel, type Decision } from '../components/TicketDetailPanel';
import type { FactoryState, Plan, Run, Ticket } from '../types/factory';
import type { PlanHandlers } from '../components/plan/PlanDetailPanel';
import { ACTIVE_STATUSES, TO_EXAMINE_STATUSES } from '../utils/formatters';
import { resolveSourceColor } from '../utils/sourceColors';
import { readSourcesFromSearch, syncSourcesToUrl } from '../utils/sourceQueryParams';
import { ticketSourceIds, ticketSources } from '../utils/ticketSources';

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
  workflows?: string[];
  onDecision: (ticket: Ticket, action: Decision, message?: string, model?: string, workflowId?: string) => Promise<boolean>;
  onGoToConfiguration: () => void;
  plans?: Plan[];
  planHandlers?: PlanHandlers;
  onNewTicket?: () => void;
  onAssigned?: (ticket: Ticket) => Promise<void>;
}

type TicketFilter = 'all' | 'examiner' | 'running' | 'revoir';

function matchesStatus(ticket: Ticket, filter: TicketFilter) {
  if (filter === 'examiner') return !ticket.assignment && TO_EXAMINE_STATUSES.includes(ticket.status);
  if (filter === 'running') return ACTIVE_STATUSES.includes(ticket.status);
  if (filter === 'revoir') return ticket.status === 'awaiting_review';
  return true;
}

interface FiltersState {
  selectedSources: string[];
  repository: string;
  status: TicketFilter;
  includeOthers: boolean;
}

const emptyFilters: FiltersState = {
  selectedSources: [],
  repository: '',
  status: 'all',
  includeOthers: false,
};

const selectClass =
  'min-w-0 flex-1 w-full px-gutter-sm py-gutter-xs rounded border border-light-outline-variant bg-light-surface-container-lowest font-body text-body-md';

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
  workflows,
  onDecision,
  onGoToConfiguration,
  plans,
  planHandlers,
  onNewTicket,
  onAssigned,
}: TicketsViewProps) {
  const [filters, setFilters] = useState<FiltersState>(() => ({
    ...emptyFilters,
    selectedSources: typeof window !== 'undefined' ? readSourcesFromSearch(window.location.search) : [],
  }));
  const openItem = useOpenItem(onSelectTicket);
  const { selectedSources, repository, status: filter, includeOthers } = filters;
  const [filtersOpen, setFiltersOpen] = useState(false);
  const secondaryCount = Number(!!repository) + Number(includeOthers);
  const [others, setOthers] = useState<Ticket[]>([]);
  const [boardError, setBoardError] = useState('');

  useEffect(() => {
    const onPopState = () => {
      const fromUrl = readSourcesFromSearch(window.location.search);
      setFilters((prev) =>
        prev.selectedSources.join(',') === fromUrl.join(',')
          ? prev
          : { ...prev, selectedSources: fromUrl }
      );
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  useEffect(() => {
    setBoardError('');
    if (!includeOthers) {
      setOthers([]);
      return;
    }
    let active = true;
    api<Ticket[]>('/board/others').then(
      (items) => {
        if (active) setOthers(items);
      },
      () => {
        if (active) {
          setOthers([]);
          setBoardError('Impossible de charger les autres tickets. Actualisez le tableau.');
        }
      }
    );
    return () => {
      active = false;
    };
  }, [includeOthers, personal]);

  const tickets = useMemo(() => {
    if (!includeOthers) return personal;
    const mine = new Set(personal.map((ticket) => ticket.id));
    return [...personal, ...others.filter((ticket) => !mine.has(ticket.id))];
  }, [includeOthers, personal, others]);


  const catalog = useMemo(() => ticketSources(tickets, sources), [tickets, sources]);
  const scoped = useMemo(
    () => tickets.filter((t) => catalog.matches(t, selectedSources, repository)),
    [tickets, catalog, selectedSources, repository]
  );

  const counts = useMemo(
    () => ({
      total: scoped.length,
      examiner: scoped.filter((t) => matchesStatus(t, 'examiner')).length,
      running: scoped.filter((t) => matchesStatus(t, 'running')).length,
      revoir: scoped.filter((t) => matchesStatus(t, 'revoir')).length,
    }),
    [scoped]
  );

  const sourceFilterOptions = useMemo(() => {
    const statusAndRepoTickets = tickets.filter(
      (ticket) => matchesStatus(ticket, filter) && catalog.matches(ticket, [], repository)
    );
    return catalog.boards.map((board) => ({
      ...board,
      count: statusAndRepoTickets.filter((ticket) => catalog.matches(ticket, [board.id], repository)).length,
    }));
  }, [tickets, catalog, filter, repository]);

  const filteredTickets = scoped.filter((t) => matchesStatus(t, filter));
  const hasActiveFilters = Boolean(
    selectedSources.length > 0 || repository || filter !== 'all' || includeOthers
  );

  function changeFilters(change: Partial<FiltersState>) {
    const next = { ...filters, ...change };
    const current = tickets.find((t) => t.id === selectedTicketId);
    if (
      current &&
      ((!next.includeOthers && current.assignment) ||
        !catalog.matches(current, next.selectedSources, next.repository) ||
        !matchesStatus(current, next.status))
    ) {
      onSelectTicket(null);
    }
    if (change.selectedSources !== undefined) {
      syncSourcesToUrl(next.selectedSources);
    }
    setFilters(next);
  }

  function toggleSource(sourceId: string) {
    const next = selectedSources.includes(sourceId)
      ? selectedSources.filter((id) => id !== sourceId)
      : [...selectedSources, sourceId];
    changeFilters({ selectedSources: next });
  }

  function resetFilters() {
    changeFilters(emptyFilters);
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
    if (previousId.current !== selectedTicketId && selectedTicketId && !opened) {
      syncSourcesToUrl([]);
      setFilters(emptyFilters);
    }
    previousId.current = selectedTicketId;
  }, [selectedTicketId, opened]);

  const selectedSourceColor = selectedTicket
    ? resolveSourceColor(selectedTicket.source_id, catalog.byId)
    : undefined;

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
      </div>

      <MasterDetail
        label="Espace de revue des tickets"
        showDetail={opened}
        onBack={() => onSelectTicket(null)}
        backLabel="Tous les tickets"
        list={
          <div className={`${listCardClass} has-[[role=listbox]]:overflow-visible`}>
            <div className="px-gutter-lg py-gutter-lg border-b border-light-outline-variant bg-light-surface-container-low flex flex-col gap-gutter-md">
              <div className="flex items-start gap-gutter-sm">
                <div className="min-w-0 flex-1">
                  <SourceFilter
                    sources={sourceFilterOptions}
                    selected={selectedSources}
                    onToggle={toggleSource}
                    onClear={() => changeFilters({ selectedSources: [] })}
                  />
                </div>
                <button
                  type="button"
                  aria-expanded={filtersOpen}
                  aria-controls="ticket-filters"
                  onClick={() => setFiltersOpen(open => !open)}
                  className="inline-flex shrink-0 items-center gap-gutter-xs rounded px-gutter-sm py-gutter-xs font-label text-label-md text-light-primary hover:bg-light-surface-container aria-expanded:bg-light-secondary-container"
                >
                  <Icon name="tune" size={16} />
                  Filtres{secondaryCount > 0 && ` (${secondaryCount})`}
                </button>
              </div>
              <div id="ticket-filters" hidden={!filtersOpen} className="space-y-gutter-sm">
                <div className="flex items-center gap-gutter-sm">
                  <select
                    aria-label="Dépôt"
                    className={selectClass}
                    value={repository}
                    onChange={(event) => changeFilters({ repository: event.target.value })}
                  >
                    <option value="">Tous les dépôts</option>
                    {catalog.repositories.map(({ path, label }) => (
                      <option key={path} value={path}>
                        {label}
                      </option>
                    ))}
                  </select>
                </div>
                <label className="flex items-center gap-gutter-sm cursor-pointer font-label text-label-lg">
                  <input
                    type="checkbox"
                    className="accent-light-primary"
                    checked={includeOthers}
                    onChange={(event) => changeFilters({ includeOthers: event.target.checked })}
                  />
                  Inclure les tickets des autres et les tickets non assignés
                </label>
              </div>
              {boardError && <p role="alert" className="text-status-error-fg text-body-sm">{boardError}</p>}
              <div role="group" aria-label="Filtrer les tickets" className="flex flex-wrap items-center gap-gutter-xs">
                <FilterButton selected={filter === 'all'} onClick={() => changeFilters({ status: 'all' })}>
                  Tous ({counts.total})
                </FilterButton>
                <FilterButton selected={filter === 'examiner'} onClick={() => changeFilters({ status: 'examiner' })}>
                  À examiner ({counts.examiner})
                </FilterButton>
                <FilterButton selected={filter === 'running'} onClick={() => changeFilters({ status: 'running' })}>
                  En cours ({counts.running})
                </FilterButton>
                <FilterButton selected={filter === 'revoir'} onClick={() => changeFilters({ status: 'revoir' })}>
                  À revoir ({counts.revoir})
                </FilterButton>
                {hasActiveFilters && (
                  <button
                    type="button"
                    className="ml-auto font-label text-label-md text-light-primary hover:underline"
                    onClick={resetFilters}
                  >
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
                      ? selectedSources.length > 0
                        ? `Aucun ticket ne correspond aux filtres actifs (source${selectedSources.length > 1 ? 's' : ''} : ${selectedSources.join(', ')}).`
                        : 'Modifiez le filtre ci-dessus pour consulter les autres tickets.'
                      : 'Ajoutez une source dans Configuration ou lancez le mode démonstration.'}
                  </p>
                  {tickets.length > 0 && hasActiveFilters ? (
                    <button
                      type="button"
                      onClick={resetFilters}
                      className="mt-gutter-sm inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md hover:bg-light-surface-container-low"
                    >
                      Réinitialiser les filtres
                    </button>
                  ) : (
                    !tickets.length && (
                      <button
                        type="button"
                        onClick={onGoToConfiguration}
                        className="mt-gutter-sm inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md hover:bg-light-surface-container-low"
                      >
                        Configurer une source
                      </button>
                    )
                  )}
                </div>
              ) : (
                filteredTickets.map((ticket) => {
                  const isSelected = selectedTicket?.id === ticket.id;
                  const ids = ticketSourceIds(ticket);
                  const primaryColor = resolveSourceColor(ids[0], catalog.byId);
                  return (
                    <div
                      key={ticket.id}
                      data-ticket-id={ticket.id}
                      data-source-color={primaryColor}
                      style={{ '--source-color': primaryColor } as CSSProperties}
                      className={`ticket-source-accent relative px-gutter-lg py-gutter-lg flex flex-col gap-gutter-xs transition-colors duration-100 ${
                        isSelected && opened
                          ? 'bg-light-secondary-container/35'
                          : isSelected
                            ? 'hover:bg-light-surface-container-low lg:bg-light-secondary-container/35'
                            : 'hover:bg-light-surface-container-low'
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => openItem(ticket.id)}
                        aria-current={isSelected ? 'true' : undefined}
                        className="w-full text-left flex flex-col gap-gutter-xs after:absolute after:inset-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary"
                      >
                        <div className="flex items-center justify-between gap-gutter-sm">
                          <span className="font-mono text-mono-sm text-light-on-surface font-medium">
                            {ticket.issue.identifier}
                          </span>
                          {ticket.run_id && runs[ticket.run_id]?.waiting_status === 'waiting_approval' && <span className="text-status-attention-fg">À valider</span>}
                          <TicketBadge ticket={ticket} />
                        </div>
                        <p className="font-title text-title-sm text-light-on-surface break-words">{ticket.issue.title}</p>
                        <span className="sr-only">
                          {catalog.describe(ticket)} · {ticket.issue.state}
                        </span>
                      </button>
                      <div className="flex flex-wrap items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant [overflow-wrap:anywhere]">
                        {ids.map((srcId) => (
                          <SourceBadge
                            key={srcId}
                            sourceId={srcId}
                            kind={catalog.byId.get(srcId)?.kind}
                            color={resolveSourceColor(srcId, catalog.byId)}
                            tooltip={catalog.describeSource(srcId)}
                            active={selectedSources.includes(srcId)}
                            onClick={() => toggleSource(srcId)}
                            className="relative z-10"
                          />
                        ))}
                        <span>{ticket.issue.state}</span>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        }
        detail={
          <TicketDetailPanel
            key={selectedTicket?.id}
            ticket={selectedTicket}
            assignmentSource={
              selectedSources.length === 1
                ? selectedSources[0]
                : selectedTicket?.source_ids?.length === 1
                  ? selectedTicket.source_id
                  : undefined
            }
            onAssigned={onAssigned}
            sourceKind={selectedTicket ? catalog.byId.get(selectedTicket.source_id)?.kind : undefined}
            sourceColor={selectedSourceColor}
            sourceLabel={selectedTicket ? catalog.describe(selectedTicket) : undefined}
            runSummary={selectedTicket?.run_id ? runs[selectedTicket.run_id] : undefined}
            runTick={selectedTicket?.run_id ? runTicks[selectedTicket.run_id] : 0}
            globalExecutionMode={globalExecutionMode}
            variant="tickets"
            busy={busy}
            workflows={workflows}
            defaultWorkflow={sources?.find(s => s.id === selectedTicket?.source_id)?.default_workflow}
            onDecision={onDecision}
            plans={plans}
            planHandlers={planHandlers}
          />
        }
      />
    </main>
  );
}
