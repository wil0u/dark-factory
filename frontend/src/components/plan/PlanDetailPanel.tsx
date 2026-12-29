import { useEffect, useMemo, useState } from 'react';
import { api } from '../../api';
import type { Plan, PlanVersion, RunEvent, Ticket } from '../../types/factory';
import { activityEntries, agentPlan, formatTime } from '../../utils/formatters';
import { lineDiff } from '../../utils/lineDiff';
import { Markdown } from '../../utils/markdown';
import { Icon } from '../Icon';
import { ModelPicker, WorkflowPicker } from '../ModelPicker';
import { AgentError } from '../AgentError';
import { StatusBadge } from '../StatusBadge';
import { primaryButton, secondaryButton } from '../ticket/buttons';
import { ActivityLog, AgentPlanSteps } from '../ticket/tabs';

/** What the operator can do with plans; each call reports whether the backend accepted it. */
export interface PlanHandlers {
  /** An empty model: the profile's default one. */
  generate: (ticket: Ticket, model?: string) => Promise<void>;
  edit: (plan: Plan, content: string) => Promise<boolean>;
  /** An empty model: the one that wrote the plan. */
  revise: (plan: Plan, comment: string, model?: string) => Promise<boolean>;
  validate: (plan: Plan) => Promise<boolean>;
  cancel: (plan: Plan) => Promise<boolean>;
  /** Posts the validated version, otherwise the latest, as a comment on the ticket. */
  publish: (plan: Plan) => Promise<boolean>;
  workflows?: string[];
  implement: (ticket: Ticket, plan: Plan, model?: string, workflowId?: string) => Promise<boolean>;
  open: (planId: string) => void;
}

type PlanTab = 'plan' | 'modifier' | 'historique' | 'journal';

const TABS: { id: PlanTab; label: string }[] = [
  { id: 'plan', label: 'Plan' },
  { id: 'modifier', label: 'Modifier' },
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

/** A run can be launched from these ticket statuses (the others are active or already done). */
export const LAUNCHABLE_STATUSES = ['detected', 'stale', 'ignored', 'failed', 'interrupted'];

const fieldClass =
  'w-full rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-md py-gutter-xs font-body text-body-sm text-light-on-surface placeholder:text-light-on-surface-variant focus:border-light-primary focus:outline-none';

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

export function PlanDetailPanel({ plan, ticket, busy, handlers, tick = 0, onOpenTicket }: PlanDetailPanelProps) {
  const [tab, setTab] = useState<PlanTab>('plan');
  const events = usePlanEvents(plan?.id, tick, plan?.status);

  if (!plan) {
    return (
      <div className="rounded-md bg-light-surface-container-lowest border border-light-outline-variant p-gutter-xl flex flex-col items-center justify-center min-h-[420px] text-center gap-gutter-sm">
        <Icon name="description" size={28} className="text-light-on-surface-variant" />
        <p className="font-headline text-headline-sm text-light-on-surface">Aucun plan sélectionné</p>
        <p className="font-body text-body-sm text-light-on-surface-variant max-w-sm">
          Générez un plan depuis la fiche d&apos;un ticket, puis relisez-le ici avant de lancer l&apos;implémentation.
        </p>
      </div>
    );
  }

  const current = plan.versions[plan.versions.length - 1];
  const generating = plan.status === 'generating';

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
        <PlanNote plan={plan} />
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
              {generating && <GenerationProgress plan={plan} events={events} />}
              {current ? (
                <Markdown text={current.content} />
              ) : (
                !generating && <p className="font-body text-body-sm text-light-on-surface-variant">Aucun plan n’a été produit.</p>
              )}
            </>
          )}
          {tab === 'modifier' && (
            // Remounted on each new version, so a draft edit never mixes with another version.
            <PlanEditor key={`${plan.id}-${current?.number ?? 0}`} plan={plan} busy={busy || generating} onSave={(content) => handlers.edit(plan, content)} />
          )}
          {tab === 'historique' && <PlanHistory key={plan.id} plan={plan} />}
          {tab === 'journal' && <PlanJournal events={events} />}
        </div>
      </div>

      <PlanActions key={plan.id} plan={plan} ticket={ticket} busy={busy} handlers={handlers} />
    </div>
  );
}

