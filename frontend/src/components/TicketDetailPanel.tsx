import { useState } from 'react';
import type { DetailTab, Plan, Run, Ticket } from '../types/factory';
import { ACTIVE_STATUSES, formatDuration, modeLabel, runDurationSec } from '../utils/formatters';
import { Icon } from './Icon';
import type { PlanHandlers } from './plan/PlanDetailPanel';
import { SourceBadge } from './SourceBadge';
import { TicketBadge } from './StatusBadge';
import { AssignmentActions } from './ticket/AssignmentActions';
import { DecisionActions, type Decision } from './ticket/DecisionActions';
import { ExternalLink } from './ticket/links';
import { PendingApproval, WorkflowSteps } from './ticket/WorkflowSteps';
import { ActivityTab, DiffTab, ResultTab, TicketTab } from './ticket/tabs';
import { TicketPlanRow } from './ticket/TicketPlanRow';
import { useNow, useRunDetail } from './ticket/useRunDetail';
import { WorktreeActions } from './ticket/WorktreeActions';
import { ResumeSessions } from './ticket/ResumeSessions';

export type { Decision };

interface TicketDetailPanelProps {
  ticket: Ticket | null;
  sourceKind?: string | null;
  sourceColor?: string;
  sourceLabel?: string;
  assignmentSource?: string;
  onAssigned?: (ticket: Ticket) => Promise<void>;
  /** The ticket's run as listed by /runs; the panel loads its details and events itself. */
  runSummary?: Run;
  /** Bumped when the backend reports activity for this run. */
  runTick?: number;
  globalExecutionMode: string;
  variant: 'tickets' | 'executions';
  busy: boolean;
  /** `model` is omitted to let the backend pick the default. */
  defaultWorkflow?: string | null;
  workflows?: string[];
  onDecision: (ticket: Ticket, action: Decision, message?: string, model?: string, workflowId?: string) => Promise<boolean>;
  /** Plans of every ticket, with their actions: shown in the Tickets view only. */
  plans?: Plan[];
  planHandlers?: PlanHandlers;
}

const TABS: { id: DetailTab; label: string }[] = [
  { id: 'ticket', label: 'Ticket' },
  { id: 'resultat', label: 'Résultat' },
  { id: 'diff', label: 'Diff' },
  { id: 'activite', label: 'Activité' },
];

