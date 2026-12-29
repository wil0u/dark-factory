import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, type FeedEvent } from './api';
import { CreateTicketForm, creatableSources } from './components/CreateTicketForm';
import { Icon } from './components/Icon';
import { LayoutProvider } from './components/Layout';
import { MobileNav, Sidebar } from './components/Sidebar';
import { StatusBanner } from './components/StatusBanner';
import type { PlanHandlers } from './components/plan/PlanDetailPanel';
import type { Decision } from './components/TicketDetailPanel';
import { navigate, useRoute } from './router';
import type { AppRoute, CreatedTicket, FactoryState, Plan, Run, Ticket } from './types/factory';
import { ACTIVE_STATUSES } from './utils/formatters';
import { ConfigurationView } from './views/configuration/ConfigurationView';
import { ExecutionsView } from './views/ExecutionsView';
import { PlansView } from './views/PlansView';
import { TicketsView } from './views/TicketsView';

const TITLES: Record<AppRoute, string> = {
  tickets: 'Mes tickets — Dark Factory',
  plans: 'Plans — Dark Factory',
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
  const route = useRoute();
  const activeRoute = route.view;
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [runs, setRuns] = useState<Record<string, Run>>({});
  const [plans, setPlans] = useState<Plan[]>([]);
  const [state, setState] = useState<FactoryState | null>(null);
  const [runTicks, setRunTicks] = useState<Record<string, number>>({});
  // The last launched ticket is the default selection in Exécutions.
  const [lastLaunchedId, setLastLaunchedId] = useState<string | null>(null);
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
      const [issues, snapshot, runList, planList] = await Promise.all([
        api<Ticket[]>('/issues'),
        api<FactoryState>('/state'),
        api<Run[]>('/runs'),
        api<Plan[]>('/plans'),
      ]);
      setTickets(issues);
      setPlans(planList);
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
      if (event?.plan_id) touched.add(event.plan_id);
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
    async (ticket: Ticket, action: Decision, message = '', model?: string, workflowId?: string, planId?: string) => {
      setBusy(true);
      setError('');
      try {
        await api(`/issues/${encodeURIComponent(ticket.id)}/decision`, 'POST', {
          action,
          message,
          model,
          workflow_id: workflowId,
          plan_id: planId ?? null,
        });
        await load();
        if (['approve', 'resume', 'correct'].includes(action)) setLastLaunchedId(ticket.id);
        showToast(`${ticket.issue.identifier} : ${planId ? 'Implémentation lancée avec le plan' : DECISION_DONE[action]}`);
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

  /** One plan call: reload, confirm, or show the backend's refusal. */
  const planCall = useCallback(
    async (label: string, path: string, method: string, body: unknown, done: string): Promise<Plan | null> => {
      setBusy(true);
      setError('');
      try {
        const plan = await api<Plan>(path, method, body);
        await load();
        showToast(`${label} : ${done}`);
        return plan;
      } catch (e) {
        setError(`${label} : ${e instanceof Error ? e.message : String(e)}`);
        return null;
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
      navigate({ view: 'tickets', param: ticket.id });
      if (run) setLastLaunchedId(ticket.id);
      showToast(`${ticket.issue.identifier} : ${run ? 'ticket créé et lancé' : 'ticket créé'}`);
      // Created, but not launchable yet: say why rather than letting it look ready.
      setError(warning ? `${ticket.issue.identifier} : créé, mais pas encore lançable. ${warning}` : '');
    },
    [load, showToast]
  );

  const planHandlers: PlanHandlers = useMemo(() => {
    const at = (plan: Plan, action = '') => `/plans/${encodeURIComponent(plan.id)}${action}`;
    return {
      generate: async (ticket, model) => {
        const plan = await planCall(
          ticket.issue.identifier,
          `/issues/${encodeURIComponent(ticket.id)}/plans`,
          'POST',
          model ? { model } : undefined,
          'génération du plan lancée'
        );
        if (plan) navigate({ view: 'plans', param: plan.id });
      },
      edit: async (plan, content) => Boolean(await planCall(plan.identifier, at(plan), 'PUT', { content }, 'nouvelle version enregistrée')),
      revise: async (plan, comment, model) =>
        Boolean(await planCall(plan.identifier, at(plan, '/revise'), 'POST', model ? { comment, model } : { comment }, 'révision demandée à l’agent')),
      validate: async (plan) => Boolean(await planCall(plan.identifier, at(plan, '/validate'), 'POST', undefined, 'plan validé')),
      cancel: async (plan) => Boolean(await planCall(plan.identifier, at(plan, '/cancel'), 'POST', undefined, 'génération arrêtée')),
      publish: async (plan) => Boolean(await planCall(plan.identifier, at(plan, '/publish'), 'POST', undefined, 'plan publié sur le ticket')),
      workflows: state?.workflows,
      implement: (ticket, plan, model, workflow) => handleDecision(ticket, 'approve', '', model || undefined, workflow, plan.id),
      open: (planId) => navigate({ view: 'plans', param: planId }),
    };
  }, [planCall, handleDecision, state?.workflows]);
  const runningCount = tickets.filter((t) => ACTIVE_STATUSES.includes(t.status)).length;
  const globalExecutionMode = state?.execution_mode || 'local';
  const listProps = {
    tickets,
    sources: state?.sources,
    workflows: state?.workflows,
    runs,
    runTicks,
    globalExecutionMode,
    onRefresh: handleRefresh,
    isRefreshing,
    busy,
    onDecision: handleDecision,
  };

  const goTo = (view: AppRoute) => navigate({ view });
  const select = (view: AppRoute) => (id: string | null) => navigate({ view, param: id ?? undefined });

  const shell = (
    <div className="app-shell min-h-screen flex bg-light-surface text-light-on-surface">
      <Sidebar
        activeRoute={activeRoute}
        onNavigate={goTo}
        ticketCount={tickets.length}
        planCount={plans.filter((p) => p.status === 'draft').length}
        runningCount={runningCount}
        demo={Boolean(state?.demo)}
      />

      <div className="flex-1 min-w-0 flex flex-col pb-16 md:pb-0">
        <StatusBanner state={state} onGoToConfiguration={() => goTo('configuration')} />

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
            selectedTicketId={route.param}
            onSelectTicket={select('tickets')}
            onGoToConfiguration={() => goTo('configuration')}
            onNewTicket={() => setCreatingTicket(true)}
            onAssigned={async (ticket) => {
              await load();
              showToast(`${ticket.issue.identifier} vous a été attribué`);
            }}
            plans={plans}
            planHandlers={planHandlers}
          />
        )}

        {activeRoute === 'plans' && (
          <PlansView
            plans={plans}
            tickets={tickets}
            selectedPlanId={route.param}
            onSelectPlan={select('plans')}
            onOpenTicket={(issueId) => navigate({ view: 'tickets', param: issueId })}
            onGoToTickets={() => goTo('tickets')}
            onRefresh={handleRefresh}
            isRefreshing={isRefreshing}
            busy={busy}
            handlers={planHandlers}
            ticks={runTicks}
          />
        )}

        {activeRoute === 'executions' && (
          <ExecutionsView
            {...listProps}
            selectedTicketId={route.param}
            fallbackTicketId={lastLaunchedId}
            onSelectTicket={select('executions')}
          />
        )}

        {activeRoute === 'configuration' && (
          <ConfigurationView
            section={route.param}
            onSectionChange={(section) => navigate({ view: 'configuration', param: section }, { replace: true })}
            state={state}
            tickets={tickets}
            onSaved={load}
            onRefresh={handleRefresh}
            isRefreshing={isRefreshing}
          />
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
          className="fixed bottom-20 md:bottom-4 right-4 left-4 md:left-auto z-50 px-gutter-lg py-gutter-sm rounded bg-light-inverse-surface text-light-inverse-on-surface font-label text-label-md border border-light-outline-variant shadow-sm flex items-center gap-gutter-sm"
        >
          <Icon name="check_circle" size={16} className="text-light-inverse-primary" />
          <span>{toastMessage}</span>
        </div>
      )}

      <MobileNav activeRoute={activeRoute} onNavigate={goTo} runningCount={runningCount} />
    </div>
  );
  return <LayoutProvider view={activeRoute} saved={state?.layout} onError={setError}>{shell}</LayoutProvider>;
}
