import { useMemo, useState } from 'react';
import { FilterButton, PageHeader } from '../components/common';
import { MasterDetail, listCardClass } from '../components/MasterDetail';
import { PlanDetailPanel, type PlanHandlers } from '../components/plan/PlanDetailPanel';
import { StatusBadge } from '../components/StatusBadge';
import type { Plan, Ticket } from '../types/factory';
import { formatTime } from '../utils/formatters';

interface PlansViewProps {
  plans: Plan[];
  tickets: Ticket[];
  selectedPlanId?: string;
  onSelectPlan: (id: string | null) => void;
  onOpenTicket: (issueId: string) => void;
  onGoToTickets: () => void;
  onRefresh: () => void;
  isRefreshing: boolean;
  busy: boolean;
  handlers: PlanHandlers;
  /** Bumped by the feed when a plan's activity changes, keyed by plan id. */
  ticks: Record<string, number>;
}

type PlanFilter = 'all' | 'relire' | 'valides';

export function PlansView({
  plans,
  tickets,
  selectedPlanId,
  onSelectPlan,
  onOpenTicket,
  onGoToTickets,
  onRefresh,
  isRefreshing,
  busy,
  handlers,
  ticks,
}: PlansViewProps) {
  const [filter, setFilter] = useState<PlanFilter>('all');
  const sorted = useMemo(() => [...plans].sort((a, b) => b.updated_at.localeCompare(a.updated_at)), [plans]);
  const counts = {
    all: plans.length,
    relire: plans.filter((p) => p.status === 'draft').length,
    valides: plans.filter((p) => p.status === 'validated').length,
  };
  const filtered =
    filter === 'relire' ? sorted.filter((p) => p.status === 'draft') : filter === 'valides' ? sorted.filter((p) => p.status === 'validated') : sorted;
  const selected = plans.find((p) => p.id === selectedPlanId) ?? filtered[0] ?? null;
  const opened = Boolean(selectedPlanId && selected?.id === selectedPlanId);

  return (
    <main className="flex-1 px-page-margin py-gutter-xl flex flex-col gap-gutter-lg">
      <div className={opened ? 'hidden lg:contents' : 'contents'}>
        <PageHeader
          eyebrow="DU TICKET AU PLAN VALIDÉ"
          title="Planifier avant de coder."
          subtitle="Un agent analyse le ticket sans toucher au code. Relisez, corrigez, validez, puis lancez l’implémentation avec ce plan."
          onRefresh={onRefresh}
          isRefreshing={isRefreshing}
        />
      </div>

      <MasterDetail
        label="Plans"
        showDetail={opened}
        onBack={() => onSelectPlan(null)}
        backLabel="Tous les plans"
        list={
          <div className={listCardClass}>
            <div className="px-gutter-lg py-gutter-md border-b border-light-outline-variant bg-light-surface-container-low">
              <div role="group" aria-label="Filtrer les plans" className="flex flex-wrap items-center gap-gutter-xs">
                <FilterButton selected={filter === 'all'} onClick={() => setFilter('all')}>
                  Tous ({counts.all})
                </FilterButton>
                <FilterButton selected={filter === 'relire'} onClick={() => setFilter('relire')}>
                  À relire ({counts.relire})
                </FilterButton>
                <FilterButton selected={filter === 'valides'} onClick={() => setFilter('valides')}>
                  Validés ({counts.valides})
                </FilterButton>
              </div>
            </div>
            <div className="divide-y divide-light-outline-variant">
              {filtered.length === 0 ? (
                <div className="p-gutter-xl text-center flex flex-col items-center gap-gutter-xs">
                  <p className="font-title text-title-sm text-light-on-surface">{plans.length ? 'Aucun plan dans ce filtre' : 'Aucun plan pour le moment'}</p>
                  <p className="font-body text-body-sm text-light-on-surface-variant">
                    {plans.length ? 'Modifiez le filtre pour voir les autres plans.' : 'Ouvrez un ticket et choisissez « Générer un plan ».'}
                  </p>
                  {!plans.length && (
                    <button
                      type="button"
                      onClick={onGoToTickets}
                      className="mt-gutter-sm inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md hover:bg-light-surface-container-low"
                    >
                      Voir les tickets
                    </button>
                  )}
                </div>
              ) : (
                filtered.map((plan) => {
                  const isSelected = selected?.id === plan.id;
                  const version = plan.versions[plan.versions.length - 1];
                  return (
                    <button
                      key={plan.id}
                      type="button"
                      onClick={() => onSelectPlan(plan.id)}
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
                        <span className="font-mono text-mono-sm text-light-on-surface font-medium">{plan.identifier}</span>
                        <StatusBadge status={plan.status} />
                      </div>
                      <p className="font-title text-title-sm text-light-on-surface break-words">{plan.title}</p>
                      <div className="flex items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
                        <span className="font-mono text-mono-xs">{plan.source_id}</span>
                        <span>·</span>
                        <span>{version ? `version ${version.number}` : 'sans version'}</span>
                        <span>·</span>
                        <span className="tabular-nums">{formatTime(plan.updated_at)}</span>
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          </div>
        }
        detail={
          <PlanDetailPanel
            plan={selected}
            ticket={selected ? tickets.find((t) => t.id === selected.issue_id) : undefined}
            busy={busy}
            handlers={handlers}
            tick={selected ? ticks[selected.id] || 0 : 0}
            onOpenTicket={onOpenTicket}
          />
        }
      />
    </main>
  );
}