/** Shown while the agent works: a visible sign of progress and its latest actions. */
function GenerationProgress({ plan, events }: { plan: Plan; events: RunEvent[] | null }) {
  // Only the current generation: the log keeps the earlier ones too.
  const current = useMemo(() => {
    const all = events ?? [];
    const start = all.map((e) => e.event).lastIndexOf('generation_started');
    return start >= 0 ? all.slice(start) : all;
  }, [events]);
  const entries = useMemo(() => activityEntries(current), [current]);
  const steps = useMemo(() => agentPlan(current), [current]);
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex flex-col gap-gutter-md p-gutter-md rounded border border-light-outline-variant bg-light-surface-container-low"
    >
      <div className="flex items-center gap-gutter-sm">
        <Icon name="refresh" size={18} className="animate-spin text-light-primary" />
        <span className="font-title text-title-sm text-light-on-surface">
          {plan.generation?.comment ? 'L’agent révise le plan…' : 'L’agent rédige le plan…'}
          {plan.generation?.model && <span className="font-mono text-mono-xs text-light-on-surface-variant"> {plan.generation.model}</span>}
        </span>
      </div>
      {steps.length > 0 && <AgentPlanSteps steps={steps} />}
      {entries.length === 0 ? (
        <p className="font-body text-body-sm text-light-on-surface-variant">
          {events ? 'En attente des premières actions de l’agent.' : 'Chargement du journal…'}
        </p>
      ) : (
        <ActivityLog entries={entries.slice(-12)} />
      )}
      <p className="font-body text-body-sm text-light-on-surface-variant">Le plan apparaîtra ici quand l’agent aura terminé.</p>
    </div>
  );
}

function PlanJournal({ events }: { events: RunEvent[] | null }) {
  const entries = useMemo(() => activityEntries(events ?? []), [events]);
  if (!events) return <p className="font-body text-body-sm text-light-on-surface-variant">Chargement du journal…</p>;
  if (!entries.length) return <p className="font-body text-body-sm text-light-on-surface-variant">Aucune activité enregistrée.</p>;
  return <ActivityLog entries={entries} />;
}

function PlanNote({ plan }: { plan: Plan }) {
  const text =
    plan.status === 'generating'
      ? plan.generation?.comment
        ? 'L’agent révise le plan à partir de vos commentaires, en lecture seule, dans un worktree jetable.'
        : 'L’agent analyse le ticket en lecture seule, dans un worktree jetable supprimé ensuite.'
      : plan.status === 'obsolete'
        ? 'Le ticket a changé depuis ce plan : demandez une révision ou modifiez-le, puis validez-le à nouveau.'
        : plan.status === 'validated'
          ? 'Plan validé. Le modifier oblige à le valider de nouveau, et une exécution lancée avec l’ancienne version devient obsolète.'
          : plan.status === 'draft'
            ? 'Relisez le plan, modifiez-le ou demandez une révision, puis validez-le pour lancer l’implémentation.'
            : null;
  return (
    <>
      {plan.error && (
        <AgentError error={plan.error} sourceId={plan.source_id} />
      )}
      {text && (
        <div role="note" className="flex items-start gap-gutter-md px-gutter-md py-gutter-sm rounded border border-light-outline-variant bg-light-surface-container-low">
          <Icon name="info" className="text-light-primary mt-0.5" />
          <p className="font-body text-body-sm text-light-on-surface-variant">{text}</p>
        </div>
      )}
    </>
  );
}

