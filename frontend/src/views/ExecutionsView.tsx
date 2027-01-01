import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { FilterButton, PageHeader } from '../components/common';
import { SourceBadge } from '../components/SourceBadge';
import { StatusBadge } from '../components/StatusBadge';
import { MasterDetail, listCardClass } from '../components/MasterDetail';
import { useOpenItem } from '../components/Layout';
import { TicketDetailPanel, type Decision } from '../components/TicketDetailPanel';
import type { FactoryState, Run, Ticket } from '../types/factory';
import { ACTIVE_STATUSES, formatDuration, modeLabel, runDurationSec } from '../utils/formatters';
import { buildSourcesById, resolveSourceColor } from '../utils/sourceColors';

interface ExecutionsViewProps {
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
}

type RunFilter = 'all' | 'running' | 'revoir' | 'validated' | 'failed';

export function ExecutionsView({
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
  workflows,
  onDecision,
}: ExecutionsViewProps) {
  const [filter, setFilter] = useState<RunFilter>('all');
  const openItem = useOpenItem(onSelectTicket);

  const sourcesById = useMemo(() => buildSourcesById(sources), [sources]);
  const withRun = useMemo(() => tickets.filter((t) => t.run_id), [tickets]);

  const groups = useMemo(() => ({
    all: withRun,
    running: withRun.filter(ticket => ACTIVE_STATUSES.includes(ticket.status)),
    revoir: withRun.filter(ticket => ticket.status === 'awaiting_review'),
    validated: withRun.filter(ticket => ticket.status === 'reviewed'),
    failed: withRun.filter(ticket => ticket.status === 'failed' || ticket.status === 'interrupted'),
  }), [withRun]);
  const filteredRuns = groups[filter];
  const running = groups.running.length;

  function changeFilter(next: RunFilter) {
    setFilter(next);
    if (selectedTicketId && !groups[next].some(ticket => ticket.id === selectedTicketId)) {
      onSelectTicket(null);
    }
  }

  const selectedRun =
    filteredRuns.find((t) => t.id === selectedTicketId) ??
    filteredRuns.find((t) => t.id === fallbackTicketId) ??
    filteredRuns[0] ??
    null;
  const opened = Boolean(selectedTicketId && selectedRun?.id === selectedTicketId);

  // Only an incoming route (e.g. browser Back) can override the user's filter.
  const previousId = useRef(selectedTicketId);
  useEffect(() => {
    if (previousId.current !== selectedTicketId && selectedTicketId && !opened) {
      setFilter('all');
    }
    previousId.current = selectedTicketId;
  }, [selectedTicketId, opened]);

  // Durations of active runs tick every second.
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [running]);

  return (
    <main className="flex-1 px-page-margin py-gutter-xl flex flex-col gap-gutter-lg">
      <div className={opened ? 'hidden md:contents' : 'contents'}>
        <PageHeader
          title="Exécutions"
          onRefresh={onRefresh}
          isRefreshing={isRefreshing}
        />
      </div>

      <MasterDetail
        label="Suivi des exécutions"
        showDetail={opened}
        onBack={() => onSelectTicket(null)}
        backLabel="Toutes les exécutions"
        list={
          <div className={listCardClass}>
            <div className="px-gutter-lg py-gutter-lg border-b border-light-outline-variant bg-light-surface-container-low flex items-center justify-between gap-gutter-sm">
              <div role="group" aria-label="Filtrer les exécutions" className="flex flex-wrap items-center gap-gutter-xs">
                <FilterButton selected={filter === 'all'} onClick={() => changeFilter('all')}>
                  Toutes ({withRun.length})
                </FilterButton>
                <FilterButton selected={filter === 'running'} onClick={() => changeFilter('running')}>
                  En cours ({running})
                </FilterButton>
                <FilterButton selected={filter === 'revoir'} onClick={() => changeFilter('revoir')}>
                  À revoir ({groups.revoir.length})
                </FilterButton>
                <FilterButton selected={filter === 'validated'} onClick={() => changeFilter('validated')}>
                  Validées ({groups.validated.length})
                </FilterButton>
                <FilterButton selected={filter === 'failed'} onClick={() => changeFilter('failed')}>
                  Échecs ({groups.failed.length})
                </FilterButton>
              </div>
            </div>

            <div className="divide-y divide-light-outline-variant">
              {filteredRuns.length === 0 ? (
                <div className="p-gutter-xl text-center flex flex-col gap-gutter-xs">
                  <p className="font-title text-title-sm text-light-on-surface">Aucune exécution dans ce filtre</p>
                  <p className="font-body text-body-sm text-light-on-surface-variant">
                    Modifiez le filtre ou lancez un ticket depuis Mes tickets.
                  </p>
                </div>
              ) : (
                filteredRuns.map((ticket) => {
                  const run = runs[ticket.run_id!];
                  const isSelected = selectedRun?.id === ticket.id;
                  const sourceColor = resolveSourceColor(ticket.source_id, sourcesById);
                  return (
                    <button
                      key={ticket.id}
                      type="button"
                      onClick={() => openItem(ticket.id)}
                      aria-current={isSelected ? 'true' : undefined}
                      style={{ '--source-color': sourceColor } as CSSProperties}
                      className={`ticket-source-accent w-full text-left px-gutter-lg py-gutter-lg flex flex-col gap-gutter-xs transition-colors duration-100 ${
                        isSelected && opened
                          ? 'bg-light-secondary-container/35'
                          : isSelected
                            ? 'hover:bg-light-surface-container-low lg:bg-light-secondary-container/35'
                            : 'hover:bg-light-surface-container-low'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-gutter-sm">
                        <span className="font-mono text-mono-sm text-light-on-surface font-medium">{ticket.issue.identifier}</span>
                        {run?.waiting_status === 'waiting_approval' && <span className="text-status-attention-fg">À valider</span>}
                        <StatusBadge status={ticket.status} />
                      </div>
                      <p className="font-title text-title-sm text-light-on-surface break-words">{ticket.issue.title}</p>
                      <div className="flex items-center justify-between gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
                        <span className="flex flex-wrap items-center gap-gutter-xs">
                          <SourceBadge
                            sourceId={ticket.source_id}
                            kind={sourcesById.get(ticket.source_id)?.kind}
                            color={sourceColor}
                          />
                          {run && <> · {modeLabel(run.execution_mode || 'podman')}</>}
                        </span>
                        {run?.started_at && (
                          <span className="font-mono text-mono-xs tabular-nums">{formatDuration(runDurationSec(run, now))}</span>
                        )}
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
            key={selectedRun?.id}
            ticket={selectedRun}
            sourceKind={selectedRun ? sourcesById.get(selectedRun.source_id)?.kind : undefined}
            sourceColor={selectedRun ? resolveSourceColor(selectedRun.source_id, sourcesById) : undefined}
            runSummary={selectedRun?.run_id ? runs[selectedRun.run_id] : undefined}
            runTick={selectedRun?.run_id ? runTicks[selectedRun.run_id] : 0}
            globalExecutionMode={globalExecutionMode}
            variant="executions"
            busy={busy}
            workflows={workflows}
            defaultWorkflow={sources?.find(s => s.id === selectedRun?.source_id)?.default_workflow}
            onDecision={onDecision}
          />
        }
      />
    </main>
  );
}
