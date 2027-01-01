import { useState } from 'react';
import type { Run, Ticket } from '../../types/factory';
import { ModelPicker, WorkflowPicker } from '../ModelPicker';
import { AgentError } from '../AgentError';
import { ExportLinks } from './links';
import { PullRequestAction } from './PullRequestAction';
import { primaryButton, secondaryButton } from './buttons';

export type Decision = 'approve' | 'resume' | 'correct' | 'ignore' | 'review' | 'cancel';

interface DecisionActionsProps {
  ticket: Ticket;
  run: Run | null;
  active: boolean;
  /** A run made in another mode, or whose worktree was cleaned, cannot be resumed: start afresh. */
  freshRun: boolean;
  branch?: string | null;
  busy: boolean;
  defaultWorkflow?: string | null;
  workflows?: string[];
  decide: (action: Decision, message?: string, model?: string, workflowId?: string) => Promise<boolean>;
}

const row = 'flex flex-wrap items-center justify-between gap-gutter-md';
const buttons = 'flex flex-wrap items-center gap-gutter-sm';

/** Each button maps to one API decision. Mounted per ticket, so a draft correction never leaks to another. */
export function DecisionActions({ ticket, run, active, freshRun, branch, busy, decide, defaultWorkflow, workflows = [] }: DecisionActionsProps) {
  const [correcting, setCorrecting] = useState(false);
  const [correctionText, setCorrectionText] = useState('');
  const [selection, setWorkflow] = useState<string>();
  const workflow = selection ?? defaultWorkflow ?? '';
  const [model, setModel] = useState('');
  const ineligibleText = ticket.routing_conflict
    ? 'Ce ticket est associé à plusieurs dépôts ou workflows incompatibles.'
    : 'Ce ticket ne remplit pas les conditions de lancement du workflow.';

  const send = (action: Decision, message?: string) => {
    if (action === 'approve' && workflow) return decide(action, message, undefined, workflow);
    if (action === 'approve' && defaultWorkflow) return decide(action, message, model || undefined, '');
    const continues = action === 'resume' || action === 'correct';
    if (model && (action === 'approve' || (continues && !run?.workflow_id))) return decide(action, message, model);
    return decide(action, message);
  };
  // A resume or a correction keeps the previous run's model unless another one is chosen.
  const picker = (id: string, continues: boolean) => (
    continues && run?.workflow_id ? <span>Relancer le workflow {run.workflow_id} depuis le début</span> : <>
    {!continues && <WorkflowPicker workflows={workflows} value={workflow} onChange={setWorkflow} disabled={busy} />}
    {(continues || !workflow) && <ModelPicker
      id={id}
      sourceId={ticket.source_id}
      profileId={continues ? run?.profile_id : undefined}
      value={model}
      onChange={setModel}
      inherited={continues ? run?.model : null}
      disabled={busy}
    />}
    </>
  );

  const submitCorrection = async () => {
    const trimmed = correctionText.trim();
    if (trimmed && (await send(freshRun ? 'approve' : 'correct', trimmed))) {
      setCorrectionText('');
      setCorrecting(false);
    }
  };

  return (
    <div
      id="detail-actions"
      className="px-gutter-lg sm:px-gutter-xl py-gutter-lg border-t border-light-outline-variant bg-light-surface-container-low flex flex-col gap-gutter-lg"
    >
      {run?.error && !active && (
        <AgentError error={run.error} sourceId={ticket.source_id} profileId={run.profile_id} />
      )}

      {['detected', 'stale', 'ignored'].includes(ticket.status) && (
        <div className={row}>
          <span className="font-body text-body-sm text-light-on-surface-variant">
            {!ticket.eligible
              ? ineligibleText
              : ticket.status === 'ignored'
                ? 'Ce ticket a été ignoré localement. Vous pouvez encore le lancer.'
                : ticket.status === 'stale'
                  ? 'Le ticket a changé depuis votre décision : relisez-le avant de le relancer.'
                  : "L'agent créera la branche dédiée et attendra votre relecture."}
          </span>
          <div className={buttons}>
            {ticket.status !== 'ignored' && (
              <button type="button" disabled={busy} onClick={() => send('ignore')} className={secondaryButton}>
                Ignorer
              </button>
            )}
            {ticket.eligible && picker('model-launch', false)}
            <button type="button" disabled={busy || !ticket.eligible} onClick={() => send('approve')} className={primaryButton}>
              Accepter et lancer →
            </button>
          </div>
        </div>
      )}

      {['failed', 'interrupted'].includes(ticket.status) && (
        <div className={row}>
          <span className="font-body text-body-sm text-light-on-surface-variant">
            {!ticket.eligible
              ? ineligibleText
              : freshRun
                ? 'Cette exécution ne peut pas être reprise : un nouveau lancement repartira de zéro.'
                : "L'exécution s'est arrêtée avant la fin du workflow."}
          </span>
          <div className={buttons}>
            <button type="button" disabled={busy} onClick={() => send('ignore')} className={secondaryButton}>
              Ignorer
            </button>
            {ticket.eligible && picker('model-resume', !freshRun)}
            <button
              type="button"
              disabled={busy || !ticket.eligible}
              onClick={() => send(freshRun ? 'approve' : 'resume')}
              className={primaryButton}
            >
              {freshRun ? 'Nouveau lancement →' : run?.workflow_id ? 'Relancer depuis le début →' : 'Reprendre →'}
            </button>
          </div>
        </div>
      )}

      {active && !run?.steps?.some(s => s.status === 'waiting_approval' && s.approval_id) && (
        <div className={row}>
          <span className="font-body text-body-sm text-light-on-surface-variant">
            {branch ? (
              <>
                Exécution active dans <span className="font-mono text-mono-xs text-light-on-surface break-all">{branch}</span>
              </>
            ) : (
              'Exécution active.'
            )}
          </span>
          <button type="button" disabled={busy} onClick={() => decide('cancel')} className={`${secondaryButton} text-light-error`}>
            Annuler l&apos;exécution
          </button>
        </div>
      )}

      {ticket.status === 'reviewed' && (
        <div className={row}>
          <div className="flex flex-col gap-gutter-xs min-w-0">
            <span className="font-label text-label-lg text-status-success-fg">
              {run?.pull_request ? (
                <>
                  Résultat validé — PR #{run.pull_request.number} ouverte vers{' '}
                  <span className="font-mono text-mono-xs">{run.pull_request.base}</span>
                </>
              ) : (
                'Résultat validé — branche locale, pas encore publiée'
              )}
            </span>
            {branch && <span className="font-mono text-mono-xs text-light-on-surface-variant break-all">{branch}</span>}
          </div>
          {run?.artifacts && <ExportLinks run={run} />}
        </div>
      )}

      {run &&
        ticket.id.startsWith('gh:') &&
        ticket.run_id === run.id &&
        run.execution_mode === 'local' &&
        !run.workspace_removed &&
        run.workspace &&
        (ticket.status === 'awaiting_review' || ticket.status === 'reviewed') && <PullRequestAction run={run} />}

      {/* Après validation, on ne relance pas de zéro (#12) : seule une correction repart du travail fait. */}
      {(ticket.status === 'awaiting_review' || (ticket.status === 'reviewed' && !freshRun)) && (
        <div className="flex flex-col @3xl:flex-row @3xl:items-end gap-gutter-md">
          {correcting && (
            <div className="flex-1 @3xl:min-w-48 flex flex-col gap-gutter-sm">
              <label htmlFor="correction-input" className="font-label text-label-sm text-light-on-surface-variant">
                Correction souhaitée
              </label>
              <textarea
                autoFocus
                id="correction-input"
                rows={2}
                maxLength={20000}
                value={correctionText}
                onChange={(e) => setCorrectionText(e.target.value)}
                placeholder="Précisez la correction attendue..."
                className="w-full rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-md py-gutter-xs font-body text-body-sm text-light-on-surface placeholder:text-light-on-surface-variant focus:border-light-primary focus:outline-none"
              />
            </div>
          )}
          <div className={buttons}>
            <button type="button" className={secondaryButton} aria-expanded={correcting}
              disabled={busy} onClick={() => setCorrecting(open => !open)}>
              {correcting ? 'Replier' : 'Corriger'}
            </button>
            {correcting && <>
              {picker('model-correction', !freshRun)}
              <button
                type="button"
                disabled={busy || correctionText.trim().length === 0}
                onClick={submitCorrection}
                className={secondaryButton}
              >
                {freshRun ? 'Nouveau lancement avec correction' : 'Demander une correction'}
              </button>
            </>}
            {ticket.status === 'awaiting_review' && (
              <button type="button" disabled={busy} onClick={() => send('review')} className={primaryButton}>
                Valider localement ✓
              </button>
            )}
          </div>
        </div>
      )}

      {ticket.status === 'completed' && (
        <span className="font-body text-body-sm text-light-on-surface-variant">
          Ticket clos dans le board (par exemple au merge de sa PR) : plus rien à faire. Il redevient à examiner s’il est rouvert.
        </span>
      )}
    </div>
  );
}