function PlanEditor({ plan, busy, onSave }: { plan: Plan; busy: boolean; onSave: (content: string) => Promise<boolean> }) {
  const original = plan.versions[plan.versions.length - 1]?.content ?? '';
  const [text, setText] = useState(original);
  const changed = text.trim() !== original.trim();
  return (
    <div className="flex flex-col gap-gutter-md">
      <div className="grid grid-cols-1 @2xl:grid-cols-2 gap-gutter-md">
        <div className="flex flex-col gap-gutter-xs">
          <label htmlFor="plan-editor" className="font-label text-label-sm text-light-on-surface-variant">
            Markdown
          </label>
          <textarea
            id="plan-editor"
            rows={18}
            maxLength={200000}
            value={text}
            spellCheck
            onChange={(e) => setText(e.target.value)}
            className={`${fieldClass} font-mono text-mono-xs min-h-[320px]`}
          />
        </div>
        <div className="flex flex-col gap-gutter-xs min-w-0">
          <span className="font-label text-label-sm text-light-on-surface-variant">Aperçu</span>
          <div className="rounded border border-light-outline-variant bg-light-surface-container-low p-gutter-md min-h-[320px] overflow-auto">
            {text.trim() ? <Markdown text={text} /> : <p className="font-body text-body-sm text-light-on-surface-variant">Plan vide.</p>}
          </div>
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-end gap-gutter-sm">
        <button type="button" disabled={busy || !changed} onClick={() => setText(original)} className={secondaryButton}>
          Annuler les modifications
        </button>
        <button type="button" disabled={busy || !changed || !text.trim()} onClick={() => void onSave(text)} className={primaryButton}>
          Enregistrer une nouvelle version
        </button>
      </div>
    </div>
  );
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

function PlanActions({ plan, ticket, busy, handlers }: { plan: Plan; ticket?: Ticket; busy: boolean; handlers: PlanHandlers }) {
  const [comment, setComment] = useState('');
  // One model per step: the agent that plans may differ from the one that implements.
  const [planModel, setPlanModel] = useState('');
  const generating = plan.status === 'generating';
  const launchable = Boolean(ticket && ticket.eligible && LAUNCHABLE_STATUSES.includes(ticket.status));

  const submit = async () => {
    if (await handlers.revise(plan, comment.trim(), planModel)) setComment('');
  };

  return (
    <div className="px-gutter-lg sm:px-gutter-xl py-gutter-md border-t border-light-outline-variant bg-light-surface-container-low flex flex-col gap-gutter-md">
      {generating ? (
        <div className="flex flex-wrap items-center justify-between gap-gutter-md">
          <span className="font-body text-body-sm text-light-on-surface-variant">L’agent prépare le plan…</span>
          <button type="button" disabled={busy} onClick={() => void handlers.cancel(plan)} className={`${secondaryButton} text-light-error`}>
            Arrêter la génération
          </button>
        </div>
      ) : plan.versions.length === 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-gutter-md">
          <span className="font-body text-body-sm text-light-on-surface-variant">La génération n’a pas abouti.</span>
          {ticket && (
            <div className="flex flex-wrap items-center gap-gutter-sm">
              <ModelPicker id="model-plan-retry" sourceId={plan.source_id} value={planModel} onChange={setPlanModel} disabled={busy} />
              <button type="button" disabled={busy} onClick={() => void handlers.generate(ticket, planModel)} className={primaryButton}>
                Relancer la génération
              </button>
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="flex flex-col @3xl:flex-row @3xl:items-end gap-gutter-md">
            <div className="flex-1 flex flex-col gap-gutter-xs">
              <label htmlFor="plan-comment" className="font-label text-label-sm text-light-on-surface-variant">
                Commentaires pour l&apos;agent
              </label>
              <textarea
                id="plan-comment"
                rows={2}
                maxLength={20000}
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="Ce qu'il faut revoir dans le plan..."
                className={fieldClass}
              />
            </div>
            <div className="flex flex-wrap items-center gap-gutter-sm">
              <ModelPicker
                id="model-plan-revise"
                sourceId={plan.source_id}
                value={planModel}
                onChange={setPlanModel}
                inherited={plan.model}
                inheritedFrom="la génération précédente"
                disabled={busy}
              />
              <button type="button" disabled={busy || !comment.trim()} onClick={submit} className={secondaryButton}>
                Demander une révision
              </button>
            </div>
          </div>
          <PublishRow plan={plan} busy={busy} onPublish={() => handlers.publish(plan)} />
          <div className="flex flex-wrap items-center justify-between gap-gutter-md">
            <span className="font-body text-body-sm text-light-on-surface-variant">
              {plan.status === 'validated'
                ? launchable
                  ? 'L’agent implémentera ce plan dans une branche dédiée, puis attendra votre relecture.'
                  : 'Le ticket n’est pas lançable pour le moment (exécution en cours, ticket inéligible ou déjà traité).'
                : plan.status === 'obsolete'
                  ? 'Un plan obsolète ne peut pas être validé : révisez-le ou modifiez-le d’abord.'
                  : 'Validez le plan pour pouvoir l’implémenter.'}
            </span>
            {plan.status === 'draft' && (
              <button type="button" disabled={busy} onClick={() => void handlers.validate(plan)} className={primaryButton}>
                Valider le plan ✓
              </button>
            )}
            {plan.status === 'validated' && ticket && (
              <div className="flex flex-wrap items-center gap-gutter-sm">
                <ImplementationLaunch id="model-plan-implement" plan={plan} ticket={ticket}
                  handlers={handlers} busy={busy} launchable={launchable} />
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}

/** Publication of the plan as a comment on its ticket, so that the team can read it there. */
function PublishRow({ plan, busy, onPublish }: { plan: Plan; busy: boolean; onPublish: () => Promise<boolean> }) {
  const published = plan.published;
  const shown = plan.status === 'validated' ? plan.validated_version : plan.versions[plan.versions.length - 1]?.number;
  const upToDate = Boolean(published && published.version === shown && published.validated === (plan.status === 'validated'));
  return (
    <div className="flex flex-wrap items-center justify-between gap-gutter-md">
      <span className="font-body text-body-sm text-light-on-surface-variant">
        {published ? (
          <>
            Version {published.version} publiée sur le ticket le {formatTime(published.published_at)}
            {published.url && (
              <>
                {' · '}
                <a href={published.url} target="_blank" rel="noreferrer noopener" className="text-light-primary underline">
                  voir le commentaire
                </a>
              </>
            )}
            {!upToDate && ' · une version plus récente n’est pas publiée.'}
          </>
        ) : (
          `Publier le plan en commentaire sur le ticket : la version ${plan.status === 'validated' ? 'validée' : 'actuelle'} (${shown}).`
        )}
      </span>
      <button type="button" disabled={busy || upToDate} onClick={() => void onPublish()} className={secondaryButton}>
        {published ? 'Publier à nouveau' : 'Publier sur le ticket'}
      </button>
    </div>
  );
}

export function ImplementationLaunch({ id, plan, ticket, handlers, busy, launchable }: {
  id: string; plan: Plan; ticket: Ticket; handlers: PlanHandlers; busy: boolean; launchable: boolean;
}) {
  const [model, setModel] = useState('');
  const [workflow, setWorkflow] = useState('');
  const launch = () => workflow
    ? handlers.implement(ticket, plan, undefined, workflow)
    : handlers.implement(ticket, plan, model);
  return <>
    {launchable && <WorkflowPicker workflows={handlers.workflows} value={workflow}
      label="Mode d’implémentation du plan" onChange={setWorkflow} disabled={busy} />}
    {launchable && !workflow && <ModelPicker id={id} sourceId={ticket.source_id} value={model}
      onChange={setModel} label="Modèle d’implémentation" disabled={busy} />}
    <button type="button" disabled={busy || !launchable} onClick={() => void launch()} className={primaryButton}>
      Implémenter avec ce plan →
    </button>
  </>;
}
