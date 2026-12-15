import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type FeedEvent } from './api';
import { CreateTicketForm, creatableSources } from './components/CreateTicketForm';
import { Icon } from './components/Icon';
import { Sidebar } from './components/Sidebar';
import { StatusBanner } from './components/StatusBanner';
import type { Decision } from './components/TicketDetailPanel';
import type { AppRoute, CreatedTicket, FactoryState, Run, Ticket } from './types/factory';
import { ACTIVE_STATUSES } from './utils/formatters';
import { ConfigurationView } from './views/ConfigurationView';
import { ExecutionsView } from './views/ExecutionsView';
import { TicketsView } from './views/TicketsView';

const TITLES: Record<AppRoute, string> = {
  tickets: 'Mes tickets — Dark Factory',
  executions: 'Exécutions — Dark Factory',
  configuration: 'Configuration — Dark Factory',
};

const DECISION_DONE: Record<Decision, string> = {
  approve: 'Exécution lancée',
  resume: 'Reprise de l’exécution demandée',
  correct: 'Correction envoyée à l’agent',
  ignore: 'Ticket ignoré',
  review: 'Résultat validé localement',
  cancel: 'Exécution annulée',
};

/** Feed events are batched: one reload per burst, however fast the agent streams. */
const FEED_FLUSH_MS = 500;

