import type { Plan, Ticket } from '../../types/factory';
import type { PlanHandlers } from '../plan/PlanDetailPanel';
import { StatusBadge } from '../StatusBadge';
import { secondaryButton } from './buttons';

/** The ticket's plan: the validated one first, otherwise the latest one. */
export function ticketPlan(plans: Plan[], ticketId: string): Plan | undefined {
  const own = plans.filter((p) => p.issue_id === ticketId).sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  return own.find((p) => p.status === 'validated') ?? own[0];
}

export function TicketPlanRow({ticket, plans, handlers}: {ticket: Ticket; plans: Plan[]; handlers: PlanHandlers}) {
  const plan = ticketPlan(plans, ticket.id);
  if (!plan) return null;
  return <div className="flex items-center gap-gutter-sm px-gutter-lg py-gutter-md">
    <StatusBadge status={plan.status} />
    <button type="button" className={secondaryButton} onClick={() => handlers.open(plan.id)}>Voir le plan historique</button>
  </div>;
}
