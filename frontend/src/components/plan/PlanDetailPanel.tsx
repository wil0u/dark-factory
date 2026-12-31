import { useEffect, useMemo, useState } from 'react';
import { api } from '../../api';
import type { Plan, PlanVersion, RunEvent, Ticket } from '../../types/factory';
import { activityEntries, formatTime } from '../../utils/formatters';
import { lineDiff } from '../../utils/lineDiff';
import { Markdown } from '../../utils/markdown';
import { Icon } from '../Icon';
import { AgentError } from '../AgentError';
import { StatusBadge } from '../StatusBadge';
import { secondaryButton } from '../ticket/buttons';
import { ActivityLog } from '../ticket/tabs';

export interface PlanHandlers {
  open: (planId: string) => void;
}

type PlanTab = 'plan' | 'historique' | 'journal';

const TABS: { id: PlanTab; label: string }[] = [
  { id: 'plan', label: 'Plan' },
  { id: 'historique', label: 'Historique' },
  { id: 'journal', label: 'Journal' },
];

/** The activity of a plan's generations, reloaded when the feed reports a change. */
function usePlanEvents(planId: string | undefined, tick: number, status: string | undefined) {
  const [events, setEvents] = useState<RunEvent[] | null>(null);
  useEffect(() => setEvents(null), [planId]);
  useEffect(() => {
    if (!planId) return;
    let alive = true;
    api<Plan>(`/plans/${encodeURIComponent(planId)}`)
      .then((value) => alive && setEvents(value.events ?? []))
      .catch(() => alive && setEvents((prev) => prev ?? []));
    return () => {
      alive = false;
    };
  }, [planId, tick, status]);
  return events;
}

export function authorLabel(version: PlanVersion) {
  return version.author === 'agent' ? "l'agent" : 'vous';
}

interface PlanDetailPanelProps {
  plan: Plan | null;
  ticket?: Ticket;
  busy: boolean;
  handlers: PlanHandlers;
  /** Changes when the feed reports new activity for this plan. */
  tick?: number;
  onOpenTicket: (issueId: string) => void;
}