export default function App() {
  const [activeRoute, setActiveRoute] = useState<AppRoute>('tickets');
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [runs, setRuns] = useState<Record<string, Run>>({});
  const [state, setState] = useState<FactoryState | null>(null);
  const [runTicks, setRunTicks] = useState<Record<string, number>>({});
  const [selectedTicketId, setSelectedTicketId] = useState<string | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [creatingTicket, setCreatingTicket] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [toastMessage, setToastMessage] = useState<string | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const showToast = useCallback((message: string) => {
    setToastMessage(message);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToastMessage(null), 3200);
  }, []);

  const load = useCallback(async () => {
    try {
      const [issues, snapshot, runList] = await Promise.all([
        api<Ticket[]>('/issues'),
        api<FactoryState>('/state'),
        api<Run[]>('/runs'),
      ]);
      setTickets(issues);
      setState(snapshot);
      // Events are loaded per run by the detail panel; the list only needs the summary.
      setRuns(Object.fromEntries(runList.map(({ events: _events, ...run }) => [run.id, run as Run])));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void load();
    const source = new EventSource('/api/v1/events');
    let timer: number | null = null;
    let reload = false;
    const touched = new Set<string>();
    const flush = () => {
      timer = null;
      if (reload) void load();
      if (touched.size) {
        const ids = [...touched];
        setRunTicks((prev) => {
          const next = { ...prev };
          for (const id of ids) next[id] = (next[id] || 0) + 1;
          return next;
        });
      }
      reload = false;
      touched.clear();
    };
    source.onmessage = (message) => {
      let event: FeedEvent | null = null;
      try {
        event = JSON.parse(message.data);
      } catch {
        /* heartbeat or malformed entry */
      }
      if (event?.run_id) touched.add(event.run_id);
      // Streamed agent output only changes the run's activity, not the lists.
      if (event?.event !== 'agent_update') reload = true;
      if (timer === null) timer = window.setTimeout(flush, FEED_FLUSH_MS);
    };
    return () => {
      source.close();
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [load]);

  useEffect(() => {
    document.title = TITLES[activeRoute];
  }, [activeRoute]);

  const handleRefresh = useCallback(async () => {
    setIsRefreshing(true);
    try {
      await api('/refresh', 'POST');
      await load();
      showToast('Actualisation des boards demandée');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setIsRefreshing(false);
    }
  }, [load, showToast]);

  const handleDecision = useCallback(
    async (ticket: Ticket, action: Decision, message = '', model?: string) => {
      setBusy(true);
      setError('');
      try {
        await api(`/issues/${encodeURIComponent(ticket.id)}/decision`, 'POST', { action, message, model });
        await load();
        if (['approve', 'resume', 'correct'].includes(action)) setSelectedRunId(ticket.id);
        showToast(`${ticket.issue.identifier} : ${DECISION_DONE[action]}`);
        return true;
      } catch (e) {
        setError(`${ticket.issue.identifier} : ${e instanceof Error ? e.message : String(e)}`);
        return false;
      } finally {
        setBusy(false);
      }
    },
    [load, showToast]
  );

  const handleTicketCreated = useCallback(
    async ({ ticket, run, warning }: CreatedTicket) => {
      setCreatingTicket(false);
      await load();
      setSelectedTicketId(ticket.id);
      if (run) setSelectedRunId(ticket.id);
      showToast(`${ticket.issue.identifier} : ${run ? 'ticket créé et lancé' : 'ticket créé'}`);
      // Created, but not launchable yet: say why rather than letting it look ready.
      setError(warning ? `${ticket.issue.identifier} : créé, mais pas encore lançable. ${warning}` : '');
    },
    [load, showToast]
  );

  const runningCount = tickets.filter((t) => ACTIVE_STATUSES.includes(t.status)).length;
  const globalExecutionMode = state?.execution_mode || 'local';
  const listProps = {
    tickets,
    runs,
    runTicks,
    globalExecutionMode,
    onRefresh: handleRefresh,
    isRefreshing,
    busy,
    onDecision: handleDecision,
  };

  return (
    <div className="min-h-screen flex bg-light-surface text-light-on-surface">
      <Sidebar
        activeRoute={activeRoute}
        onNavigate={setActiveRoute}
        ticketCount={tickets.length}
        runningCount={runningCount}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
        demo={Boolean(state?.demo)}
      />

      <div className="flex-1 min-w-0 flex flex-col">
        <StatusBanner
          state={state}
          onOpenMobileMenu={() => setMobileMenuOpen(true)}
          onGoToConfiguration={() => setActiveRoute('configuration')}
        />

        {error && (
          <div
            role="alert"
            className="mx-page-margin mt-gutter-lg px-gutter-md py-gutter-sm rounded bg-status-error-bg text-status-error-fg font-body text-body-sm flex items-center justify-between gap-gutter-md"
          >
            <span className="break-words min-w-0">{error}</span>
            <button type="button" onClick={() => setError('')} aria-label="Fermer l'erreur" className="p-1 rounded hover:opacity-80">
              <Icon name="close" size={16} />
            </button>
          </div>
        )}

        {activeRoute === 'tickets' && (
          <TicketsView
            {...listProps}
            selectedTicketId={selectedTicketId}
            onSelectTicket={setSelectedTicketId}
            onGoToConfiguration={() => setActiveRoute('configuration')}
            onNewTicket={() => setCreatingTicket(true)}
          />
        )}

        {activeRoute === 'executions' && (
          <ExecutionsView {...listProps} selectedTicketId={selectedRunId} onSelectTicket={setSelectedRunId} />
        )}

        {activeRoute === 'configuration' && (
          <ConfigurationView state={state} tickets={tickets} onSaved={load} onRefresh={handleRefresh} isRefreshing={isRefreshing} />
        )}
      </div>

      {creatingTicket && (
        <CreateTicketForm
          sources={creatableSources(state)}
          onCreated={handleTicketCreated}
          onClose={() => setCreatingTicket(false)}
        />
      )}

      {toastMessage && (
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-4 right-4 z-50 px-gutter-lg py-gutter-sm rounded bg-light-inverse-surface text-light-inverse-on-surface font-label text-label-md border border-light-outline-variant shadow-sm flex items-center gap-gutter-sm"
        >
          <Icon name="check_circle" size={16} className="text-light-inverse-primary" />
          <span>{toastMessage}</span>
        </div>
      )}
    </div>
  );
}
