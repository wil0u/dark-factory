import { useState } from 'react';
import type { Plan, Ticket } from '../../types/factory';
import { ModelPicker } from '../ModelPicker';
import { LAUNCHABLE_STATUSES, type PlanHandlers } from '../plan/PlanDetailPanel';
import { StatusBadge } from '../StatusBadge';
import { primaryButton, secondaryButton } from './buttons';

/** The ticket's plan: the validated one first, otherwise the latest one. */
export function ticketPlan(plans: Plan[], ticketId: string): Plan | undefined {
  const own = plans.filter((p) => p.issue_id === ticketId).sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  return own.find((p) => p.status === 'validated') ?? own[0];
}

/** Plan state and actions in a ticket's detail: generate, open, or implement with the validated plan. */
export function TicketPlanRow({ ticket, plans, busy, handlers }: { ticket: Ticket; plans: Plan[]; busy: boolean; handlers: PlanHandlers }) {
  const plan = ticketPlan(plans, ticket.id);
  // One model per step: the plan's and the implementation's are chosen apart.
  const [planModel, setPlanModel] = useState('');
  const [implementModel, setImplementModel] = useState('');
  const launchable = ticket.eligible && LAUNCHABLE_STATUSES.includes(ticket.status);
  const text = !plan
    ? 'Pas encore de plan : un agent peut analyser le ticket sans toucher au code.'
    : plan.status === 'validated'
      ? `Plan validé (version ${plan.validated_version}).`
      : plan.status === 'generating'
        ? 'L’agent prépare un plan…'
        : plan.status === 'obsolete'
          ? 'Le ticket a changé depuis son plan.'
          : plan.status === 'failed'
            ? 'La génération du plan n’a pas abouti.'
            : 'Un plan attend votre relecture.';

  return (
    <div aria-label="Plan du ticket" className="px-gutter-lg sm:px-gutter-xl py-gutter-md border-t border-light-outline-variant flex flex-wrap items-center justify-between gap-gutter-md">
      <span className="flex flex-wrap items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
        {plan && <StatusBadge status={plan.status} />}
        {text}
      </span>
      <div className="flex flex-wrap items-center gap-gutter-sm">
        {plan ? (
          <button type="button" onClick={() => handlers.open(plan.id)} className={secondaryButton}>
            Voir le plan
          </button>
        ) : (
          <>
            <ModelPicker id="model-plan-generate" sourceId={ticket.source_id} value={planModel} onChange={setPlanModel} label="Modèle du plan" disabled={busy} />
            <button type="button" disabled={busy} onClick={() => void handlers.generate(ticket, planModel)} className={secondaryButton}>
              Générer un plan
            </button>
          </>
        )}
        {plan?.status === 'validated' && launchable && (
          <>
            <ModelPicker
              id="model-plan-implement-ticket"
              sourceId={ticket.source_id}
              value={implementModel}
              onChange={setImplementModel}
              label="Modèle d’implémentation"
              disabled={busy}
            />
            <button type="button" disabled={busy} onClick={() => void handlers.implement(ticket, plan, implementModel)} className={primaryButton}>
              Implémenter avec ce plan →
            </button>
          </>
        )}
      </div>
    </div>
  );
}