export function PlanDetailPanel({ plan, ticket, tick = 0, onOpenTicket }: PlanDetailPanelProps) {
  const [tab, setTab] = useState<PlanTab>('plan');
  const events = usePlanEvents(plan?.id, tick, plan?.status);

  if (!plan) {
    return (
      <div className="rounded-md bg-light-surface-container-lowest border border-light-outline-variant p-gutter-xl flex flex-col items-center justify-center min-h-[420px] text-center gap-gutter-sm">
        <Icon name="description" size={28} className="text-light-on-surface-variant" />
        <p className="font-headline text-headline-sm text-light-on-surface">Aucun plan sélectionné</p>
        <p className="font-body text-body-sm text-light-on-surface-variant max-w-sm">
          Historique en lecture seule.
        </p>
      </div>
    );
  }

  const current = plan.versions[plan.versions.length - 1];

  return (
    <div className="rounded-md bg-light-surface-container-lowest border border-light-outline-variant flex flex-col overflow-hidden">
      <div className="p-gutter-lg sm:p-gutter-xl border-b border-light-outline-variant flex flex-col gap-gutter-md">
        <div className="flex flex-wrap items-start justify-between gap-gutter-md">
          <div className="flex flex-col gap-gutter-xs min-w-0 grow basis-48">
            <div className="flex flex-wrap items-center gap-gutter-sm [overflow-wrap:anywhere]">
              <span className="font-mono text-mono-md text-light-on-surface font-medium">{plan.identifier}</span>
              <StatusBadge status={plan.status} />
            </div>
            <h2 className="font-headline text-headline-md text-light-on-surface break-words">{ticket?.issue.title ?? plan.title}</h2>
            <p className="font-body text-body-sm text-light-on-surface-variant tabular-nums">
              {current
                ? `Version ${current.number} · rédigée par ${authorLabel(current)}${current.model ? ` (${current.model})` : ''} · ${formatTime(current.created_at)}`
                : 'Pas encore de version'}
              {plan.validated_version ? ` · version ${plan.validated_version} validée` : ''}
            </p>
          </div>
          <button type="button" onClick={() => onOpenTicket(plan.issue_id)} className={secondaryButton}>
            Voir le ticket
          </button>
        </div>
        Historique en lecture seule
        {plan.error && <AgentError error={plan.error} sourceId={plan.source_id} />}
      </div>

      <div className="px-gutter-lg sm:px-gutter-xl pt-gutter-md flex-1 flex flex-col">
        <div role="tablist" aria-label="Sections du plan" className="flex items-center gap-gutter-xl border-b border-light-outline-variant overflow-x-auto">
          {TABS.map((item) => {
            const selected = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                id={`plan-tab-${item.id}`}
                aria-selected={selected}
                aria-controls={`plan-panel-${item.id}`}
                tabIndex={selected ? 0 : -1}
                onClick={() => setTab(item.id)}
                className={`pb-gutter-sm border-b-2 font-label text-label-lg whitespace-nowrap shrink-0 transition-colors duration-100 ${
                  selected ? 'border-light-primary text-light-primary' : 'border-transparent text-light-on-surface-variant hover:text-light-on-surface'
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>

        <div role="tabpanel" id={`plan-panel-${tab}`} aria-labelledby={`plan-tab-${tab}`} tabIndex={0} className="py-gutter-lg flex flex-col gap-gutter-md">
          {tab === 'plan' && (
            <>
              {current ? (
                <Markdown text={current.content} />
              ) : (
                <p className="font-body text-body-sm text-light-on-surface-variant">Aucun plan n’a été produit.</p>
              )}
            </>
          )}
          {tab === 'historique' && <PlanHistory key={plan.id} plan={plan} />}
          {tab === 'journal' && <PlanJournal events={events} />}
        </div>
      </div>

    </div>
  );
}
function PlanJournal({ events }: { events: RunEvent[] | null }) {
  const entries = useMemo(() => activityEntries(events ?? []), [events]);
  if (!events) return <p className="font-body text-body-sm text-light-on-surface-variant">Chargement du journal…</p>;
  if (!entries.length) return <p className="font-body text-body-sm text-light-on-surface-variant">Aucune activité enregistrée.</p>;
  return <ActivityLog entries={entries} />;
}

function PlanHistory({ plan }: { plan: Plan }) {
  const versions = [...plan.versions].reverse();
  const [selected, setSelected] = useState(versions[0]?.number ?? 0);
  const version = plan.versions.find((v) => v.number === selected) ?? versions[0];
  const previous = version ? plan.versions.find((v) => v.number === version.number - 1) : undefined;
  const lines = useMemo(() => (version ? lineDiff(previous?.content ?? '', version.content) : []), [version, previous]);

  if (!version) return <p className="font-body text-body-sm text-light-on-surface-variant">Aucune version.</p>;
  return (
    <div className="flex flex-col gap-gutter-md">
      <div className="p-gutter-sm rounded border border-light-outline-variant bg-light-surface-container-low flex flex-col gap-gutter-xs">
        {versions.map((item) => (
          <button
            key={item.number}
            type="button"
            aria-pressed={item.number === version.number}
            onClick={() => setSelected(item.number)}
            className={`w-full flex flex-col gap-0.5 px-gutter-sm py-gutter-xs rounded-sm text-left transition-colors duration-100 ${
              item.number === version.number
                ? 'bg-light-surface-container-lowest border border-light-outline-variant'
                : 'hover:bg-light-surface-container'
            }`}
          >
            <span className="flex flex-wrap items-center gap-gutter-sm font-label text-label-md text-light-on-surface">
              Version {item.number} · {authorLabel(item)}
              {item.model && <span className="font-mono text-mono-xs text-light-on-surface-variant">{item.model}</span>}
              {plan.validated_version === item.number && <StatusBadge status="validated" />}
              <span className="font-mono text-mono-xs text-light-on-surface-variant tabular-nums">{formatTime(item.created_at)}</span>
            </span>
            {item.comment && <span className="font-body text-body-sm text-light-on-surface-variant break-words">Commentaires : {item.comment}</span>}
          </button>
        ))}
      </div>
      <div className="rounded border border-light-outline-variant overflow-hidden">
        <div className="px-gutter-md py-gutter-sm bg-light-surface-container-low border-b border-light-outline-variant font-body text-body-sm text-light-on-surface-variant">
          {previous ? `Changements depuis la version ${previous.number}` : 'Première version'}
        </div>
        <div aria-label="Diff de la version" className="bg-light-surface-container-lowest font-mono text-mono-xs overflow-x-auto max-h-[480px] overflow-y-auto">
          {lines.map((line, index) => (
            <div
              key={index}
              className={`px-gutter-md py-0.5 whitespace-pre-wrap break-words ${
                line.type === 'del'
                  ? 'bg-status-error-bg text-status-error-fg'
                  : line.type === 'add'
                    ? 'bg-status-success-bg text-status-success-fg'
                    : 'text-light-on-surface-variant'
              }`}
            >
              {line.content}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
