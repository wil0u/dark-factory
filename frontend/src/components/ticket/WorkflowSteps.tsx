import { useState } from 'react';
import { api } from '../../api';
import { Markdown } from '../../utils/markdown';
import { primaryButton, secondaryButton } from './buttons';
import { Documents } from './Documents';
import type { Run, StepRun } from '../../types/factory';

const labels: Record<string, string> = {
  waiting_approval: 'À valider', waiting_capacity: 'En attente d’une place',
  pending: 'En attente', running: 'En cours', skipped: 'Ignorée', completed: 'Terminée',
  interrupted: 'Interrompue', blocked: 'Bloquée', failed: 'Échec',
};

const decisions = { approve: 'Approuvée', reject: 'Refusée', cancel: 'Annulée' };

export function PendingApproval({ run, reload }: { run: Run; reload: () => void }) {
  const step = run.steps?.find(item => item.status === 'waiting_approval' && item.approval_id);
  if (run.status !== 'running') return null;
  if (run.waiting_status === 'waiting_capacity') return <p role="status">Accord enregistré. En attente d’une place.</p>;
  return step && <ApprovalForm key={step.approval_id} step={step} runId={run.id} reload={reload} />;
}

function ApprovalForm({ runId, step, reload }: { runId: string; step: StepRun; reload: () => void }) {
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const send = async (action: keyof typeof decisions) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await api('/runs/' + runId + '/steps/' + step.step_id + '/decision', 'POST',
        { action, approval_id: step.approval_id, comment: comment.trim() });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Décision impossible');
      setBusy(false);
    } finally {
      reload();
    }
  };
  return <section aria-label="Validation de l’étape" className="flex flex-col gap-gutter-sm p-gutter-md border border-light-outline-variant rounded bg-light-surface-container-low">
    <h3 className="font-title text-title-sm">À valider · {step.title}</h3>
    <Markdown text={step.prompt || ''} />
    <Documents runId={runId} items={step.artifacts} />
    <label className="flex flex-col gap-gutter-xs text-body-sm">
      Commentaire (obligatoire pour refuser)
      <textarea className="rounded border border-light-outline-variant bg-light-surface-container-lowest p-gutter-sm"
        value={comment} disabled={busy} maxLength={10000} onChange={event => setComment(event.target.value)} />
    </label>
    {error && <p role="alert">{error}</p>}
    <div className="flex flex-wrap gap-gutter-sm">
      <button className={primaryButton} disabled={busy} onClick={() => send('approve')}>Approuver l’étape</button>
      <button className={secondaryButton} disabled={busy || !comment.trim()} onClick={() => send('reject')}>Refuser</button>
      <button className={secondaryButton} disabled={busy} onClick={() => send('cancel')}>Annuler l’exécution</button>
    </div>
  </section>;
}

export function WorkflowSteps({ run }: { run: Run }) {
  const steps = run.steps || [];
  const done = steps.filter(s => ['completed', 'skipped'].includes(s.status)).length;
  return (
    <section aria-label="Étapes du workflow" className="flex flex-col gap-gutter-sm pt-gutter-md">
      <h3 className="font-title text-title-sm">{run.workflow_id} · {done}/{steps.length} étapes</h3>
      {steps.map(step => (
        <details key={step.step_id} className="rounded border border-light-outline-variant p-gutter-sm font-body text-body-sm">
          <summary className="cursor-pointer">
            <strong>{step.step_id}</strong> · {step.title || step.profile_id || step.type} · {labels[step.status] || step.status}
            {step.duration != null && ` · ${step.duration.toFixed(2)} s`}
            {step.tokens && ` · ${step.tokens.total_tokens} tokens`}
          </summary>
          {step.type === 'approval' && step.prompt && <Markdown text={step.prompt} />}
          {step.decision && <p>{decisions[step.decision.decision]} · {new Date(step.decision.at).toLocaleString('fr-FR')} {step.decision.comment}</p>}
          <Documents runId={run.id} items={step.artifacts} />
          {step.error && <p className="text-status-error-fg">{step.error}</p>}
          {Object.entries({
            Modèle: step.model, 'Session ACP': step.session_id, Entrées: step.inputs,
            Prompt: step.type === 'approval' ? null : step.prompt, Résultat: step.result, 'Sortie brute': step.raw_output, Journal: step.logs,
          }).map(([label, value]) => value != null && (
            <div key={label} className="mt-gutter-sm">
              <h4 className="font-label">{label}</h4>
              <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all bg-light-surface-container-low p-gutter-sm font-mono text-mono-xs">
                {typeof value === 'string' ? value : JSON.stringify(value, null, 2)}
              </pre>
            </div>
          ))}
        </details>
      ))}
    </section>
  );
}
