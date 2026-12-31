import { useEffect, useMemo, useState, type CSSProperties } from 'react';
import { FilterButton, Indicator, IndicatorRow, PageHeader, plural } from '../components/common';
import { SourceBadge } from '../components/SourceBadge';
import { StatusBadge } from '../components/StatusBadge';
import { MasterDetail, listCardClass } from '../components/MasterDetail';
import { useOpenItem } from '../components/Layout';
import { TicketDetailPanel, type Decision } from '../components/TicketDetailPanel';
import type { DetailTab, FactoryState, Run, Ticket } from '../types/factory';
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

type RunFilter = 'all' | 'running' | 'revoir';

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
  const [activeTab, setActiveTab] = useState<DetailTab>('activite');
  const sourcesById = useMemo(() => buildSourcesById(sources), [sources]);
  const withRun = useMemo(() => tickets.filter((t) => t.run_id), [tickets]);

  const counts = useMemo(
    () => ({
      total: withRun.length,
      running: withRun.filter((t) => ACTIVE_STATUSES.includes(t.status)).length,
      revoir: withRun.filter((t) => t.status === 'awaiting_review').length,
      validated: withRun.filter((t) => t.status === 'reviewed').length,
      failed: withRun.filter((t) => t.status === 'failed' || t.status === 'interrupted').length,
    }),
    [withRun]
  );

  const filteredRuns = useMemo(() => {
    if (filter === 'running') return withRun.filter((t) => ACTIVE_STATUSES.includes(t.status));
    if (filter === 'revoir') return withRun.filter((t) => t.status === 'awaiting_review');
    return withRun;
  }, [withRun, filter]);

  const selectedRun =
    withRun.find((t) => t.id === selectedTicketId) ??
    filteredRuns.find((t) => t.id === fallbackTicketId) ??
    filteredRuns[0] ??
    null;
  const opened = Boolean(selectedTicketId && selectedRun?.id === selectedTicketId);

  // Durations of active runs tick every second.
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!counts.running) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [counts.running]);

  return (
    <main className="flex-1 px-page-margin py-gutter-xl flex flex-col gap-gutter-lg">
      <div className={opened ? 'hidden md:contents' : 'contents'}>
        <PageHeader
          title="Exécutions"
          onRefresh={onRefresh}
          isRefreshing={isRefreshing}
        />

        <IndicatorRow label="Indicateurs des exécutions">
          <Indicator dotClass="bg-status-info-fg" pulse={counts.running > 0}>
            {counts.running} en cours
          </Indicator>
          <Indicator dotClass="bg-status-attention-fg">{plural(counts.revoir, 'résultat à revoir', 'résultats à revoir')}</Indicator>
          <Indicator dotClass="bg-status-success-fg">{plural(counts.validated, 'validé localement', 'validés localement')}</Indicator>
          <Indicator dotClass="bg-status-error-fg">{plural(counts.failed, 'échec', 'échecs')}</Indicator>
        </IndicatorRow>
      </div>

      <MasterDetail
        label="Suivi des exécutions"
        showDetail={opened}
        onBack={() => onSelectTicket(null)}
        backLabel="Toutes les exécutions"
        list={
          <div className={listCardClass}>
            <div className="px-gutter-lg py-gutter-md border-b border-light-outline-variant bg-light-surface-container-low flex items-center justify-between gap-gutter-sm">
              <div role="group" aria-label="Filtrer les exécutions" className="flex flex-wrap items-center gap-gutter-xs">
                <FilterButton selected={filter === 'all'} onClick={() => setFilter('all')}>
                  Tous ({counts.total})
                </FilterButton>
                <FilterButton selected={filter === 'running'} onClick={() => setFilter('running')}>
                  En cours ({counts.running})
                </FilterButton>
                <FilterButton selected={filter === 'revoir'} onClick={() => setFilter('revoir')}>
                  À revoir ({counts.revoir})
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
                      className={`ticket-source-accent w-full text-left px-gutter-lg py-gutter-md flex flex-col gap-gutter-xs transition-colors duration-100 ${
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
            ticket={selectedRun}
            sourceKind={selectedRun ? sourcesById.get(selectedRun.source_id)?.kind : undefined}
            sourceColor={selectedRun ? resolveSourceColor(selectedRun.source_id, sourcesById) : undefined}
            runSummary={selectedRun?.run_id ? runs[selectedRun.run_id] : undefined}
            runTick={selectedRun?.run_id ? runTicks[selectedRun.run_id] : 0}
            activeTab={activeTab}
            onTabChange={setActiveTab}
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