export function TicketDetailPanel({
  ticket,
  sourceKind,
  sourceColor,
  sourceLabel,
  assignmentSource,
  onAssigned,
  runSummary,
  runTick = 0,
  globalExecutionMode,
  variant,
  busy,
  defaultWorkflow,
  workflows,
  onDecision,
  plans = [],
  planHandlers,
}: TicketDetailPanelProps) {
  // The parent keys the panel by ticket, so live updates keep a manual selection.
  const [chosenTab, setChosenTab] = useState<DetailTab>();
  const runId = ticket?.run_id;
  const { run: detail, diff, error: loadError, reload } = useRunDetail(
    runId,
    runTick,
    `${runSummary?.status}|${runSummary?.finished_at}|${runSummary?.worktree_refreshed_at}`
  );
  const run = detail ?? runSummary ?? null;
  const active = Boolean(ticket && ACTIVE_STATUSES.includes(ticket.status));
  const now = useNow(active);

  if (!ticket) {
    return (
      <div className="rounded-md bg-light-surface-container-lowest border border-light-outline-variant p-gutter-xl flex flex-col items-center justify-center min-h-[420px] text-center gap-gutter-sm">
        <Icon name="inbox" size={28} className="text-light-on-surface-variant" />
        <p className="font-headline text-headline-sm text-light-on-surface">Aucun élément sélectionné</p>
        <p className="font-body text-body-sm text-light-on-surface-variant max-w-sm">
          Sélectionnez un ticket dans la liste ou modifiez votre filtre pour afficher les détails.
        </p>
      </div>
    );
  }

  const effectiveMode = run?.execution_mode || globalExecutionMode;
  const hasRun = !!runId && !ticket.assignment;
  const defaultTab: DetailTab = active || ['failed', 'interrupted'].includes(ticket.status) || run?.waiting_status === 'waiting_approval'
    ? 'activite'
    : ['awaiting_review', 'reviewed', 'completed'].includes(ticket.status) ? 'resultat' : 'ticket';
  const activeTab = hasRun ? chosenTab ?? defaultTab : 'ticket';
  const freshRun = Boolean(run && ((run.execution_mode || 'podman') !== globalExecutionMode || run.workspace_removed));
  const duration = formatDuration(runDurationSec(run, now));
  const branch = run?.workspace?.branch || run?.artifacts?.branch;
  const priority = ticket.issue.priority ? ` · Priorité ${ticket.issue.priority}` : '';
  const metaLine =
    variant === 'executions' && run
      ? `${ticket.source_id} · ${ticket.issue.state}${priority} · Mode ${modeLabel(effectiveMode)}${run.model ? ` · Modèle ${run.model}` : ''} · ${duration}`
      : `${sourceLabel || ticket.source_id} · ${ticket.issue.state}${priority}`;
  const modeBannerText =
    effectiveMode === 'podman'
      ? "Mode Podman : l'agent s'exécute dans un conteneur isolé sur le worktree dédié."
      : effectiveMode === 'demo'
        ? 'Démonstration : agent déterministe, aucun modèle ni board distant.'
        : "Mode local : l'agent agit sur votre machine. Accepter la tâche autorise ses demandes ponctuelles de permission.";

  return (
    <div className="rounded-md bg-light-surface-container-lowest border border-light-outline-variant flex flex-col overflow-hidden">
      <div className="p-gutter-lg sm:p-gutter-xl border-b border-light-outline-variant flex flex-col gap-gutter-lg">
        <div className="flex flex-wrap items-start justify-between gap-gutter-md">
          <div className="flex flex-col gap-gutter-sm min-w-0 grow basis-48">
            <div className="flex flex-wrap items-center gap-gutter-sm [overflow-wrap:anywhere]">
              <span className="font-mono text-mono-md text-light-on-surface font-medium">{ticket.issue.identifier}</span>
              {sourceColor && (
                <SourceBadge
                  sourceId={ticket.source_id}
                  kind={sourceKind}
                  color={sourceColor}
                  tooltip={sourceLabel}
                />
              )}
              <TicketBadge ticket={ticket} />
            </div>
            <h2 className="font-headline text-headline-md text-light-on-surface break-words">{ticket.issue.title}</h2>
            <p className="font-body text-body-sm text-light-on-surface-variant tabular-nums [overflow-wrap:anywhere]">{metaLine}</p>
          </div>
          <div className="flex flex-wrap items-center gap-gutter-sm">
            <ExternalLink url={ticket.issue.url}>Ouvrir le ticket</ExternalLink>
            <ExternalLink url={ticket.issue.board_url}>Ouvrir le board</ExternalLink>
          </div>
        </div>

        {detail && detail.id === runId && <PendingApproval run={detail} reload={reload} />}
        {detail && detail.id === runId && !runSummary?.workspace_removed && (
          <WorktreeActions
            key={detail.id}
            run={detail}
            onRefreshed={active ? undefined : () => {
              reload();
              setChosenTab('diff');
            }}
          />
        )}
        {run?.worktree_refreshed_at && (
          <p role="note" className="font-body text-body-sm text-status-attention-fg">
            Le worktree a changé après l’exécution. Le rapport et les tests de l’agent concernent la version initiale.
          </p>
        )}
        <div
          role="note"
          className="flex items-start gap-gutter-md px-gutter-md py-gutter-sm rounded border border-light-outline-variant bg-light-surface-container-low text-light-on-surface"
        >
          <Icon name="info" className="text-light-primary mt-0.5" />
          <p className="font-body text-body-sm text-light-on-surface-variant">
            {ticket.assignment ? 'Seuls les tickets qui vous sont assignés peuvent être lancés.' : modeBannerText}
          </p>
        </div>
      </div>

      <div className="px-gutter-lg sm:px-gutter-xl pt-gutter-lg flex-1 flex flex-col">
        <div
          role="tablist"
          aria-label="Sections du ticket"
          className="flex items-center gap-gutter-xl border-b border-light-outline-variant overflow-x-auto"
        >
          {TABS.filter((tab) => hasRun || tab.id === 'ticket').map((tab) => {
            const isSelected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                id={`tab-${tab.id}`}
                aria-selected={isSelected}
                aria-controls={`panel-${tab.id}`}
                tabIndex={isSelected ? 0 : -1}
                onKeyDown={event => {
                  if (!hasRun || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
                  event.preventDefault();
                  const index = TABS.indexOf(tab);
                  const next = event.key === 'Home' ? TABS[0] : event.key === 'End' ? TABS[TABS.length - 1]
                    : TABS[(index + (event.key === 'ArrowLeft' ? -1 : 1) + TABS.length) % TABS.length];
                  setChosenTab(next.id);
                  document.getElementById('tab-' + next.id)?.focus();
                }}
                onClick={() => { if (hasRun) setChosenTab(tab.id); }}
                className={`pb-gutter-sm border-b-2 font-label text-label-lg whitespace-nowrap shrink-0 transition-colors duration-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary ${
                  isSelected
                    ? 'border-light-primary text-light-primary'
                    : 'border-transparent text-light-on-surface-variant hover:text-light-on-surface'
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        {loadError && (
          <p role="alert" className="mt-gutter-md px-gutter-md py-gutter-sm rounded bg-status-error-bg text-status-error-fg font-body text-body-sm">
            {loadError}
          </p>
        )}

        {run?.workflow_id && (activeTab === 'activite' || activeTab === 'resultat') && <WorkflowSteps key={run.id} run={run} />}
        {activeTab === 'ticket' && <TicketTab ticket={ticket} kind={sourceKind} />}
        {activeTab === 'resultat' && <ResultTab run={run} mode={effectiveMode} branch={branch} />}
        {activeTab === 'diff' && <DiffTab key={`${ticket.id}|${run?.worktree_refreshed_at}`} run={run} diff={diff} />}
        {activeTab === 'activite' && <ActivityTab run={run} detail={detail} duration={duration} />}
      </div>

      {!ticket.assignment && <div className="empty:hidden px-gutter-lg sm:px-gutter-xl py-gutter-lg flex flex-col gap-gutter-sm border-t border-light-outline-variant">
        {ticket.auto_launch_status && <p role="status">{ticket.auto_launch_status.error.message}
          {ticket.auto_launch_status.next_retry_at && <> Nouvelle tentative : {new Date(ticket.auto_launch_status.next_retry_at * 1000).toLocaleString('fr-FR')}.</>}
        </p>}
        {run?.trigger === 'auto' && <div>
          <strong>Déclenchement automatique</strong>
          <p>Tag {(run.trigger_labels || [run.trigger_label]).join(', ')} · {run.workflow_id ? 'Workflow ' + run.workflow_id : 'Profil ' + (run.profile_id || 'par défaut') + ' · Modèle ' + (run.model || 'par défaut')}</p>
          {run.plan_version && <p>Plan validé v{run.plan_version} utilisé</p>}
          {run.tag_cleanup?.status === 'removed' && <p>✓ Tags retirés du ticket</p>}
          {run.tag_cleanup?.status === 'pending' && <p role="status">{run.tag_cleanup.error?.message} Le retrait sera réessayé.
            {run.tag_cleanup.next_retry_at && <> Prochaine tentative : {new Date(run.tag_cleanup.next_retry_at * 1000).toLocaleString('fr-FR')}.</>}
          </p>}
        </div>}
        <ResumeSessions key={ticket.id} issueId={ticket.id} version={`${runId}|${run?.status}|${run?.finished_at}`} />
      </div>}
      {!ticket.assignment && planHandlers && !active && <TicketPlanRow ticket={ticket} plans={plans} handlers={planHandlers} />}

      {ticket.assignment ? (
        <AssignmentActions key={ticket.id} ticket={ticket} source={assignmentSource} onAssigned={onAssigned} />
      ) : <DecisionActions
        key={ticket.id}
        ticket={ticket}
        run={run}
        active={active}
        freshRun={freshRun}
        branch={branch}
        busy={busy}
        workflows={workflows}
        defaultWorkflow={defaultWorkflow}
        decide={(action, message, model, workflowId) =>
          workflowId !== undefined ? onDecision(ticket, action, message, model, workflowId) :
          model ? onDecision(ticket, action, message, model) : onDecision(ticket, action, message)
        }
      />}
    </div>
  );
}
